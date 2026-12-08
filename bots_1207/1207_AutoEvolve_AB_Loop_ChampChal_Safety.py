# -*- coding: utf-8 -*-
# 1207 A·B봇 자동진화 총괄 (챔피언·도전자 + 매일 최적화 + 안전장치)
# 하는 일
# 1208 수정: 도전자 15건↑ EV≤-10 조기 은퇴 · B 펌프 롱(따라가기) 후보 금지(실시간 롱 EV -18.7, 꼬리손실 -41.5)
#  ① 봇마다 챔피언(지금 조건)을 켜 두고, 도전자(최적화 조건)를 옆에서 같이 가상매매
#  ② 매일 09:05 최적화기 실행 → 앞 2/3 기간으로 고르고 뒤 1/3로 검증한 후보만 → 안전검사 → 도전자로 투입
#  ③ 5분마다 실시간 성적 판정: 도전자 50건↑·EV>0·RR≥1.5·PF≥1.3·챔피언보다 EV↑ → 승격
#                              도전자 30건↑ EV≤0 또는 7일 5건 미만 → 은퇴(다음 날 새 후보)
#                              챔피언 100건↑ EV≤0 → 신규 진입 정지(보유분은 계속 관리)
#  ④ 봇이 꺼지면 다시 켜기(1시간 3번까지), 매일 보고서
# 안전장치: 손절 ≤ 20 · 익절 ≥ 손절×1.5 · 최대보유 ≤ 24시간 · 도전자 1개 · 봇마다 하루 교체 1번 ·
#          이미 시험한 조합 재사용 금지 · 바꾸기 전 백업 · 봇마다 하루 손실 -100 정지 · 실거래 전환 없음
import os, sys, json, time, csv, glob, shutil, subprocess, threading
from datetime import datetime, timedelta, timezone

FILE = os.path.basename(__file__)
STEM = os.path.splitext(FILE)[0]
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EVO = os.path.join(BASE_DIR, 'evolve_1207')
STATE = os.path.join(EVO, 'state.json')
TRIED = os.path.join(EVO, 'tried.json')
LOG = os.path.join(EVO, 'decisions.log')
ARCH = os.path.join(EVO, 'archive')
REP = os.path.join(EVO, 'reports')
STOP_FILE = os.path.join(BASE_DIR, STEM + '.STOP')
LOCK_FILE = os.path.join(BASE_DIR, STEM + '.lock')
KST = timezone(timedelta(hours=9))
WIN = os.name == 'nt'

BOTS = {
    'A': {'name': 'A 추세돌파', 'tag': '1207_TrendBreakoutA', 'pattern': '1207_Virtual_TrendBreakoutA*.py'},
    'B': {'name': 'B 펌프클라이맥스', 'tag': '1207_PumpShortRR_B', 'pattern': '1207_Virtual_PumpShortRR_B*.py'},
}
OPT_PATTERN = '1207_Optimizer_WalkForward*.py'

# ───────── 설정·안전장치 ─────────
OPT_HM = (9, 5)               # 매일 최적화 시각 (한국시간)
OPT_DAYS = 30
SAFE_SL_MAX = 20.0            # 손절 상한 ROI (가격 2%)
SAFE_TP_RATIO = 1.5           # 익절 ≥ 손절 × 1.5 (손실 1번 < 이익 1번)
SAFE_HARD_MAX = 1440          # 최대 보유 24시간
CAND_HELD_MIN = 5             # EV후보는 '상위 20개 중 뒤 기간에서도 버틴 조합' 5개↑일 때만
PROMOTE_N, RETIRE_N, CHAMP_STOP_N = 50, 30, 100
IDLE_DAYS, IDLE_MIN = 7, 5
EARLY_N, EARLY_EV = 15, -10.0  # 1208: 15건↑인데 EV -10 이하면 30건 기다리지 않고 바로 은퇴
BANNED = {'B': {'SIDE': 'LONG'}}  # 1208: 펌프 롱(따라가기) 금지 — 실시간 EV -18.7, 리버스(숏) +16.6, 꼬리손실 -41.5
PROMOTE_RR, PROMOTE_PF = 1.5, 1.3
MAX_CHANGE_PER_DAY = 1        # 봇마다 하루 승격·투입 1번
RESTART_MAX_PER_HOUR = 3
EVAL_SEC = 300

