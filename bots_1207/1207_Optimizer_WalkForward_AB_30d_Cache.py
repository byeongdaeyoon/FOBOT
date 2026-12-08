# -*- coding: utf-8 -*-
# 1207 A·B봇 최적화기 (워크포워드: 앞 2/3 기간으로 조건 고르기 → 뒤 1/3 기간으로 검증)
# 1) 최근 30일 5분봉을 받아 cache_1207 폴더에 저장 (다음 실행은 저장본 사용, 12시간 지나면 새로 받음)
# 2) A 11,520개 · B 25,920개 조건 조합을 시험 (진입 필터 × 손절·익절·시간)
# 3) 앞 기간 합격(EV>0·RR≥1.5·승률≥50%·30건↑) 조합을 뒤 기간으로 검증
# 4) 검증 통과한 조합을 봇 설정파일(1207_..._params.json)로 저장 → 1207 A·B 봇이 켤 때 자동 적용
# 5) 봇 엔진(동시보유·시간당 제한 포함)으로 다시 백테스트해서 확인
# 실거래 주문 없음. 공개 시세만 읽음.
import os, sys, json, time, glob, importlib.util
import urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone

FILE = os.path.basename(__file__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE_DIR, 'cache_1207')
KST = timezone(timedelta(hours=9))
API = 'https://fapi.binance.com'
LEV = 10
COST_ROI = (0.04 + 0.05) * 2 * LEV          # 1.8
PASS_RR, PASS_WIN, MIN_TRAIN, MIN_TEST = 1.5, 50.0, 30, 10
G, R, Y, C, GR, X = '\033[92m', '\033[91m', '\033[93m', '\033[96m', '\033[90m', '\033[0m'

DAYS = 30
for i, a in enumerate(sys.argv):
    if a == '--days' and i + 1 < len(sys.argv):
        DAYS = int(sys.argv[i + 1])
ONLY = next((sys.argv[i + 1].upper() for i, a in enumerate(sys.argv) if a == '--only' and i + 1 < len(sys.argv)), 'AB')
REFRESH = '--refresh' in sys.argv
CANDIDATE = '--candidate' in sys.argv          # 자동진화 모드: 봇 설정 대신 후보 파일만 쓰고 재검증 생략


def _arg(name, default, cast=float):
    for i, a in enumerate(sys.argv):
        if a == name and i + 1 < len(sys.argv):
            return cast(sys.argv[i + 1])
    return default


SL_MAX = _arg('--sl-max', 30)                  # 안전장치: 손절 상한 (ROI)
TP_RATIO = _arg('--tp-ratio', 0.0)             # 안전장치: 익절 ≥ 손절 × 이 값
B_SIDES = tuple(_arg('--b-sides', 'SHORT', str).upper().split(','))   # 1208: 펌프 롱(따라가기) 기본 제외 — 실시간 롱 EV -18.7·꼬리손실 -41.5
EXCLUDE = set()
_ex = _arg('--exclude', '', str)
if _ex and os.path.exists(_ex):
    try:
        EXCLUDE = set(json.load(open(_ex, encoding='utf-8')))
    except Exception:
        EXCLUDE = set()

# ───────── 탐색 범위 ─────────
A_GRID = {'BREAK_N': (10, 20, 30), 'VOL_MULT': (1.2, 1.5, 2.0, 2.5), 'USE_EMA': (False, True),
          'USE_RSI': (False, True), 'USE_BTC': (False, True),
          'DIRS': (('LONG', 'SHORT'), ('LONG',), ('SHORT',))}
A_EXIT = [(sl, tp, tm) for sl in (10, 15, 20, 25) for tp in (15, 20, 30, 40, 60) for tm in ((240, 480), (720, 1440))]
B_GRID = {'CHG24_MIN': (8.0, 10.0, 15.0), 'VOL_MULT': (2.0, 3.0, 4.0), 'RSI5_MIN': (65, 75, 85),
          'PUMP1H': ((3.0, 20.0), (3.0, 40.0)), 'HALF_REQ': (False, True), 'USE_BTC': (False, True)}
B_EXIT = ([('SHORT', sl, tp, st, tm) for sl in (10, 15, 20, 30) for tp in (10, 15, 20, 30, 40)
           for st in (False, True) for tm in ((60, 120), (180, 360))] +
          [('LONG', sl, tp, False, tm) for sl in (10, 15, 20, 30) for tp in (10, 15, 20, 30, 40)
           for tm in ((60, 120), (180, 360))])


A_EXIT = [x for x in A_EXIT if x[0] <= SL_MAX and x[1] >= x[0] * TP_RATIO]
B_EXIT = [x for x in B_EXIT if x[1] <= SL_MAX and x[2] >= x[1] * TP_RATIO and x[0] in B_SIDES]


# ───────── API·캐시 ─────────
class St:
    used_w = 0
    ban_until = 0


S = St()


def api(path, params=None):
    while time.time() < S.ban_until:
        print('  API 제한, %d초 대기...' % (S.ban_until - time.time()))
        time.sleep(10)
    url = API + path + ('?' + urllib.parse.urlencode(params) if params else '')
    for _ in range(3):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=20) as r:
                S.used_w = int(r.headers.get('X-MBX-USED-WEIGHT-1M') or 0)
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            if e.code in (429, 418):
                ra = e.headers.get('Retry-After')
                S.ban_until = time.time() + (int(ra) if ra and ra.isdigit() else 120)
                print(R + '  API %d 제한 걸림' % e.code + X)
                return None
            time.sleep(2)
        except Exception:
            time.sleep(2)
    return None


def pace():
    time.sleep(0.2)
    if S.used_w >= 1000:                       # 다른 봇들과 같은 IP 한도(2400) 나눠 씀 → 1000에서 쉼
        print(GR + '  API 가중치 %d → 30초 쉼' % S.used_w + X)
        time.sleep(30)


def fetch(sym, iv, need):
    out, end = [], None
    now_ms = time.time() * 1000
    for _ in range(20):
        pace()
        p = {'symbol': sym, 'interval': iv, 'limit': 1000}
        if end:
            p['endTime'] = end
        d = api('/fapi/v1/klines', p)
        if not d:
            break
        k = [(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5]))
             for x in d if int(x[6]) <= now_ms]
        out = k + out
        if len(out) >= need or len(d) < 990:
            break
        end = int(d[0][0]) - 1
    return out[-need:]