G, R, Y, W, C, GR, X = '\033[92m', '\033[91m', '\033[93m', '\033[97m', '\033[96m', '\033[90m', '\033[0m'


def now_kst():
    return datetime.now(KST)


def fmt_t(ts):
    return datetime.fromtimestamp(ts, KST).strftime('%m-%d %H:%M') if ts else '-'


def today():
    return now_kst().strftime('%Y-%m-%d')


# ───────── 상태 ─────────
class St:
    pass


S = St()
S.run = True
S.start = time.time()
S.procs = {}
S.restarts = {}
S.inbuf = ''
S.busy = ''
S.force_opt = False
S.opt_done = None
S.last_eval = 0
S.msgs = []


def jload(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def jsave(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + '.tmp', path)


def load_state():
    st = jload(STATE, {})
    st.setdefault('last_opt_date', '')
    for k in BOTS:
        b = st.setdefault(k, {})
        b.setdefault('champ_since', time.time())
        b.setdefault('champ_desc', '기본값')
        b.setdefault('champ_paused', False)
        b.setdefault('chal_since', None)
        b.setdefault('chal_desc', '')
        b.setdefault('changes', [])
    return st


def log(msg):
    line = '[%s] %s' % (now_kst().strftime('%m-%d %H:%M'), msg)
    S.msgs.append(line)
    S.msgs = S.msgs[-50:]
    os.makedirs(EVO, exist_ok=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


# ───────── 봇 파일·경로 ─────────
def bot_file(k):
    fs = sorted(glob.glob(os.path.join(BASE_DIR, BOTS[k]['pattern'])))
    return fs[-1] if fs else None


def slot_stem(k, slot):
    f = bot_file(k)
    s = os.path.splitext(os.path.basename(f))[0] if f else 'missing'
    return s if slot == 'champ' else s + '_' + slot


def slot_tag(k, slot):
    return BOTS[k]['tag'] if slot == 'champ' else BOTS[k]['tag'] + '_' + slot


def params_path(k, slot):
    return os.path.join(BASE_DIR, slot_tag(k, slot) + '_params.json')


def trades_path(k, slot):
    t = slot_tag(k, slot)
    return os.path.join(BASE_DIR, 'csv_' + t, t + '_trades.csv')


def lock_fresh(k, slot):
    p = os.path.join(BASE_DIR, slot_stem(k, slot) + '.lock')
    try:
        return time.time() - float(open(p).read() or 0) < 90
    except Exception:
        return False


def alive(k, slot):
    pr = S.procs.get((k, slot))
    if pr and pr.poll() is None:
        return True
    return lock_fresh(k, slot)                    # 사용자가 START bat로 따로 켠 경우도 실행중으로 봄


def start_bot(k, slot):
    f = bot_file(k)
    if not f:
        log('%s 봇 파일 없음 → 켜지 못함' % k)
        return
    stop = os.path.join(BASE_DIR, slot_stem(k, slot) + '.STOP')
    if os.path.exists(stop):
        os.remove(stop)
    cmd = [sys.executable, f, '--run'] + (['--slot', slot] if slot != 'champ' else [])
    kw = {'cwd': BASE_DIR}
    if WIN:
        kw['creationflags'] = subprocess.CREATE_NEW_CONSOLE
    else:
        kw.update(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    S.procs[(k, slot)] = subprocess.Popen(cmd, **kw)


def stop_bot(k, slot, wait=25):
    with open(os.path.join(BASE_DIR, slot_stem(k, slot) + '.STOP'), 'w') as f:
        f.write('stop')
    t0 = time.time()
    while time.time() - t0 < wait:
        pr = S.procs.get((k, slot))
        if (not pr or pr.poll() is not None) and not lock_fresh(k, slot):
            break
        time.sleep(1)
    S.procs.pop((k, slot), None)


def set_pause(k, on):
    p = os.path.join(BASE_DIR, slot_stem(k, 'champ') + '.PAUSE')
    if on:
        open(p, 'w').write('pause')
    elif os.path.exists(p):
        os.remove(p)


# ───────── 성적 ─────────
def read_trades(k, slot, since):
    p = trades_path(k, slot)
    out = []
    if not os.path.exists(p) or not since:
        return out
    try:
        with open(p, encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                if r.get('mode') != '정':
                    continue
                ts = datetime.strptime(r['exit_time'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=KST).timestamp()
                if ts >= since:
                    out.append(float(r['net_roi']))
    except Exception:
        pass
    return out


def stats(nets):
    n = len(nets)
    if n == 0:
        return None
    w = [x for x in nets if x > 0]
    l = [x for x in nets if x <= 0]
    aw = sum(w) / len(w) if w else 0
    al = -sum(l) / len(l) if l else 0
    return {'n': n, 'ev': sum(nets) / n, 'win': len(w) / n * 100,
            'rr': (aw / al) if (w and al > 0) else (99.0 if w else 0.0),
            'pf': (sum(w) / -sum(l)) if (l and sum(l) < 0) else (99.0 if w else 0.0)}


def judge(s):
    if not s:
        return GR + 'N/A' + X
    if s['n'] < 30:
        return Y + '보류' + X
    ok = s['ev'] > 0 and s['rr'] >= 1.5 and s['win'] >= 50
    return (G + '합격' + X) if ok else (R + '불합격' + X)


def fs(s):
    if not s:
        return GR + '0건' + X
    return '%d건 EV %s%+.2f%s RR %s%.2f%s 승률 %s%.1f%%%s PF %.2f %s' % (
        s['n'], G if s['ev'] > 0 else R, s['ev'], X, G if s['rr'] >= 1.5 else R, s['rr'], X,
        G if s['win'] >= 50 else R, s['win'], X, s['pf'], judge(s))


# ───────── 안전검사 ─────────
def banned_reason(k, p):
    for key, val in BANNED.get(k, {}).items():
        if p.get(key) == val:
            return '금지 조건 %s=%s' % (key, val)
    return None


def safety_check(k, cand, st):
    p = cand.get('params') or {}
    ban = banned_reason(k, p)
    if ban:
        return ban
    if cand.get('status') not in ('합격', 'EV후보'):
        return '최적화 결과 %s' % (cand.get('status') or '없음')
    if cand.get('status') == 'EV후보' and cand.get('held', 0) < CAND_HELD_MIN:
        return 'EV후보인데 뒤 기간에서 버틴 조합 %d개 < %d (운일 가능성)' % (cand.get('held', 0), CAND_HELD_MIN)
    sl, tp, hard = abs(float(p.get('SL', -99))), float(p.get('TP', 0)), int(p.get('HARD_MIN', 99999))
    if sl > SAFE_SL_MAX:
        return '손절 %.0f > 상한 %.0f' % (sl, SAFE_SL_MAX)
    if tp < sl * SAFE_TP_RATIO:
        return '익절 %.0f < 손절×%.1f' % (tp, SAFE_TP_RATIO)
    if hard > SAFE_HARD_MAX:
        return '최대보유 %d분 > %d분' % (hard, SAFE_HARD_MAX)
    if cand.get('desc') == st[k]['champ_desc']:
        return '챔피언과 같은 조건'
    if cand.get('desc') in jload(TRIED, []):
        return '이미 시험한 조합'
    return None


def changes_today(st, k):
    return sum(1 for t in st[k]['changes'] if datetime.fromtimestamp(t, KST).strftime('%Y-%m-%d') == today())


def backup(path, label):
    """바꾸기 전 백업. 폴더(CSV)는 archive로 옮기고 파일(설정)은 복사."""
    if not os.path.exists(path):
        return None
    os.makedirs(ARCH, exist_ok=True)
    dst = os.path.join(ARCH, now_kst().strftime('%m%d_%H%M%S_') + label + '_' + os.path.basename(path))
    for _ in range(5):
        try:
            if os.path.isdir(path):
                shutil.move(path, dst)
            else:
                shutil.copy2(path, dst)
            return dst
        except Exception:
            time.sleep(2)
    log('백업 실패(파일 사용 중?): %s' % os.path.basename(path))
    return None


# ───────── 최적화 → 도전자 투입 ─────────
def optimizer_thread(t0):
    """최적화기는 따로 실행 (그동안 감시·판정은 계속). 끝나면 메인 루프가 후보를 처리."""
    opt = sorted(glob.glob(os.path.join(BASE_DIR, OPT_PATTERN)))
    if not opt:
        log('최적화기 파일 없음 → 건너뜀')
    else:
        log('최적화 시작 (%d일, 손절≤%.0f, 익절≥손절×%.1f)' % (OPT_DAYS, SAFE_SL_MAX, SAFE_TP_RATIO))
        cmd = [sys.executable, opt[-1], '--candidate', '--days', str(OPT_DAYS), '--sl-max', str(SAFE_SL_MAX),
               '--tp-ratio', str(SAFE_TP_RATIO), '--b-sides', 'SHORT', '--exclude', TRIED]
        try:
            with open(os.path.join(EVO, 'optimizer_last.txt'), 'w', encoding='utf-8') as out:
                r = subprocess.run(cmd, cwd=BASE_DIR, stdout=out, stderr=subprocess.STDOUT, timeout=7200)
            if r.returncode != 0:
                log('최적화기 종료코드 %s (evolve_1207\\optimizer_last.txt 확인)' % r.returncode)
        except Exception as e:
            log('최적화 실패: %s' % e)
    S.opt_done = t0


def start_optimizer(st):
    if S.busy:
        return
    st['last_opt_date'] = today()
    jsave(STATE, st)
    S.busy = '최적화 중 (몇 분~수십 분 · 봇 감시·판정은 계속)'
    S.opt_done = None
    threading.Thread(target=optimizer_thread, args=(time.time(),), daemon=True).start()


def finish_optimizer(st, t0):
    S.busy = ''
    for k in BOTS:
        cp = os.path.join(BASE_DIR, BOTS[k]['tag'] + '_candidate.json')
        cand = jload(cp, None)
        if not cand or cand.get('made_ts', 0) < t0:
            log('%s 새 후보 없음' % k)
            continue
        install_challenger(k, cand, st)
    write_report(st)


def install_challenger(k, cand, st):
    b = st[k]
    if b['chal_since']:
        log('%s 후보 대기: 도전자 평가 중 (%s)' % (k, b['chal_desc']))
        return
    why = safety_check(k, cand, st)
    if why:
        log('%s 후보 거절(안전장치): %s' % (k, why))
        return
    if changes_today(st, k) >= MAX_CHANGE_PER_DAY:
        log('%s 후보 거절: 오늘 이미 교체함' % k)
        return
    d = dict(cand, status='도전자', made=now_kst().strftime('%m-%d %H:%M'))
    jsave(params_path(k, 'chal'), d)
    tried = jload(TRIED, [])
    tried.append(cand.get('desc', ''))
    jsave(TRIED, tried)
    b['chal_since'] = time.time()
    b['chal_desc'] = cand.get('desc', '')
    b['changes'].append(time.time())
    jsave(STATE, st)
    start_bot(k, 'chal')
    log('%s 도전자 투입(%s): %s' % (k, cand.get('status'), cand.get('desc', '')))


# ───────── 판정: 승격·은퇴·챔피언 정지 ─────────
def evaluate(st):
    for k in BOTS:
        b = st[k]
        cs = stats(read_trades(k, 'champ', b['champ_since']))
        if b['chal_since']:
            hs = stats(read_trades(k, 'chal', b['chal_since']))
            cw = stats(read_trades(k, 'champ', b['chal_since']))      # 같은 기간 챔피언
            age_d = (time.time() - b['chal_since']) / 86400
            ban = banned_reason(k, (jload(params_path(k, 'chal'), {}) or {}).get('params') or {})
            if ban:
                retire(k, st, ban)
            elif hs and hs['n'] >= EARLY_N and hs['ev'] <= EARLY_EV:
                retire(k, st, '조기 은퇴: %d건 EV %+.2f (≤%.0f)' % (hs['n'], hs['ev'], EARLY_EV))
            elif hs and hs['n'] >= RETIRE_N and hs['ev'] <= 0:
                retire(k, st, '30건↑ EV %+.2f' % hs['ev'])
            elif age_d >= IDLE_DAYS and (not hs or hs['n'] < IDLE_MIN):
                retire(k, st, '%d일 %d건 (신호 부족)' % (IDLE_DAYS, hs['n'] if hs else 0))
            elif (hs and hs['n'] >= PROMOTE_N and hs['ev'] > 0 and hs['rr'] >= PROMOTE_RR and hs['pf'] >= PROMOTE_PF
                  and (b['champ_paused'] or not cw or hs['ev'] > cw['ev'])):
                if changes_today(st, k) >= MAX_CHANGE_PER_DAY:
                    continue
                promote(k, st, hs, cw)
                continue
        if not b['champ_paused'] and cs and cs['n'] >= CHAMP_STOP_N and cs['ev'] <= 0:
            b['champ_paused'] = True
            set_pause(k, True)
            jsave(STATE, st)
            log('%s 챔피언 신규 진입 정지: %d건 EV %+.2f (보유분은 계속 관리, 도전자 기다림)' % (k, cs['n'], cs['ev']))


def retire(k, st, why):
    b = st[k]
    stop_bot(k, 'chal')
    backup(params_path(k, 'chal'), 'retired')
    if os.path.exists(params_path(k, 'chal')):
        os.remove(params_path(k, 'chal'))
    backup(os.path.dirname(trades_path(k, 'chal')), 'retired_csv')
    log('%s 도전자 은퇴: %s · %s' % (k, why, b['chal_desc']))
    b['chal_since'], b['chal_desc'] = None, ''
    jsave(STATE, st)


def promote(k, st, hs, cw):
    b = st[k]
    stop_bot(k, 'chal')
    stop_bot(k, 'champ')
    backup(params_path(k, 'champ'), 'old_champ')
    d = jload(params_path(k, 'chal'), {})
    d.update(status='챔피언', made=now_kst().strftime('%m-%d %H:%M'))
    jsave(params_path(k, 'champ'), d)
    os.remove(params_path(k, 'chal'))
    backup(os.path.dirname(trades_path(k, 'chal')), 'promoted_chal_csv')
    set_pause(k, False)
    log('%s ★승격: %s · 도전자 %d건 EV %+.2f RR %.2f > 챔피언 EV %s' % (
        k, b['chal_desc'], hs['n'], hs['ev'], hs['rr'], ('%+.2f' % cw['ev']) if cw else '없음'))
    b.update(champ_since=time.time(), champ_desc=b['chal_desc'], champ_paused=False, chal_since=None, chal_desc='')
    b['changes'].append(time.time())
    jsave(STATE, st)
    start_bot(k, 'champ')


# ───────── 감시·보고서 ─────────
def watchdog(st):
    for k in BOTS:
        if not bot_file(k):
            continue
        for slot in ('champ', 'chal'):
            if slot == 'chal' and not st[k]['chal_since']:
                continue
            if alive(k, slot):
                continue
            hist = [t for t in S.restarts.get((k, slot), []) if time.time() - t < 3600]
            if len(hist) >= RESTART_MAX_PER_HOUR:
                continue
            hist.append(time.time())
            S.restarts[(k, slot)] = hist
            start_bot(k, slot)
            log('%s %s 켜기%s' % (k, '챔피언' if slot == 'champ' else '도전자', '' if len(hist) == 1 else ' (재시작 %d)' % len(hist)))


def write_report(st):
    import re
    L = ['# 1207 자동진화 보고서 %s' % now_kst().strftime('%Y-%m-%d %H:%M'), '',
         '안전장치: 손절≤%.0f · 익절≥손절×%.1f · 최대보유≤%d분 · 도전자 1개 · 하루 교체 %d번 · 실거래 전환 없음' % (
             SAFE_SL_MAX, SAFE_TP_RATIO, SAFE_HARD_MAX, MAX_CHANGE_PER_DAY), '']
    for k, info in BOTS.items():
        b = st[k]
        L.append('## %s' % info['name'])
        L.append('- 챔피언 (%s부터%s): %s' % (fmt_t(b['champ_since']), ', 신규진입 정지' if b['champ_paused'] else '', b['champ_desc']))
        L.append('  - 성적: ' + fs(stats(read_trades(k, 'champ', b['champ_since']))))
        if b['chal_since']:
            L.append('- 도전자 (%s부터): %s' % (fmt_t(b['chal_since']), b['chal_desc']))
            L.append('  - 성적: ' + fs(stats(read_trades(k, 'chal', b['chal_since']))) + ' · 승격까지 %d건' % PROMOTE_N)
            L.append('  - 같은 기간 챔피언: ' + fs(stats(read_trades(k, 'champ', b['chal_since']))))
        else:
            L.append('- 도전자: 없음 (다음 09:05 최적화에서 탐색)')
        L.append('')
    L.append('## 최근 결정')
    L += ['- ' + m for m in S.msgs[-15:]]
    os.makedirs(REP, exist_ok=True)
    with open(os.path.join(REP, '1207_evolve_report_%s.md' % now_kst().strftime('%Y%m%d')), 'w', encoding='utf-8') as f:
        f.write(re.sub(r'\033\[[0-9;]*m', '', '\n'.join(L)))


def next_opt_ts():
    n = now_kst()
    t = n.replace(hour=OPT_HM[0], minute=OPT_HM[1], second=0, microsecond=0)
    if t <= n:
        t += timedelta(days=1)
    return t.timestamp()


# ───────── 화면·키 ─────────
def render(st):
    now = time.time()
    L = [C + FILE + X]
    el = int(now - S.start)
    nt = next_opt_ts()
    L.append('시작 %s · 현재 %s · 경과 %d시간 %d분' % (fmt_t(S.start), now_kst().strftime('%m-%d %H:%M:%S'), el // 3600, el % 3600 // 60))
    L.append('다음 최적화 %s (%d시간 %d분 뒤) · 최근 최적화 %s' % (fmt_t(nt), (nt - now) // 3600, (nt - now) % 3600 // 60, st['last_opt_date'] or '-'))
    L.append(GR + '[안전] 손절≤%.0f · 익절≥손절×%.1f · 최대%d분 · 도전자1 · 하루교체%d · 승격%d건 · 은퇴%d건(%d건 EV≤%.0f 조기) · B롱X · 실거래X' % (
        SAFE_SL_MAX, SAFE_TP_RATIO, SAFE_HARD_MAX, MAX_CHANGE_PER_DAY, PROMOTE_N, RETIRE_N, EARLY_N, EARLY_EV) + X)
    if S.busy:
        L.append(Y + '■ ' + S.busy + X)
    L.append('─' * 20)
    for k, info in BOTS.items():
        b = st[k]
        L.append('[%s]%s' % (info['name'], '' if bot_file(k) else R + ' 봇 파일 없음' + X))
        on = alive(k, 'champ')
        L.append(' 챔피언 %s%s · %s부터 · %s' % (
            (G + '● 실행' + X) if on else (R + '○ 꺼짐' + X), (R + ' 진입정지' + X) if b['champ_paused'] else '',
            fmt_t(b['champ_since']), b['champ_desc'][:60]))
        L.append('   ' + fs(stats(read_trades(k, 'champ', b['champ_since']))))
        if b['chal_since']:
            on = alive(k, 'chal')
            hs = stats(read_trades(k, 'chal', b['chal_since']))
            cw = stats(read_trades(k, 'champ', b['chal_since']))
            L.append(' 도전자 %s · %s부터 · %s' % ((G + '● 실행' + X) if on else (R + '○ 꺼짐' + X),
                                             fmt_t(b['chal_since']), b['chal_desc'][:60]))
            L.append('   ' + fs(hs) + ' · 승격까지 %d/%d건' % (hs['n'] if hs else 0, PROMOTE_N))
            L.append('   같은 기간 챔피언 ' + fs(cw))
        else:
            L.append(' 도전자 ' + GR + '없음 (다음 최적화에서 탐색)' + X)
    L.append('─' * 20)
    L.append('[최근 결정]')
    L += [' ' + m for m in (S.msgs[-6:] or ['아직 없음'])]
    L.append('─' * 20)
    L.append('Q+Enter 총괄만 종료(봇 계속) · S+Enter 봇까지 모두 정지 · O+Enter 지금 최적화 · 입력: ' + S.inbuf)
    L.append('기록 → evolve_1207\\ (decisions.log · reports · archive)')
    L.append(C + FILE + X)
    return L


def screen_loop(st):
    if WIN:
        os.system('')
    sys.stdout.write('\033[2J')
    while S.run:
        try:
            h = os.get_terminal_size().lines
        except Exception:
            h = 50
        try:
            L = render(st)
            if len(L) > h - 1:
                L = L[:h - 3] + L[-2:]
            sys.stdout.write('\033[H' + '\n'.join(l + '\033[K' for l in L) + '\033[J')
            sys.stdout.flush()
        except Exception as e:
            sys.stdout.write('\033[H화면 오류 %s\033[K' % e)
        time.sleep(3)


def handle(cmd, st):
    c = cmd.strip().lower()
    if c == 'q':
        S.run = False
    elif c == 's':
        S.stop_all = True
        S.run = False
    elif c == 'o':
        S.force_opt = True


def key_loop(st):
    if WIN:
        import msvcrt
        while S.run:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ('\r', '\n'):
                    handle(S.inbuf, st)
                    S.inbuf = ''
                elif ch == '\b':
                    S.inbuf = S.inbuf[:-1]
                else:
                    S.inbuf += ch
            time.sleep(0.05)
    else:
        while S.run:
            try:
                handle(input(), st)
            except EOFError:
                return


def main():
    os.chdir(BASE_DIR)
    os.makedirs(EVO, exist_ok=True)
    if os.path.exists(LOCK_FILE):
        try:
            if time.time() - float(open(LOCK_FILE).read() or 0) < 30:
                print('총괄이 이미 실행 중입니다. 종료합니다.')
                return
        except Exception:
            pass
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    S.stop_all = False
    st = load_state()
    jsave(STATE, st)
    log('총괄 시작')
    for k in BOTS:
        if st[k]['champ_paused']:
            set_pause(k, True)
    watchdog(st)
    threading.Thread(target=screen_loop, args=(st,), daemon=True).start()
    threading.Thread(target=key_loop, args=(st,), daemon=True).start()
    last_report = ''
    while S.run:
        try:
            with open(LOCK_FILE, 'w') as f:
                f.write(str(time.time()))
            if os.path.exists(STOP_FILE):
                S.stop_all = True
                break
            n = now_kst()
            due = (n.hour, n.minute) >= OPT_HM and st['last_opt_date'] != today()
            if (due or S.force_opt) and not S.busy:
                S.force_opt = False
                start_optimizer(st)
            if S.opt_done:
                t0, S.opt_done = S.opt_done, None
                finish_optimizer(st, t0)
            if time.time() - S.last_eval >= EVAL_SEC:
                S.last_eval = time.time()
                evaluate(st)
                watchdog(st)
                if last_report != n.strftime('%Y%m%d%H'):
                    last_report = n.strftime('%Y%m%d%H')
                    write_report(st)
        except Exception as e:
            log('총괄 오류: %s' % e)
        time.sleep(2)
    if S.stop_all:
        log('모든 봇 정지')
        for k in BOTS:
            for slot in ('champ', 'chal'):
                if alive(k, slot):
                    stop_bot(k, slot, wait=5)
    write_report(st)
    jsave(STATE, st)
    try:
        os.remove(LOCK_FILE)
    except Exception:
        pass
    print('\n' + FILE + ' 종료 (기록: evolve_1207)')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