def cache_get(name, maker, max_age=12 * 3600):
    path = os.path.join(CACHE, name + '.json')
    if not REFRESH and os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    v = maker()
    if v:
        os.makedirs(CACHE, exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(v, f)
        os.replace(path + '.tmp', path)
    return v


def load_market():
    def mk_syms():
        d = api('/fapi/v1/exchangeInfo')
        return sorted(s['symbol'] for s in d['symbols'] if s.get('quoteAsset') == 'USDT'
                      and s.get('contractType') == 'PERPETUAL' and s.get('status') == 'TRADING') if d else None

    def mk_tick():
        d = api('/fapi/v1/ticker/24hr')
        return {x['symbol']: [float(x['priceChangePercent']), float(x['quoteVolume'])] for x in d} if d else None
    syms = cache_get('_symbols', mk_syms)
    tick = cache_get('_tick24h', mk_tick)
    return set(syms or []), {k: tuple(v) for k, v in (tick or {}).items()}


def load_bars(sym, need):
    v = cache_get('%s_5m_%dd' % (sym, DAYS), lambda: fetch(sym, '5m', need))
    return [tuple(x) for x in v] if v else []


# ───────── 공용 계산 (봇과 같은 규칙) ─────────
def ema(vals, n):
    k = 2 / (n + 1)
    out, e = [], None
    for v in vals:
        e = v if e is None else v * k + e * (1 - k)
        out.append(e)
    return out


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    ag, al = g / n, l / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def agg(b5, m):
    span = 300000 * m
    out, idx = [], []
    i, n = 0, len(b5)
    while i < n and b5[i][0] % span != 0:
        i += 1
    while i + m <= n:
        g = b5[i:i + m]
        if g[-1][0] - g[0][0] != 300000 * (m - 1):
            i += 1
            while i < n and b5[i][0] % span != 0:
                i += 1
            continue
        out.append((g[0][0], g[0][1], max(x[2] for x in g), min(x[3] for x in g), g[-1][4], sum(x[5] for x in g)))
        idx.append(i + m - 1)
        i += m
    return out, idx


class BtcCtx:
    """봇의 bt_btc_at 과 같은 계산 (닫힌 1H 봉 80개로 EMA20/50·RSI·1H 변화)."""
    def __init__(self, b1h):
        self.b, self.memo = b1h, {}

    def at(self, t_ms):
        lo, hi = 0, len(self.b)
        while lo < hi:
            mid = (lo + hi) // 2
            if self.b[mid][0] + 3600000 <= t_ms:
                lo = mid + 1
            else:
                hi = mid
        if lo not in self.memo:
            s = self.b[max(0, lo - 80):lo]
            if len(s) < 55:
                self.memo[lo] = {'chg1h': 0.0, 'rsi': 50.0, 'e20': None, 'e50': None}
            else:
                c = [x[4] for x in s]
                self.memo[lo] = {'chg1h': (c[-1] / s[-1][1] - 1) * 100, 'rsi': rsi(c[-60:]) or 50,
                                 'e20': ema(c, 20)[-1], 'e50': ema(c, 50)[-1]}
        return self.memo[lo]


def roi_of(side, e, px):
    return ((px - e) if side == 'LONG' else (e - px)) / e * 100 * LEV


def px_of(side, e, roi):
    d = roi / 100 / LEV
    return e * (1 + d) if side == 'LONG' else e * (1 - d)


def sim(b5, i, side, sl, tp, tmin, hard, stop_px=None):
    """봇 bt_sim 과 같은 규칙: 같은 봉에서 손절·익절 둘 다 닿으면 손절. (순ROI, 청산시각초) 또는 None."""
    if i >= len(b5):
        return None
    e = b5[i][1]
    slp = px_of(side, e, -sl)
    if stop_px:
        slp = max(slp, stop_px) if side == 'LONG' else min(slp, stop_px)
    tpp = px_of(side, e, tp)
    end = min(len(b5), i + hard // 5 + 1)
    for k in range(i, end):
        t, o, h, l, c, v = b5[k]
        age = (k - i + 1) * 5
        if side == 'LONG':
            if l <= slp:
                return roi_of(side, e, min(o, slp)) - COST_ROI, t / 1000 + 300
            if h >= tpp:
                return tp - COST_ROI, t / 1000 + 300
        else:
            if h >= slp:
                return roi_of(side, e, max(o, slp)) - COST_ROI, t / 1000 + 300
            if l <= tpp:
                return tp - COST_ROI, t / 1000 + 300
        g = roi_of(side, e, c)
        if (age >= tmin and g < 0) or age >= hard:
            return g - COST_ROI, t / 1000 + 300
    return None


# ───────── A 후보 진입 (가장 느슨한 조건으로 모으고, 특징을 기록) ─────────
def a_candidates(sym, b5, btc):
    b15, idx = agg(b5, 3)
    out = []
    for j in range(60, len(b15)):
        L = b15[j]
        rng = L[2] - L[3]
        if rng <= 0 or abs(L[4] - L[1]) / rng < 0.5:
            continue
        vols = [x[5] for x in b15[j - 20:j]]
        av = sum(vols) / 20
        if av <= 0 or L[5] / av < 1.2:
            continue
        up, dn = L[4] > L[1], L[4] < L[1]
        brk = 0
        for n in (10, 20, 30):
            win = b15[j - n:j]
            if up and L[4] > max(x[2] for x in win):
                brk = n
            elif dn and L[4] < min(x[3] for x in win):
                brk = n
        if not brk:
            continue
        sl_ = b15[max(0, j - 98):j + 1]
        c = [x[4] for x in sl_]
        e20, e50 = ema(c, 20), ema(c, 50)
        side = 'LONG' if up else 'SHORT'
        ext = (L[4] / e20[-1] - 1) * 100 if up else (1 - L[4] / e20[-1]) * 100
        if ext > 3.0:
            continue
        r = rsi(c[-60:])
        if r is None:
            continue
        if up:
            ema_ok = e20[-1] > e50[-1] and e50[-1] > e50[-5]
            rsi_ok = 55 <= r <= 75
        else:
            ema_ok = e20[-1] < e50[-1] and e50[-1] < e50[-5]
            rsi_ok = 25 <= r <= 45
        ei = idx[j] + 1
        if ei >= len(b5):
            continue
        b = btc.at(b5[ei][0])
        btc_ok = True if b['e20'] is None else ((b['e20'] > b['e50']) if up else (b['e20'] < b['e50']))
        out.append({'sym': sym, 'ei': ei, 't': b5[ei][0] / 1000, 'side': side, 'brk': brk, 'vr': L[5] / av,
                    'ema': ema_ok, 'rsi': rsi_ok, 'btc': btc_ok})
    return out


def a_pass(e, p):
    return (e['brk'] >= p['BREAK_N'] and e['vr'] >= p['VOL_MULT'] and e['side'] in p['DIRS'] and
            (e['ema'] or not p['USE_EMA']) and (e['rsi'] or not p['USE_RSI']) and (e['btc'] or not p['USE_BTC']))


# ───────── B 후보 진입 ─────────
def b_candidates(sym, b5, btc):
    out = []
    for j in range(300, len(b5) - 1):
        L, P = b5[j], b5[j - 1]
        if not (L[4] < L[1] and L[4] < P[4]):
            continue
        chg24 = (L[4] / b5[j - 288][4] - 1) * 100
        if chg24 < 8.0:
            continue
        best = None
        for i in range(j - 1, max(20, j - 6), -1):
            t, o, h, l, c, v = b5[i]
            if not (c > o and (c / o - 1) * 100 >= 1.0):
                continue
            av = sum(x[5] for x in b5[i - 20:i]) / 20
            if av <= 0:
                continue
            r_ = v / av
            if best is None or r_ > best[1]:
                best = (i, r_)
        if not best or best[1] < 2.0:
            continue
        ci, ratio = best
        clim = b5[ci]
        if L[5] >= clim[5]:
            continue
        r5 = rsi([x[4] for x in b5[max(0, ci - 40):ci + 1]])
        if r5 is None or r5 < 65:
            continue
        pump1h = (L[4] / b5[j - 12][1] - 1) * 100
        if not (3.0 <= pump1h < 40.0):
            continue
        chigh = max(x[2] for x in b5[ci:j + 1])
        b = btc.at(b5[j + 1][0])
        out.append({'sym': sym, 'ei': j + 1, 't': b5[j + 1][0] / 1000, 'chg': chg24, 'vr': ratio, 'r5': r5,
                    'p1h': pump1h, 'half': L[4] <= (clim[1] + clim[4]) / 2,
                    'stop': max(chigh * 1.003, L[4] * 1.01),
                    'btcblk': b['chg1h'] >= 1.0 and b['rsi'] >= 70})
    return out


def b_pass(e, p):
    return (e['chg'] >= p['CHG24_MIN'] and e['vr'] >= p['VOL_MULT'] and e['r5'] >= p['RSI5_MIN'] and
            e['p1h'] < p['PUMP1H'][1] and (e['half'] or not p['HALF_REQ']) and not (p['USE_BTC'] and e['btcblk']))


# ───────── 평가 ─────────
def stats(nets):
    n = len(nets)
    if n == 0:
        return None
    w = [x for x in nets if x > 0]
    l = [x for x in nets if x <= 0]
    aw = sum(w) / len(w) if w else 0
    al = -sum(l) / len(l) if l else 0
    return {'n': n, 'ev': sum(nets) / n, 'win': len(w) / n * 100,
            'rr': (aw / al) if (w and l and al > 0) else (99.0 if w and not l else 0.0),
            'pf': (sum(w) / -sum(l)) if l and sum(l) < 0 else 99.0}


def passed(s, nmin):
    return s and s['n'] >= nmin and s['ev'] > 0 and s['rr'] >= PASS_RR and s['win'] >= PASS_WIN


def evaluate(ids, cands, outc, split_t, ban_sec):
    """종목별 겹치지 않게(보유 중 재진입 금지) + 손실 뒤 금지시간. 앞/뒤 기간 순ROI 목록."""
    busy = {}
    tr, te = [], []
    for k in ids:
        e = cands[k]
        o = outc[k]
        if o is None or busy.get(e['sym'], 0) > e['t']:
            continue
        net, xt = o
        busy[e['sym']] = xt + (ban_sec if net <= 0 else 0)
        (tr if e['t'] < split_t else te).append(net)
    return stats(tr), stats(te)


def grid(d):
    keys = list(d)
    out = [{}]
    for k in keys:
        out = [dict(x, **{k: v}) for x in out for v in d[k]]
    return out


def fmt(s):
    if not s:
        return '%4s %7s %5s %7s' % (0, 'N/A', 'N/A', 'N/A')
    return '%4d %+7.2f %5.2f %6.1f%%' % (s['n'], s['ev'], s['rr'], s['win'])


def optimize(name, cands, entry_grid, exits, outcome_fn, pass_fn, split_t, ban_sec, describe):
    print('\n' + C + '[%s] 후보 진입 %d개 · 진입조건 %d × 청산조건 %d = %d개 조합 시험' % (
        name, len(cands), len(entry_grid), len(exits), len(entry_grid) * len(exits)) + X)
    cands.sort(key=lambda e: e['t'])
    t0 = time.time()
    outs = []
    for xi, x in enumerate(exits):
        outs.append([outcome_fn(e, x) for e in cands])
        if xi % 10 == 9:
            print(GR + '  청산 시뮬레이션 %d/%d (%.0f초)' % (xi + 1, len(exits), time.time() - t0) + X)
    res = []
    for p in entry_grid:
        ids = [k for k, e in enumerate(cands) if pass_fn(e, p)]
        if len(ids) < MIN_TRAIN:
            continue
        for xi, x in enumerate(exits):
            a, b = evaluate(ids, cands, outs[xi], split_t, ban_sec)
            if a and a['n'] >= MIN_TRAIN:
                res.append((p, x, a, b))
    print(GR + '  평가 끝 (%.0f초, 표본 충분한 조합 %d개)' % (time.time() - t0, len(res)) + X)
    ptrain = [r for r in res if passed(r[2], MIN_TRAIN)]
    mode = '합격'
    pool = ptrain
    if not ptrain:
        mode = 'EV후보'
        pool = [r for r in res if r[2]['ev'] > 0]
    pool.sort(key=lambda r: (-r[2]['ev'] * min(1, r[2]['n'] / 60)))   # 표본 적은 조합은 EV 깎아서 순위
    pool = [r for r in pool if describe(r[0], r[1]) not in EXCLUDE]   # 이미 시험한 조합 제외
    top = pool[:20]
    held = 0
    best = None
    lines = []
    lines.append('앞 기간 합격 조합 %d개 / 전체 %d개 · 순위 기준: 앞 기간 EV (뒤 기간은 검증에만 사용)' % (len(ptrain), len(res)))
    lines.append(' 순위 | 앞 기간  건  EV%    RR   승률 | 뒤 기간  건  EV%    RR   승률 | 검증 | 조건')
    for i, (p, x, a, b) in enumerate(top, 1):
        if mode == '합격':
            ok = passed(b, MIN_TEST)
            stv = '합격' if ok else ('EV+' if (b and b['n'] >= MIN_TEST and b['ev'] > 0) else '탈락')
        else:
            ok = b and b['n'] >= MIN_TEST and b['ev'] > 0 and a['rr'] >= 1.0
            stv = 'EV+' if ok else '탈락'
        held += 1 if stv in ('합격', 'EV+') else 0
        if best is None and stv == '합격':
            best = (p, x, a, b, '합격')
        lines.append(' %3d  | %s | %s | %s | %s' % (i, fmt(a), fmt(b),
                                                   (G if stv == '합격' else Y if stv == 'EV+' else R) + stv + X,
                                                   describe(p, x)))
    if best is None:
        for p, x, a, b in top:
            if b and b['n'] >= MIN_TEST and b['ev'] > 0:
                best = (p, x, a, b, 'EV후보')
                break
    if best:
        best = best + (held,)
    lines.append('상위 %d개 중 뒤 기간에서도 버틴 조합: %d개 %s' % (
        len(top), held, '(많을수록 운이 아닐 가능성 ↑)' if top else ''))
    for l in lines:
        print(l)
    return best, lines, len(res), len(ptrain)


def a_describe(p, x):
    return '%d봉돌파 거래량%.1f %s EMA%s RSI%s BTC%s | 손절%d 익절%d %d/%d분' % (
        p['BREAK_N'], p['VOL_MULT'], '/'.join(d[0] for d in p['DIRS']), 'O' if p['USE_EMA'] else 'X',
        'O' if p['USE_RSI'] else 'X', 'O' if p['USE_BTC'] else 'X', x[0], x[1], x[2][0], x[2][1])


def b_describe(p, x):
    return '%s 24H%.0f 거래량%.0f RSI%d 1H<%.0f 절반%s BTC%s | 손절%d 익절%d 구조%s %d/%d분' % (
        x[0], p['CHG24_MIN'], p['VOL_MULT'], p['RSI5_MIN'], p['PUMP1H'][1], 'O' if p['HALF_REQ'] else 'X',
        'O' if p['USE_BTC'] else 'X', x[1], x[2], 'O' if x[3] else 'X', x[4][0], x[4][1])


def save_params(tag, params, status, a, b, desc, held=0):
    path = os.path.join(BASE_DIR, tag + ('_candidate.json' if CANDIDATE else '_params.json'))
    if not CANDIDATE and os.path.exists(path):         # 자동진화가 관리하는 챔피언 설정은 덮어쓰지 않음
        try:
            if json.load(open(path, encoding='utf-8')).get('status') == '챔피언':
                path = os.path.join(BASE_DIR, tag + '_candidate.json')
                print(Y + '  챔피언 설정은 자동진화가 관리 → 후보 파일로만 저장' + X)
        except Exception:
            pass
    d = {'status': status, 'made': datetime.now(KST).strftime('%m-%d %H:%M'), 'made_ts': time.time(), 'days': DAYS,
         'params': params, 'train': a, 'test': b, 'desc': desc, 'held': held}
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    return path


def bot_recheck(pattern, tick, syms, b1h, data):
    """봇 파일을 불러 최적화값 적용 → 봇 엔진(동시보유·시간당 제한 포함)으로 전체 기간 백테스트."""
    fs = glob.glob(os.path.join(BASE_DIR, pattern))
    if not fs:
        print(Y + '  봇 파일(%s)이 같은 폴더에 없어 재검증 생략' % pattern + X)
        return
    spec = importlib.util.spec_from_file_location('botmod_' + pattern[:6], fs[0])
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.apply_params()
    m.BT_DAYS = DAYS
    m.load_symbols = lambda: (setattr(m.S, 'syms', set(syms)) or True)
    m.upd_ticker = lambda: (setattr(m.S, 'tick', dict(tick)) or True)

    def fh(sym, iv, need):
        if sym == 'BTCUSDT' and iv == '1h':
            return b1h
        return data.get(sym) or load_bars(sym, need)
    m.fetch_hist = fh
    print('\n' + C + '──── 봇 엔진 재검증: %s ────' % os.path.basename(fs[0]) + X)
    m.run_backtest()


def main():
    os.chdir(BASE_DIR)
    if os.name == 'nt':
        os.system('')
    print(C + FILE + X)
    print('기간 %d일 (앞 %d일로 고르고 뒤 %d일로 검증) · 비용 %.1f%% 반영 · 펀딩 제외' % (DAYS, DAYS * 2 // 3, DAYS - DAYS * 2 // 3, COST_ROI))
    syms, tick = load_market()
    if not syms or not tick:
        print(R + '바이낸스 연결 실패' + X)
        return
    need = DAYS * 288 + 300
    b1h = [tuple(x) for x in cache_get('BTCUSDT_1h_%dd' % DAYS, lambda: fetch('BTCUSDT', '1h', DAYS * 24 + 120))]
    btc = BtcCtx(b1h)
    vol = sorted(((v[1], s) for s, v in tick.items() if s in syms and s != 'BTCUSDT' and not s.startswith('USDC')),
                 reverse=True)
    a_univ = [s for qv, s in vol if qv >= 50e6][:40]
    mid = [s for qv, s in vol if qv >= 20e6][10:70]
    up = sorted(((v[0], s) for s, v in tick.items() if s in syms and v[1] >= 20e6 and s != 'BTCUSDT'), reverse=True)
    b_univ = mid + [s for _, s in up[:20] if s not in mid]
    todo = sorted(set((a_univ if 'A' in ONLY else []) + (b_univ if 'B' in ONLY else [])))
    data = {}
    print('5분봉 받기/불러오기: %d종목 (처음엔 몇 분 걸림, 다음부턴 저장본 사용)' % len(todo))
    for n, s in enumerate(todo, 1):
        data[s] = load_bars(s, need)
        if n % 10 == 0 or n == len(todo):
            print(GR + '  %d/%d 완료' % (n, len(todo)) + X)
    allt = [b[0] for v in data.values() for b in v[:1]]
    t_start = (max(allt) / 1000 + 300 * 300) if allt else time.time() - DAYS * 86400
    split_t = t_start + (time.time() - t_start) * 2 / 3
    print('검증 시작 시각(이후는 뒤 기간): ' + datetime.fromtimestamp(split_t, KST).strftime('%m-%d %H:%M'))
    report = [FILE, datetime.now(KST).strftime('%Y-%m-%d %H:%M'), '기간 %d일' % DAYS]

    if 'A' in ONLY:
        ca = []
        for s in a_univ:
            if len(data.get(s, [])) > 600:
                ca += a_candidates(s, data[s], btc)
        best, lines, nres, npass = optimize(
            'A', ca, grid(A_GRID), A_EXIT,
            lambda e, x: sim(data[e['sym']], e['ei'], e['side'], x[0], x[1], x[2][0], x[2][1]),
            a_pass, split_t, 120 * 60, a_describe)
        report += ['', '[A]'] + lines
        if best:
            p, x, a, b, st, held = best
            params = dict(p, DIRS=list(p['DIRS']), SL=-float(x[0]), TP=float(x[1]), TIME_MIN=x[2][0], HARD_MIN=x[2][1])
            path = save_params('1207_TrendBreakoutA', params, st, a, b, a_describe(p, x), held)
            print((G if st == '합격' else Y) + '▶ A 선택(%s): %s' % (st, a_describe(p, x)) + X)
            print('  저장: ' + path)
            report.append('선택(%s): %s' % (st, a_describe(p, x)))
            if not CANDIDATE:
                bot_recheck('1207_Virtual_TrendBreakoutA*.py', tick, syms, b1h, data)
        else:
            print(R + '▶ A: 앞·뒤 기간 모두 EV 플러스인 조합 없음 → 설정 저장 안 함 (이 전략은 지금 장에서 엣지 없음)' + X)
            save_params('1207_TrendBreakoutA', {}, '불합격', None, None, '')
            report.append('선택 없음 (불합격)')

    if 'B' in ONLY:
        cb = []
        for s in b_univ:
            if len(data.get(s, [])) > 600:
                cb += b_candidates(s, data[s], btc)

        def b_out(e, x):
            side, sl, tp, st, tm = x
            return sim(data[e['sym']], e['ei'], side, sl, tp, tm[0], tm[1], e['stop'] if st else None)
        best, lines, nres, npass = optimize('B', cb, grid(B_GRID), B_EXIT, b_out, b_pass, split_t, 60 * 60, b_describe)
        report += ['', '[B]'] + lines
        if best:
            p, x, a, b, st, held = best
            params = dict(p, PUMP1H=list(p['PUMP1H']), SIDE=x[0], SL=-float(x[1]), TP=float(x[2]),
                          USE_STRUCT=x[3], TIME_MIN=x[4][0], HARD_MIN=x[4][1])
            path = save_params('1207_PumpShortRR_B', params, st, a, b, b_describe(p, x), held)
            print((G if st == '합격' else Y) + '▶ B 선택(%s): %s' % (st, b_describe(p, x)) + X)
            print('  저장: ' + path)
            report.append('선택(%s): %s' % (st, b_describe(p, x)))
            if not CANDIDATE:
                bot_recheck('1207_Virtual_PumpShortRR_B*.py', tick, syms, b1h, data)
        else:
            print(R + '▶ B: 앞·뒤 기간 모두 EV 플러스인 조합 없음 → 설정 저장 안 함 (이 전략은 지금 장에서 엣지 없음)' + X)
            save_params('1207_PumpShortRR_B', {}, '불합격', None, None, '')
            report.append('선택 없음 (불합격)')

    import re
    path = os.path.join(BASE_DIR, '1207_Optimizer_report%s.txt' % ('_auto' if CANDIDATE else ''))
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(re.sub(r'\033\[[0-9;]*m', '', x) for x in report))
    print('\n보고서: ' + path)
    print(GR + '※ 수만 개 조합 중 고른 것이라 운으로 좋아 보일 수 있음 → 뒤 기간 검증 + 가상매매 30건으로 꼭 다시 확인' + X)


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
