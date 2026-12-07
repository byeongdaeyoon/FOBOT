# -*- coding: utf-8 -*-
# 1207 가상 B봇: 펌프 숏 손익비 개선판 (1205 그림자 → 1206 v2 → 1207 B)
# 진입: 24H +10%↑ 종목의 5분 클라이맥스(거래량 3배·RSI75↑) 뒤 거래량 감소 음봉이 클라이맥스 몸통 절반 아래 마감
# 청산: 클라이맥스 고가 손절(최대 -20) · 익절 +40 · 3시간 지나 손실이면 정리 · 최대 6시간 · 본전보호·트레일 없음
# 실행: --run (가상매매) / --backtest (최근 14일 과거 캔들 검증). 실거래 주문 없음.
import os, sys, json, time, csv, threading, unicodedata
import urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone

FILE = os.path.basename(__file__)
STEM = os.path.splitext(FILE)[0]
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
KST = timezone(timedelta(hours=9))
WIN = os.name == 'nt'
API = 'https://fapi.binance.com'

# ───────── 공통 비용 ─────────
LEV = 10
MARGIN = 10.0                 # 거래당 가상 증거금 USDT
FEE = 0.04                    # 편도 수수료 % (가격 기준)
SLIP = 0.05                   # 편도 슬리피지 % (가격 기준)
COST_ROI = (FEE + SLIP) * 2 * LEV   # 왕복 비용 1.8 (ROI%)

# 합격 기준 (모든 봇 공통)
PASS_EV, PASS_RR, PASS_WIN = 0.0, 1.5, 50.0

# 조회 주기 (초) — API 가중치 절약
MARK_SEC = 10                 # premiumIndex 전체 1회 (가중치 10)
TICKER_SEC = 60               # 24hr 전체 1회 (가중치 40)
BTC_SEC = 300
DAILY_SEC = 600
WEIGHT_SOFT = 900             # 1분 가중치 900↑ 이면 스캔 쉼 (한도 2400)

# ═════════ 전략 B: 펌프 클라이맥스 (숏 또는 반대 롱) ═════════
TAG = '1207_PumpShortRR_B'
BOT_NAME = 'B 펌프클라이맥스'
SIDE = 'SHORT'                # 최적화값이 'LONG'(펌프 지속 따라가기)으로 바꿀 수 있음
SCAN_SEC = 60
TOPN = 8                      # 스캔당 5분봉 조회 후보 수
CHG24_MIN = 10.0              # 24H 상승률 (최적화: 8/10/15)
QVOL_MIN = 20e6
VOL_MULT = 3.0                # 클라이맥스 거래량 배수 (최적화: 2/3/4)
BODY_PCT = 1.0                # 클라이맥스 양봉 몸통 1%↑ (고정)
RSI5_MIN = 75                 # 클라이맥스 5분 RSI (최적화: 65/75/85)
PUMP1H = (3.0, 30.0)          # 최근 1시간 상승 범위 (최적화: 상한 20/40)
HALF_REQ = True               # 확인봉이 클라이맥스 몸통 절반 아래 마감 (최적화: 켬/끔)
USE_BTC = True                # BTC 1H +1%·RSI70↑ 이면 차단 (최적화: 켬/끔)
USE_STRUCT = True             # 클라이맥스 고가 위 구조손절 (숏만, 최적화: 켬/끔)
STOP_BUF = 0.3
STOP_MIN_PCT = 1.0
PER_HOUR = 2
PER_DAY = 20
MAX_HOLD = 3
LOSS_BAN_MIN = 60
DAY_LOSS_BAN = 2
BTC_BLOCK_1H = 1.0
BTC_BLOCK_RSI = 70

SL = -20.0
TP = 40.0
TRAIL_TRIG = None
TRAIL_GAP = 10.0
BE_TRIG = None
BE_LOCK = 0.0
TIME_MIN = 180
TIME_ROI = 0.0
HARD_MIN = 360
LIQ = -95.0
PARAM_KEYS = ('SIDE', 'CHG24_MIN', 'VOL_MULT', 'RSI5_MIN', 'PUMP1H', 'HALF_REQ', 'USE_BTC', 'USE_STRUCT',
              'SL', 'TP', 'TIME_MIN', 'HARD_MIN')
DIRS = (SIDE,)


def build_cond():
    full = [
        '[진입] %s: 24H+%.0f%%↑ 5분 클라이맥스(거래량%.0f배·몸통%.0f%%·RSI%d↑)' % (
            '숏' if SIDE == 'SHORT' else '롱(펌프 지속)', CHG24_MIN, VOL_MULT, BODY_PCT, RSI5_MIN),
        '  →다음봉 거래량감소+음봉%s · 1H +%.0f~%.0f%% · BTC필터 %s' % (
            '+몸통절반 아래' if HALF_REQ else '', PUMP1H[0], PUMP1H[1], '켬' if USE_BTC else '끔'),
        '  시간당%d·하루%d·동시%d · 손실%d분/당일2패 금지' % (PER_HOUR, PER_DAY, MAX_HOLD, LOSS_BAN_MIN),
        '[청산] 손절%d%s · 익절+%d · %d분 지나 손실이면 정리 · 최대 %d분 · 비용%.1f' % (
            SL, '·고가구조손절' if (USE_STRUCT and SIDE == 'SHORT') else '', TP, TIME_MIN, HARD_MIN, COST_ROI),
    ]
    short = '[진입] 펌프 클라이맥스 %.0f배→음봉 %s [청산] SL%d TP+%d' % (VOL_MULT, SIDE, SL, TP)
    return full, short


COND_LINES, COND_SHORT = build_cond()


def find_climax(b5, j):
    """j = 확인봉 인덱스. j-1~j-5 중 조건 맞는 양봉 가운데 거래량 배수가 가장 큰 봉."""
    best = None
    for i in range(j - 1, max(20, j - 6), -1):
        t, o, h, l, c, v = b5[i]
        if not (c > o and (c / o - 1) * 100 >= BODY_PCT):
            continue
        base = [x[5] for x in b5[i - 20:i]]
        av = sum(base) / len(base)
        if av <= 0:
            continue
        r = v / av
        if best is None or r > best[1]:
            best = (i, r)
    return best


def sig_core(b5, chg24=None):
    """닫힌 5분봉 목록(마지막=확인봉) → 신호 dict 또는 None. 실시간·백테스트·최적화 공용 규칙."""
    if len(b5) < 60:
        return None
    j = len(b5) - 1
    L, P = b5[j], b5[j - 1]
    if not (L[4] < L[1] and L[4] < P[4]):
        return None
    cm = find_climax(b5, j)
    if not cm or cm[1] < VOL_MULT:
        return None
    ci, ratio = cm
    clim = b5[ci]
    if L[5] >= clim[5]:
        return None
    if HALF_REQ and L[4] > (clim[1] + clim[4]) / 2:
        return None
    r5 = rsi([x[4] for x in b5[max(0, ci - 40):ci + 1]])
    if r5 is None or r5 < RSI5_MIN:
        return None
    pump1h = (L[4] / b5[j - 12][1] - 1) * 100
    if not (PUMP1H[0] <= pump1h < PUMP1H[1]):
        return None
    chigh = max(x[2] for x in b5[ci:])
    stop_px = None
    if USE_STRUCT and SIDE == 'SHORT':
        stop_px = max(chigh * (1 + STOP_BUF / 100), L[4] * (1 + STOP_MIN_PCT / 100))
    return {'side': SIDE, 'score': ratio, 'stop_px': stop_px, 'tag': 'B숏' if SIDE == 'SHORT' else 'B롱',
            'why': '클라이맥스%.1f배 RSI%.0f 1H+%.0f%%' % (ratio, r5, pump1h)}


def btc_allow(side, b):
    return not (USE_BTC and b.get('chg1h', 0) >= BTC_BLOCK_1H and b.get('rsi', 50) >= BTC_BLOCK_RSI)


def live_signals(now):
    c = []
    for s, (chg, qv) in S.tick.items():
        if s in S.syms and s != 'BTCUSDT' and chg >= CHG24_MIN and qv >= QVOL_MIN:
            if can_enter_sym(s, now):
                continue
            c.append((chg, s))
    c.sort(reverse=True)
    out = []
    for chg, s in c[:TOPN]:
        k = klines(s, '5m', 70)
        sg = sig_core(k) if k else None
        if sg:
            sg['sym'] = s
            sg['why'] = '24H+%.0f%% ' % chg + sg['why']
            out.append(sg)
    return out


def bt_universe(tick):
    v = sorted(((qv, s) for s, (chg, qv) in tick.items()
                if s in S.syms and s != 'BTCUSDT' and qv >= QVOL_MIN), reverse=True)
    mid = [s for _, s in v[10:70]]
    up = sorted(((chg, s) for s, (chg, qv) in tick.items() if s in S.syms and qv >= QVOL_MIN), reverse=True)
    for _, s in up[:20]:
        if s not in mid and s != 'BTCUSDT':
            mid.append(s)
    return mid


def bt_signals(sym, b5):
    out = []
    for j in range(300, len(b5)):
        chg24 = (b5[j][4] / b5[j - 288][4] - 1) * 100
        if chg24 < CHG24_MIN:
            continue
        sg = sig_core(b5[j - 69:j + 1])
        if sg:
            sg['why'] = '24H+%.0f%% ' % chg24 + sg['why']
            out.append((j + 1, sg))
    return out


# ═════════ 아래는 A·B 공통 엔진 ═════════
# 칸(slot): champ = 챔피언(기본), chal = 도전자. 자동진화 총괄(1207_AutoEvolve)이 --slot chal 로 따로 켬
SLOT = next((sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == '--slot' and i + 1 < len(sys.argv)), 'champ')
SLOT_KOR = {'champ': '챔피언', 'chal': '도전자'}.get(SLOT, SLOT)
TAG_BASE = TAG
if SLOT != 'champ':
    TAG = TAG + '_' + SLOT
    STEM = STEM + '_' + SLOT
DAILY_LOSS_STOP = -100.0      # 안전장치: 이 칸의 오늘 실현 순ROI 합이 -100 이하면 오늘 신규 진입 정지
CSV_DIR = os.path.join(BASE_DIR, 'csv_' + TAG)
TRADES_CSV = os.path.join(CSV_DIR, TAG + '_trades.csv')
DAILY_CSV = os.path.join(CSV_DIR, TAG + '_DailyPerf.csv')
STATE_JSON = os.path.join(CSV_DIR, TAG + '_state.json')
ERR_LOG = os.path.join(CSV_DIR, TAG + '_error.log')
BT_CSV = os.path.join(CSV_DIR, TAG + '_Backtest_trades.csv')
BT_TXT = os.path.join(CSV_DIR, TAG + '_Backtest_summary.txt')
PARAMS_JSON = os.path.join(BASE_DIR, TAG + '_params.json')   # 1207 최적화기가 만든 설정
PARAM_STATUS = '기본값'
STOP_FILE = os.path.join(BASE_DIR, STEM + '.STOP')
LOCK_FILE = os.path.join(BASE_DIR, STEM + '.lock')

G, R, Y, W, C, GR, X = ('\033[92m', '\033[91m', '\033[93m', '\033[97m',
                         '\033[96m', '\033[90m', '\033[0m')


# ───────── 지표 ─────────
def ema(vals, n):
    k = 2 / (n + 1)
    out = []
    e = None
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
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def agg(b5, m):
    """5분봉을 m개씩(15분=3) 시각 경계에 맞춰 묶음. (묶은 봉, 각 묶음의 마지막 5분봉 인덱스)."""
    span = 300000 * m
    out, idx = [], []
    i = 0
    n = len(b5)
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


# ───────── 글자폭·색 ─────────
def dw(s):
    n, skip = 0, False
    for ch in s:
        if ch == '\033':
            skip = True
            continue
        if skip:
            if ch == 'm':
                skip = False
            continue
        n += 2 if unicodedata.east_asian_width(ch) in ('W', 'F') else 1
    return n


def pad(s, w):
    return s + ' ' * max(0, w - dw(s))


def clip(s, w):
    if dw(s) <= w:
        return s
    out, n, skip = '', 0, False
    for ch in s:
        if ch == '\033':
            skip = True
        if skip:
            out += ch
            if ch == 'm':
                skip = False
            continue
        cw = 2 if unicodedata.east_asian_width(ch) in ('W', 'F') else 1
        if n + cw > w - 1:
            break
        out += ch
        n += cw
    return out + '…' + X


def f2(v, sign=True):
    if v is None:
        return 'N/A'
    return ('%+.2f' if sign else '%.2f') % v


def c_ev(v):
    if v is None:
        return GR + 'N/A' + X
    return (G if v > PASS_EV else R if v < 0 else W) + '%+.2f' % v + X


def c_rr(v):
    if v is None:
        return GR + 'N/A' + X
    return (G if v >= PASS_RR else R) + '%.2f' % v + X


def c_win(v):
    if v is None:
        return GR + 'N/A' + X
    return (G if v >= PASS_WIN else R) + '%.2f%%' % v + X


def c_roi(v):
    if v is None:
        return GR + 'N/A' + X
    return (G if v > 0 else R if v < 0 else W) + '%+.2f%%' % v + X


def now_kst():
    return datetime.now(KST)


def kst_date(ts):
    return datetime.fromtimestamp(ts, KST).strftime('%Y-%m-%d')


def hm(ts):
    return datetime.fromtimestamp(ts, KST).strftime('%H:%M')


def beep():
    try:
        if WIN:
            import winsound
            winsound.Beep(1200, 300)
        else:
            sys.stdout.write('\a')
    except Exception:
        pass


# ───────── 상태 ─────────
class St:
    pass


S = St()
S.lock = threading.RLock()
S.run = True
S.start = time.time()
S.syms = set()
S.marks = {}          # sym -> (mark, fundingRate, nextFundingTime ms)
S.tick = {}           # sym -> (chg24, qvol)
S.btc = {'chg1h': 0.0, 'rsi': 50.0, 'e20': None, 'e50': None, 't': 0}
S.pos = {}
S.trades = []
S.bans = {}
S.day_loss = {}
S.entries = []
S.back60 = []
S.blk = {}
S.used_w = 0
S.ban_until = 0
S.ban_code = 0
S.err = 0
S.last_err = ''
S.last_scan = 0
S.last_daily = 0
S.daily_msg = ''
S.inbuf = ''
S.no = 0


def blk(k):
    S.blk[k] = S.blk.get(k, 0) + 1


def log_error(where):
    import traceback
    try:
        os.makedirs(CSV_DIR, exist_ok=True)
        with open(ERR_LOG, 'a', encoding='utf-8') as f:
            f.write('[%s] %s\n%s\n' % (now_kst().strftime('%Y-%m-%d %H:%M:%S'), where, traceback.format_exc()))
    except Exception:
        pass


# ───────── API ─────────
def api(path, params=None):
    if time.time() < S.ban_until:
        return None
    url = API + path + ('?' + urllib.parse.urlencode(params) if params else '')
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=15) as r:
            try:
                S.used_w = int(r.headers.get('X-MBX-USED-WEIGHT-1M') or 0)
            except Exception:
                pass
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        if e.code in (429, 418):
            ra = e.headers.get('Retry-After')
            sec = int(ra) if ra and ra.isdigit() else (120 if e.code == 429 else 600)
            S.ban_until = time.time() + sec
            S.ban_code = e.code
            beep()
        S.err += 1
        S.last_err = 'HTTP %s' % e.code
    except Exception as e:
        S.err += 1
        S.last_err = str(e)[:40]
    return None


def load_symbols():
    d = api('/fapi/v1/exchangeInfo')
    if not d:
        return False
    S.syms = {s['symbol'] for s in d.get('symbols', [])
              if s.get('quoteAsset') == 'USDT' and s.get('contractType') == 'PERPETUAL'
              and s.get('status') == 'TRADING'}
    return bool(S.syms)


def upd_marks():
    d = api('/fapi/v1/premiumIndex')
    if not d:
        return False
    m = {}
    for x in d:
        try:
            m[x['symbol']] = (float(x['markPrice']), float(x.get('lastFundingRate') or 0),
                              int(x.get('nextFundingTime') or 0))
        except Exception:
            pass
    with S.lock:
        S.marks = m
    return True


def upd_ticker():
    d = api('/fapi/v1/ticker/24hr')
    if not d:
        return False
    t = {}
    for x in d:
        try:
            t[x['symbol']] = (float(x['priceChangePercent']), float(x['quoteVolume']))
        except Exception:
            pass
    with S.lock:
        S.tick = t
    return True


def klines(sym, iv, lim, end=None):
    p = {'symbol': sym, 'interval': iv, 'limit': lim}
    if end:
        p['endTime'] = end
    d = api('/fapi/v1/klines', p)
    if not d:
        return None
    now_ms = time.time() * 1000
    return [(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5]))
            for k in d if int(k[6]) <= now_ms]          # 닫힌 봉만


def btc_ctx(b1h):
    if not b1h or len(b1h) < 55:
        return {'chg1h': 0.0, 'rsi': 50.0, 'e20': None, 'e50': None}
    c = [x[4] for x in b1h]
    return {'chg1h': (c[-1] / b1h[-1][1] - 1) * 100, 'rsi': rsi(c[-60:]) or 50,
            'e20': ema(c, 20)[-1], 'e50': ema(c, 50)[-1]}


def upd_btc():
    k = klines('BTCUSDT', '1h', 120)
    if not k:
        return
    d = btc_ctx(k)
    d['t'] = time.time()
    with S.lock:
        S.btc = d


def btc_state():
    b = S.btc['chg1h']
    return '상승' if b >= 0.2 else '하락' if b <= -0.2 else '횡보'


def btc_rel(side):
    s = btc_state()
    if s == '횡보':
        return '횡보'
    return '순방향' if (s == '상승') == (side == 'LONG') else '역방향'


# ───────── 진입 ─────────
def can_enter_sym(sym, now):
    if S.bans.get(sym, 0) > now:
        return '금지'
    if S.day_loss.get(kst_date(now) + '|' + sym, 0) >= DAY_LOSS_BAN:
        return '당일2패'
    if ('정|' + sym) in S.pos:
        return '보유중'
    return None


def scan():
    now = time.time()
    S.last_scan = now
    with S.lock:
        held = sum(1 for p in S.pos.values() if p['mode'] == '정')
        S.entries = [t for t in S.entries if now - t < 86400 * 2]
        hour_n = sum(1 for t in S.entries if now - t < 3600)
        day_n = sum(1 for t in S.entries if kst_date(t) == kst_date(now))
    if held >= MAX_HOLD:
        blk('동시'); return
    if hour_n >= PER_HOUR:
        blk('시간당'); return
    if day_n >= PER_DAY:
        blk('하루'); return
    if S.used_w >= WEIGHT_SOFT:
        blk('API'); return
    with S.lock:
        today_sum = sum(t['net'] for t in S.trades if t['mode'] == '정' and t['date'] == kst_date(now))
    if today_sum <= DAILY_LOSS_STOP:
        blk('일손실정지'); return
    if os.path.exists(os.path.join(BASE_DIR, STEM + '.PAUSE')):
        blk('총괄정지'); return
    sigs = live_signals(now)
    sigs.sort(key=lambda x: -x['score'])
    for sg in sigs:
        if not btc_allow(sg['side'], S.btc):
            blk('BTC'); continue
        open_pos(sg)
        return


def open_pos(sg):
    now = time.time()
    sym = sg['sym']
    with S.lock:
        m = S.marks.get(sym)
        if not m:
            return
        px = m[0]
        if sg.get('stop_px') and px >= sg['stop_px']:
            blk('손절선위'); return
        opp = 'SHORT' if sg['side'] == 'LONG' else 'LONG'
        for mode, side in (('정', sg['side']), ('리', opp)):
            S.pos[mode + '|' + sym] = {
                'mode': mode, 'side': side, 'sym': sym, 'tag': sg['tag'], 'entry': px, 'cur': px,
                't': now, 'gross': 0.0, 'mfe': 0.0, 'mae': 0.0, 'mae15': 0.0, 'fund': 0.0,
                'nf': m[2], 'stop_px': sg.get('stop_px') if mode == '정' else None, 'why': sg['why'],
                'btc_rel': btc_rel(side), 'btc1h': S.btc['chg1h']}
        S.entries.append(now)
    save_state()


# ───────── 청산 규칙 (실시간·백테스트 공용) ─────────
def roi_of(side, e, px):
    return ((px - e) if side == 'LONG' else (e - px)) / e * 100 * LEV


def px_of(side, e, roi):
    d = roi / 100 / LEV
    return e * (1 + d) if side == 'LONG' else e * (1 - d)


def exit_reason(p, g, px, age_min):
    if g <= LIQ:
        return 'LIQ'
    if g <= SL:
        return 'SL'
    sp = p.get('stop_px')
    if sp and ((p['side'] == 'SHORT' and px >= sp) or (p['side'] == 'LONG' and px <= sp)):
        return '구조손절'
    if g >= TP:
        return 'TP'
    if TRAIL_TRIG and p['mfe'] >= TRAIL_TRIG and g <= p['mfe'] - TRAIL_GAP:
        return 'TRAIL'
    if BE_TRIG and p['mfe'] >= BE_TRIG and g <= BE_LOCK:
        return '본전보호'
    if age_min >= TIME_MIN and g < TIME_ROI:
        return '시간정리'
    if age_min >= HARD_MIN:
        return '최대보유'
    return None


def update_positions():
    now = time.time()
    changed = False
    with S.lock:
        for key, p in list(S.pos.items()):
            m = S.marks.get(p['sym'])
            if not m:
                continue
            px, rate, nft = m
            g = roi_of(p['side'], p['entry'], px)
            p['cur'], p['gross'] = px, g
            p['mfe'] = max(p['mfe'], g)
            p['mae'] = min(p['mae'], g)
            age = (now - p['t']) / 60
            if age <= 15:
                p['mae15'] = min(p['mae15'], g)
            if p['nf'] and now * 1000 >= p['nf']:          # 펀딩 정산 추정
                amt = p.get('rate', rate) * 100 * LEV
                p['fund'] += -amt if p['side'] == 'SHORT' else amt
                p['nf'] = nft if nft > now * 1000 else p['nf'] + 8 * 3600 * 1000
            p['rate'] = rate
            reason = exit_reason(p, g, px, age)
            pay = (rate < 0) if p['side'] == 'SHORT' else (rate > 0)
            if not reason and pay and g < 0 and p['nf'] and 0 < p['nf'] - now * 1000 < 300000:
                reason = '펀딩전정리'
            if reason:
                close_pos(key, p, reason, now)
                changed = True
        for b in list(S.back60):
            m = S.marks.get(b['sym'])
            t = next((x for x in S.trades if x['no'] == b['no']), None)
            if not t:
                S.back60.remove(b); continue
            if m and ((b['side'] == 'SHORT' and m[0] <= b['entry']) or
                      (b['side'] == 'LONG' and m[0] >= b['entry'])):
                t['back60'] = 1
                S.back60.remove(b); changed = True
            elif now >= b['until']:
                t['back60'] = 0
                S.back60.remove(b); changed = True
    if changed:
        write_trades()
        save_state()


def verdict_trade(net, mfe, mae15, reason):
    if net > 0:
        if reason == 'TP' or (mfe > 0 and net / mfe >= 0.5):
            return '계획대로'
        return '수익반납'
    if mfe >= 20:
        return '수익반납'
    if mae15 <= -15:
        return '진입직후역행'
    return '손절'


def make_trade(p, reason, exit_t, exit_px, gross):
    net = gross - COST_ROI - p['fund']
    return {'mode': p['mode'], 'tag': p['tag'], 'sym': p['sym'], 'side': p['side'],
            'entry_t': p['t'], 'exit_t': exit_t, 'entry': p['entry'], 'exit': exit_px,
            'hold_min': (exit_t - p['t']) / 60, 'gross': gross, 'fund': p['fund'], 'net': net,
            'mfe': p['mfe'], 'mae': p['mae'], 'mae15': p['mae15'], 'reason': reason,
            'verdict': verdict_trade(net, p['mfe'], p['mae15'], reason),
            'btc_rel': p['btc_rel'], 'btc1h': p['btc1h'], 'why': p['why'], 'back60': '',
            'date': kst_date(exit_t)}


def close_pos(key, p, reason, now):
    t = make_trade(p, reason, now, p['cur'], p['gross'])
    S.no += 1
    t['no'] = S.no
    S.trades.append(t)
    del S.pos[key]
    if p['mode'] == '정' and t['net'] <= 0:
        S.bans[p['sym']] = now + LOSS_BAN_MIN * 60
        dk = kst_date(now) + '|' + p['sym']
        S.day_loss[dk] = S.day_loss.get(dk, 0) + 1
    if reason in ('SL', '구조손절', 'LIQ'):
        S.back60.append({'no': t['no'], 'sym': p['sym'], 'side': p['side'],
                         'entry': p['entry'], 'until': now + 3600})


# ───────── 저장 ─────────
TCOLS = ['no', 'date', 'mode', 'tag', 'sym', 'side', 'entry_time', 'exit_time', 'entry', 'exit',
         'hold_min', 'gross_roi', 'fund_roi', 'net_roi', 'net_price_pct', 'pnl_usdt', 'mfe', 'mae',
         'mae15', 'back60', 'reason', 'verdict', 'btc_rel', 'btc1h', 'why_in']


def fmt_t(ts):
    return datetime.fromtimestamp(ts, KST).strftime('%Y-%m-%d %H:%M:%S')


def write_atomic(path, rows, header):
    os.makedirs(CSV_DIR, exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    os.replace(tmp, path)


def trade_rows(tr):
    return [[t.get('no', i + 1), t['date'], t['mode'], t['tag'], t['sym'], t['side'],
             fmt_t(t['entry_t']), fmt_t(t['exit_t']), '%.8g' % t['entry'], '%.8g' % t['exit'],
             '%.1f' % t['hold_min'], '%.2f' % t['gross'], '%.2f' % t['fund'], '%.2f' % t['net'],
             '%.2f' % (t['net'] / LEV), '%.4f' % (t['net'] / 100 * MARGIN), '%.2f' % t['mfe'],
             '%.2f' % t['mae'], '%.2f' % t['mae15'], t['back60'], t['reason'], t['verdict'],
             t['btc_rel'], '%.2f' % t['btc1h'], t['why']] for i, t in enumerate(tr)]


def write_trades():
    with S.lock:
        tr = list(S.trades)
    try:
        write_atomic(TRADES_CSV, trade_rows(tr), TCOLS)
    except Exception:
        S.daily_msg = Y + '거래CSV 저장 실패(엑셀 열림?) 재시도' + X


def load_trades():
    if not os.path.exists(TRADES_CSV):
        return

    def ts(s):
        return datetime.strptime(s, '%Y-%m-%d %H:%M:%S').replace(tzinfo=KST).timestamp()
    with open(TRADES_CSV, encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            try:
                S.trades.append({
                    'no': int(r['no']), 'date': r['date'], 'mode': r['mode'], 'tag': r['tag'],
                    'sym': r['sym'], 'side': r['side'], 'entry_t': ts(r['entry_time']),
                    'exit_t': ts(r['exit_time']), 'entry': float(r['entry']), 'exit': float(r['exit']),
                    'hold_min': float(r['hold_min']), 'gross': float(r['gross_roi']),
                    'fund': float(r['fund_roi']), 'net': float(r['net_roi']), 'mfe': float(r['mfe']),
                    'mae': float(r['mae']), 'mae15': float(r['mae15']),
                    'back60': int(r['back60']) if r['back60'] in ('0', '1') else '',
                    'reason': r['reason'], 'verdict': r['verdict'], 'btc_rel': r['btc_rel'],
                    'btc1h': float(r['btc1h']), 'why': r['why_in']})
            except Exception:
                continue
    S.no = max([t['no'] for t in S.trades] or [0])


def save_state():
    with S.lock:
        d = {'pos': S.pos, 'bans': S.bans, 'day_loss': S.day_loss, 'entries': S.entries,
             'back60': S.back60}
        try:
            os.makedirs(CSV_DIR, exist_ok=True)
            tmp = STATE_JSON + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, STATE_JSON)
        except Exception:
            pass


def load_state():
    if not os.path.exists(STATE_JSON):
        return
    try:
        with open(STATE_JSON, encoding='utf-8') as f:
            d = json.load(f)
        S.pos = d.get('pos', {})
        S.bans = d.get('bans', {})
        S.day_loss = d.get('day_loss', {})
        S.entries = d.get('entries', [])
        S.back60 = d.get('back60', [])
    except Exception:
        pass


# ───────── 통계·판정 ─────────
def stats(ts):
    n = len(ts)
    if n == 0:
        return None
    nets = [t['net'] for t in ts]
    w = [x for x in nets if x > 0]
    l = [x for x in nets if x <= 0]
    aw = sum(w) / len(w) if w else None
    al = abs(sum(l) / len(l)) if l else None
    rr = aw / al if (aw is not None and al) else None
    pf = (sum(w) / abs(sum(l))) if (l and sum(l) != 0) else None
    return {'n': n, 'win': len(w) / n * 100, 'rr': rr, 'ev': sum(nets) / n, 'pf': pf,
            'min': min(t['mae'] for t in ts), 'pnl': sum(nets) / 100 * MARGIN,
            'aw': aw, 'al': al}


def judge_txt(s):
    if not s:
        return 'N/A'
    if s['n'] < 30:
        return '보류'
    ok = s['ev'] > PASS_EV and (s['rr'] or 0) >= PASS_RR and s['win'] >= PASS_WIN
    if ok and s['ev'] >= 1 and (s['rr'] or 0) >= 2 and (s['pf'] or 0) >= 1.5:
        return '우수'
    return '합격' if ok else '불합격'


def judge(s):
    t = judge_txt(s)
    return {'N/A': GR, '보류': Y, '우수': G, '합격': G}.get(t, R) + t + X


def checklist(fw):
    if len(fw) < 30:
        return None
    s = stats(fw)
    loss = [t for t in fw if t['net'] <= 0]
    win = [t for t in fw if t['net'] > 0]
    adv = sum(1 for t in loss if t['mae15'] <= -20) / len(loss) * 100 if loss else 0
    keep = (sum(t['net'] / t['mfe'] for t in win if t['mfe'] > 0) / len(win) * 100) if win else 0
    gave = sum(1 for t in loss if t['mfe'] >= 20) / len(loss) * 100 if loss else 0
    sl = [t for t in fw if t['reason'] in ('SL', '구조손절', 'LIQ') and t['back60'] in (0, 1)]
    back = sum(t['back60'] for t in sl) / len(sl) * 100 if sl else 0
    return {'entry': adv < 25, 'tp': keep >= 50 and gave < 30,
            'sl': (s['rr'] or 0) >= 1 and back < 40}


def write_daily():
    with S.lock:
        tr = list(S.trades)
    dates = sorted({t['date'] for t in tr}, reverse=True) + ['전체기간']
    rows = []
    for d in dates:
        dt = tr if d == '전체기간' else [t for t in tr if t['date'] == d]
        fw = [t for t in dt if t['mode'] == '정']
        groups = [('전체', '정방향', fw)]
        for side in ('LONG', 'SHORT'):
            groups.append(('방향', side, [t for t in fw if t['side'] == side]))
        groups.append(('정/리버스', '정방향', fw))
        groups.append(('정/리버스', '리버스', [t for t in dt if t['mode'] == '리']))
        for tg in sorted({t['tag'] for t in fw}):
            groups.append(('전략', tg, [t for t in fw if t['tag'] == tg]))
        for rel in ('순방향', '역방향', '횡보'):
            groups.append(('BTC', rel, [t for t in fw if t['btc_rel'] == rel]))
        for sy in sorted({t['sym'] for t in fw}):
            groups.append(('종목', sy, [t for t in fw if t['sym'] == sy]))
        for g, item, ts in groups:
            s = stats(ts)
            if not s:
                rows.append([d, g, item, 0] + ['N/A'] * 8)
                continue
            rows.append([d, g, item, s['n'], f2(s['ev']), f2(s['ev'] / LEV), f2(s['rr'], False),
                         '%.2f' % s['win'], f2(s['pf'], False), '%.4f' % s['pnl'], '%.2f' % s['min'],
                         judge_txt(s)])
    try:
        write_atomic(DAILY_CSV, rows, ['날짜', '구분', '항목', '청산건수', 'EV%(증거금)', 'EV%(가격)',
                                       'RR', '승률%', 'PF', '실현순손익USDT', '최저ROI%', '판정'])
        S.last_daily = time.time()
        S.daily_msg = ''
    except Exception:
        S.last_daily = time.time() - DAILY_SEC + 60
        S.daily_msg = Y + '날짜별CSV 저장 실패(엑셀 열림?) 1분 뒤 재시도' + X


# ═════════ 14일 백테스트 ═════════
BT_DAYS = 14


def bt_wait():
    time.sleep(0.25)
    while time.time() < S.ban_until:
        print('  API 제한 %s, %d초 대기...' % (S.ban_code, S.ban_until - time.time()))
        time.sleep(10)
    if S.used_w >= 1500:
        print('  API 가중치 %d, 30초 쉼...' % S.used_w)
        time.sleep(30)


def fetch_hist(sym, iv, need):
    out, end = [], None
    for _ in range(12):
        bt_wait()
        k = klines(sym, iv, 1000, end)
        if k is None and time.time() < S.ban_until:
            continue
        if not k:
            break
        out = k + out
        if len(out) >= need or len(k) < 990:
            break
        end = k[0][0] - 1
    return out[-need:]


def bt_btc_at(b1h, t_ms):
    """t_ms 시점까지 닫힌 BTC 1H 봉으로 문맥 계산."""
    lo, hi = 0, len(b1h)
    while lo < hi:
        mid = (lo + hi) // 2
        if b1h[mid][0] + 3600000 <= t_ms:
            lo = mid + 1
        else:
            hi = mid
    return btc_ctx(b1h[max(0, lo - 80):lo])


def bt_sim(b5, i, sg, sym, b1h):
    """5분봉 i번째 시가로 진입해 청산까지. 같은 봉에서 손절·익절 둘 다 닿으면 손절로 봄(보수적)."""
    if i >= len(b5):
        return None
    side = sg['side']
    e = b5[i][1]
    t0 = b5[i][0] / 1000
    ctx = bt_btc_at(b1h, b5[i][0])
    p = {'mode': '정', 'tag': sg['tag'], 'sym': sym, 'side': side, 'entry': e, 't': t0,
         'mfe': 0.0, 'mae': 0.0, 'mae15': 0.0, 'fund': 0.0, 'stop_px': sg.get('stop_px'), 'why': sg['why'],
         'btc_rel': '순방향' if ((ctx['chg1h'] >= 0) == (side == 'LONG')) else '역방향',
         'btc1h': ctx['chg1h']}
    if abs(ctx['chg1h']) < 0.2:
        p['btc_rel'] = '횡보'
    for k in range(i, len(b5)):
        t, o, h, l, c, v = b5[k]
        adv, fav = (l, h) if side == 'LONG' else (h, l)
        age = (k - i + 1) * 5
        # 1) 불리한 쪽 먼저: 손절선 = 가장 가까운 것
        stops = [(px_of(side, e, SL), 'SL')]
        if p['stop_px']:
            stops.append((p['stop_px'], '구조손절'))
        if TRAIL_TRIG and p['mfe'] >= TRAIL_TRIG:
            stops.append((px_of(side, e, p['mfe'] - TRAIL_GAP), 'TRAIL'))
        if BE_TRIG and p['mfe'] >= BE_TRIG:
            stops.append((px_of(side, e, BE_LOCK), '본전보호'))
        if side == 'LONG':
            sp, rs = max(stops)
            hit = adv <= sp
            fill = min(o, sp) if hit else None
        else:
            sp, rs = min(stops)
            hit = adv >= sp
            fill = max(o, sp) if hit else None
        p['mae'] = min(p['mae'], roi_of(side, e, adv))
        if age <= 15:
            p['mae15'] = min(p['mae15'], roi_of(side, e, adv))
        if hit:
            return make_trade(p, rs, t / 1000 + 300, fill, roi_of(side, e, fill))
        # 2) 유리한 쪽: 익절
        tp_px = px_of(side, e, TP)
        if (side == 'LONG' and fav >= tp_px) or (side == 'SHORT' and fav <= tp_px):
            p['mfe'] = TP
            return make_trade(p, 'TP', t / 1000 + 300, tp_px, TP)
        p['mfe'] = max(p['mfe'], roi_of(side, e, fav))
        g = roi_of(side, e, c)
        if age >= TIME_MIN and g < TIME_ROI:
            return make_trade(p, '시간정리', t / 1000 + 300, c, g)
        if age >= HARD_MIN:
            return make_trade(p, '최대보유', t / 1000 + 300, c, g)
    return None                                          # 기간 끝까지 보유 → 제외


def bt_print_table(title, rows, out):
    out.append(title)
    out.append('  %-14s %4s %8s %6s %8s %6s  %s' % ('구분', '건', 'EV%', 'RR', '승률', 'PF', '판정'))
    for name, s in rows:
        if not s:
            out.append('  %-14s %4d %8s %6s %8s %6s  %s' % (name, 0, 'N/A', 'N/A', 'N/A', 'N/A', 'N/A'))
            continue
        out.append('  %-14s %4d %+8.2f %6s %7.2f%% %6s  %s' % (
            name, s['n'], s['ev'], f2(s['rr'], False), s['win'], f2(s['pf'], False), judge_txt(s)))


def run_backtest():
    os.makedirs(CSV_DIR, exist_ok=True)
    print(C + FILE + X)
    print('%d일 백테스트 시작 (%s) · 가상 진입·청산 규칙 그대로 · 비용 %.1f%% 반영 · 펀딩 제외' % (BT_DAYS, BOT_NAME, COST_ROI))
    print('설정: ' + PARAM_STATUS)
    for line in COND_LINES:
        print(line)
    if not load_symbols() or not upd_ticker():
        print(R + '바이낸스 연결 실패: ' + S.last_err + X)
        return
    syms = bt_universe(S.tick)
    need = BT_DAYS * 288 + 300
    b1h = fetch_hist('BTCUSDT', '1h', BT_DAYS * 24 + 120)
    events = []
    data = {}
    for n, s in enumerate(syms, 1):
        b5 = fetch_hist(s, '5m', need)
        print('  [%d/%d] %-14s 5분봉 %d개' % (n, len(syms), s, len(b5)), end='')
        if len(b5) < 400:
            print(' (부족, 건너뜀)')
            continue
        data[s] = b5
        sg = bt_signals(s, b5)
        print(' · 신호 %d' % len(sg))
        for i, x in sg:
            if i < len(b5):
                events.append((b5[i][0], -x['score'], s, i, x))
    events.sort(key=lambda x: (x[0], x[1]))
    trades, open_ = [], []
    entries, bans, dayloss = [], {}, {}
    skip = {}
    for t_ms, _, s, i, sg in events:
        t = t_ms / 1000
        open_ = [o for o in open_ if o[0] > t]
        why = None
        if any(o[1] == s for o in open_):
            why = '보유중'
        elif len(open_) >= MAX_HOLD:
            why = '동시'
        elif sum(1 for x in entries if t - x < 3600) >= PER_HOUR:
            why = '시간당'
        elif sum(1 for x in entries if kst_date(x) == kst_date(t)) >= PER_DAY:
            why = '하루'
        elif bans.get(s, 0) > t or dayloss.get(kst_date(t) + '|' + s, 0) >= DAY_LOSS_BAN:
            why = '종목금지'
        elif not btc_allow(sg['side'], bt_btc_at(b1h, t_ms)):
            why = 'BTC'
        if why:
            skip[why] = skip.get(why, 0) + 1
            continue
        tr = bt_sim(data[s], i, sg, s, b1h)
        if not tr:
            continue
        trades.append(tr)
        entries.append(t)
        open_.append((tr['exit_t'], s))
        if tr['net'] <= 0:
            bans[s] = tr['exit_t'] + LOSS_BAN_MIN * 60
            dk = kst_date(tr['exit_t']) + '|' + s
            dayloss[dk] = dayloss.get(dk, 0) + 1
    out = []
    if not trades:
        out.append(Y + '백테스트 청산 0건 — 조건이 너무 엄격하거나 데이터 부족' + X)
    else:
        trades.sort(key=lambda x: x['entry_t'])
        half = len(trades) // 2
        s_all = stats(trades)
        rows = [('전체', s_all), ('앞 절반', stats(trades[:half])), ('뒤 절반', stats(trades[half:]))]
        for side in DIRS:
            rows.append((side, stats([x for x in trades if x['side'] == side])))
        for rel in ('순방향', '역방향', '횡보'):
            rows.append(('BTC ' + rel, stats([x for x in trades if x['btc_rel'] == rel])))
        bt_print_table('\n[백테스트 %d일 성적] 기준: EV>0 · RR≥%.1f · 승률≥%.0f%%' % (BT_DAYS, PASS_RR, PASS_WIN), rows, out)
        reasons = sorted({x['reason'] for x in trades})
        bt_print_table('\n[청산 사유별]', [(r, stats([x for x in trades if x['reason'] == r])) for r in reasons], out)
        days = sorted({x['date'] for x in trades}, reverse=True)
        bt_print_table('\n[날짜별]', [(d, stats([x for x in trades if x['date'] == d])) for d in days], out)
        bysym = sorted(((stats([x for x in trades if x['sym'] == s])['ev'], s) for s in {x['sym'] for x in trades}))
        out.append('\n[종목] 하위: ' + ', '.join('%s %+.1f' % (s.replace('USDT', ''), v) for v, s in bysym[:5]))
        out.append('       상위: ' + ', '.join('%s %+.1f' % (s.replace('USDT', ''), v) for v, s in bysym[-5:][::-1]))
        out.append('\n[진입 보류] ' + (' '.join('%s %d' % kv for kv in sorted(skip.items(), key=lambda x: -x[1])) or '0'))
        out.append('평균이익 %s · 평균손실 %s · 본전승률 %s · 하루 평균 %.1f건' % (
            f2(s_all['aw']), f2(-(s_all['al'] or 0)),
            ('%.1f%%' % (100 / (1 + s_all['rr']))) if s_all['rr'] else 'N/A', len(trades) / BT_DAYS))
        a, b = stats(trades[:half]), stats(trades[half:])
        stable = a and b and a['ev'] > 0 and b['ev'] > 0
        j = judge_txt(s_all)
        if j in ('합격', '우수') and stable:
            msg = G + '결론: 합격 · 앞뒤 모두 EV+ → 가상매매로 30건 확인 진행' + X
        elif s_all['ev'] > 0:
            msg = Y + '결론: EV+ 이지만 %s → 가상매매로 관찰, 실거래 금지' % ('앞뒤 한쪽 −' if not stable else '합격선 미달') + X
        else:
            msg = R + '결론: EV − → 이 조건으로 실거래 금지, 조건 수정 필요' + X
        out.append(msg)
        out.append(GR + '※ 지금 거래대금 상위 종목으로 과거를 본 것이라 실제보다 좋게 나올 수 있음(선택 편향)' + X)
    for line in out:
        print(line)
    try:
        write_atomic(BT_CSV, trade_rows(trades), TCOLS)
        with open(BT_TXT, 'w', encoding='utf-8') as f:
            import re
            f.write(FILE + '\n' + fmt_t(time.time()) + '\n' + '\n'.join(re.sub(r'\033\[[0-9;]*m', '', x) for x in out))
        print('\n저장: ' + BT_CSV)
        print('      ' + BT_TXT)
    except Exception as e:
        print(Y + '저장 실패: %s' % e + X)


# ═════════ 화면 ═════════
LV = [(7, 4, 3, 2, True, True), (7, 4, 3, 1, True, True), (7, 4, 3, 1, False, True),
      (5, 4, 3, 1, False, False), (3, 4, 3, 1, False, False), (0, 4, 3, 1, False, False),
      (0, 2, 1, 1, False, False), (0, 1, 1, 0, False, False)]
SEP = '─' * 20


def row_stat(name, s, w=12):
    if not s:
        return pad(' ' + name, w) + '   0  ' + GR + 'N/A' + X
    return (pad(' ' + name, w) + '%4d  ' % s['n'] + pad(c_ev(s['ev']), 8) + ' ' +
            pad(c_rr(s['rr']), 5) + ' ' + pad(c_win(s['win']), 7) + ' ' + judge(s))


def self_lines(fw, rv):
    good, bad = [], []
    s = stats(fw)
    if s:
        tp = [t for t in fw if t['reason'] in ('TP', 'TRAIL') and t['net'] > 0]
        if tp:
            good.append('익절 %d건 평균 %+.2f%%' % (len(tp), sum(t['net'] for t in tp) / len(tp)))
        if s['rr']:
            be = 100 / (1 + s['rr'])
            (good if s['win'] >= be else bad).append('본전승률 %.0f%% vs 실제 %.0f%%' % (be, s['win']))
        for side in DIRS:
            ds = stats([t for t in fw if t['side'] == side])
            if ds and ds['n'] >= 5 and len(DIRS) > 1:
                (good if ds['ev'] > 0 else bad).append('%s EV %+.2f(%d건)' % (side, ds['ev'], ds['n']))
        loss = [t for t in fw if t['net'] <= 0]
        if loss:
            adv = sum(1 for t in loss if t['verdict'] == '진입직후역행') / len(loss) * 100
            if adv >= 25:
                bad.append('진입직후역행 %.0f%%' % adv)
        cnt = {}
        for t in loss:
            cnt[t['sym']] = cnt.get(t['sym'], 0) + 1
        rep = [k.replace('USDT', '') + str(v) for k, v in sorted(cnt.items(), key=lambda x: -x[1]) if v >= 2]
        if rep:
            bad.append('반복손실 ' + ','.join(rep[:3]))
    r = stats(rv)
    if s and r and r['n'] >= 5:
        (bad if r['ev'] > s['ev'] else good).append('리버스 EV %+.2f vs 정 %+.2f' % (r['ev'], s['ev']))
    return good, bad


def next_entry_txt(now):
    hour = sorted(t for t in S.entries if now - t < 3600)
    if len(hour) >= PER_HOUR:
        sec = int(hour[0] + 3600 - now)
        return '다음 진입 %02d:%02d' % (sec // 60, sec % 60)
    return '다음 스캔 %d초' % max(0, int(S.last_scan + SCAN_SEC - now))


def render(height, width=100):
    now = time.time()
    with S.lock:
        tr = list(S.trades)
        pos = list(S.pos.values())
    today = kst_date(now)
    fw = [t for t in tr if t['mode'] == '정']
    rv = [t for t in tr if t['mode'] == '리']
    fw_t = [t for t in fw if t['date'] == today]
    fw_w = [t for t in fw if t['exit_t'] >= now - 7 * 86400]
    s_all, s_w, s_t = stats(fw), stats(fw_w), stats(fw_t)
    hp = [p for p in pos if p['mode'] == '정']
    rp = [p for p in pos if p['mode'] == '리']
    L = []
    for lvi, (days, nh, nc, ns, full, btcrow) in enumerate(LV):
        L = [C + FILE + X + ' ' + (G if SLOT == 'champ' else Y) + '[' + SLOT_KOR + ']' + X + (Y + ' 약식' + X if lvi else '')]
        el = int(now - S.start)
        L.append('시작 %s · 현재 %s · 경과 %d시간 %d분' % (
            datetime.fromtimestamp(S.start, KST).strftime('%m-%d %H:%M'),
            now_kst().strftime('%m-%d %H:%M:%S'), el // 3600, el % 3600 // 60))
        bs = btc_state()
        L.append('BTC %s 1H %+.2f%% RSI %.0f · 롱 %s 숏 %s' % (
            (G if bs == '상승' else R if bs == '하락' else W) + bs + X, S.btc['chg1h'], S.btc['rsi'],
            (G + '허용' + X) if ('LONG' in DIRS and btc_allow('LONG', S.btc)) else (GR + '차단' + X),
            (G + '허용' + X) if ('SHORT' in DIRS and btc_allow('SHORT', S.btc)) else (GR + '차단' + X)))
        L.append('설정: ' + ((G if '최적화값' in PARAM_STATUS else Y) + PARAM_STATUS + X))
        if now < S.ban_until:
            L.append(R + '■ API %d 제한! %d초 뒤 재개 (호출 중지)' % (S.ban_code, S.ban_until - now) + X)
        L.extend(COND_LINES if full else [COND_SHORT])
        L.append(SEP)
        hold = s_w and s_w['n'] < 30
        tag = (Y + ' 보류(%d건)' % s_w['n'] + X) if hold else ''
        if s_w:
            core = (Y + '승률 %.2f%%  RR %s  EV %+.2f%%' % (s_w['win'], f2(s_w['rr'], False), s_w['ev']) + X) if hold \
                else '승률 %s  RR %s  EV %s' % (c_win(s_w['win']), c_rr(s_w['rr']), c_roi(s_w['ev']))
        else:
            core = GR + '승률 N/A  RR N/A  EV N/A' + X
        L.append('[3대 핵심 성과지표] 1주' + tag + ' ' + core)
        ck = checklist(fw_w)
        if ck:
            def ok(b):
                return (G + '적정' + X) if b else (R + '부적정' + X)
            L.append('[3대 핵심 개선 체크리스트] ①진입 %s ②익절 %s ③손절 %s' % (ok(ck['entry']), ok(ck['tp']), ok(ck['sl'])))
            parts = [t for b, t in ((ck['entry'], '진입 직후 역행 감소'), (ck['tp'], '익절 위치(수익 반납) 조정'),
                                    (ck['sl'], '손절 거리 최적화')) if not b]
            ai = ' 및 '.join(parts) if parts else '현재 조건 유지, 표본 확대'
        else:
            L.append('[3대 핵심 개선 체크리스트] ' + Y + '①진입 보류 ②익절 보류 ③손절 보류' + X)
            ai = '청산 30건까지 데이터 축적 (조건 변경 보류)'
        L.append('[AI 자체 분석 및 개선 방향] ' + ai)
        day_n = sum(1 for t in S.entries if kst_date(t) == today)
        bk = ' '.join('%s%d' % (k, v) for k, v in sorted(S.blk.items(), key=lambda x: -x[1])[:4])
        L.append('오늘 진입 %d/%d · %s · 보류 %s' % (day_n, PER_DAY, next_entry_txt(now), bk or '0'))
        L.append(SEP)
        if hp:
            rois = [p['gross'] - COST_ROI - p['fund'] for p in hp]
            up = sum(1 for r in rois if r > 0) / len(rois) * 100
            L.append('[보유 %d건] 평균 %s 수익중 %.0f%% 최저 %s (확정전)' % (
                len(hp), c_roi(sum(rois) / len(rois)), up, c_roi(min(p['mae'] for p in hp))))
            for p in sorted(hp, key=lambda x: -x['gross'])[:nh]:
                r = p['gross'] - COST_ROI - p['fund']
                q = next((x for x in rp if x['sym'] == p['sym']), None)
                L.append(' %s %s %s %s %.6g/%.6g %d분%s' % (
                    p['tag'], pad(p['sym'], 13), (G + '▲' + X) if p['side'] == 'LONG' else (R + '▼' + X),
                    pad(c_roi(r), 8), p['entry'], p['cur'], (now - p['t']) / 60,
                    (' 리%+.0f' % (q['gross'] - COST_ROI)) if q else ''))
            if len(hp) > nh:
                L.append(GR + ' 외 %d건 숨김' % (len(hp) - nh) + X)
        else:
            L.append('[보유 0건]')
        if s_t:
            L.append('[청산 오늘 %d건] EV %s RR %s 승률 %s %s' % (
                s_t['n'], c_roi(s_t['ev']), c_rr(s_t['rr']), c_win(s_t['win']), judge(s_t)))
            for t in sorted(fw_t, key=lambda x: -x['exit_t'])[:nc]:
                vc = G if t['verdict'] == '계획대로' else (Y if t['verdict'] == '수익반납' else R)
                L.append(' %s %s %s %s~%s %s %s' % (
                    t['tag'], pad(t['sym'], 13), pad(c_roi(t['net']), 8), hm(t['entry_t']), hm(t['exit_t']),
                    t['reason'], vc + t['verdict'] + X))
            if len(fw_t) > nc:
                L.append(Y + ' 외 %d건 숨김' % (len(fw_t) - nc) + X)
        else:
            L.append('[청산 오늘 0건]')
        L.append(SEP)
        L.append('[성적] ' + pad('구분', 6) + '   건  EV%      RR    승률    판정')
        L.append(row_stat('오늘', s_t))
        L.append(row_stat('1주', s_w))
        L.append(row_stat('전체', s_all))
        for side in ('LONG', 'SHORT'):
            if side in DIRS:
                L.append(row_stat(side, stats([t for t in fw if t['side'] == side])))
            else:
                L.append(pad(' ' + side, 12) + '   ' + GR + 'N/A (이 봇은 %s 전용)' % '/'.join(DIRS) + X)
        L.append(row_stat('정방향', s_all))
        L.append(row_stat('리버스', stats(rv)))
        if btcrow:
            parts = []
            for rel in ('순방향', '역방향', '횡보'):
                rs = stats([t for t in fw if t['btc_rel'] == rel])
                parts.append('%s %s' % (rel, ('%d건 EV ' % rs['n'] + c_ev(rs['ev'])) if rs else 'N/A'))
            L.append('[BTC 연동] ' + ' | '.join(parts))
        L.append(SEP)
        dates = sorted({t['date'] for t in fw}, reverse=True)
        if days:
            L.append('[날짜별 %d일] 날짜   건  EV%%     RR    승률   | 리버스EV' % days)
            for d in dates[:days]:
                sd = stats([t for t in fw if t['date'] == d])
                sr = stats([t for t in rv if t['date'] == d])
                L.append(' %s %4d  %s %s %s | %s' % (d[5:], sd['n'], pad(c_ev(sd['ev']), 7),
                                                    pad(c_rr(sd['rr']), 5), pad(c_win(sd['win']), 7),
                                                    c_ev(sr['ev']) if sr else 'N/A'))
            if not dates:
                L.append(GR + ' 기록 없음' + X)
        else:
            plus = sum(1 for d in dates[:7] if stats([t for t in fw if t['date'] == d])['ev'] > 0)
            L.append('[날짜별] EV플러스 %d/%d일' % (plus, len(dates[:7])))
        if ns:
            good, bad = self_lines(fw, rv)
            L.append('[셀프분석]')
            L.append(' 잘된 점: ' + G + (' · '.join(good[:3]) or '아직 없음') + X)
            if ns >= 2:
                L.append(' 잘못된 점: ' + R + (' · '.join(bad[:4]) or '아직 없음') + X)
        L.append(SEP)
        api_txt = (R + '제한' + X) if now < S.ban_until else (G + '정상' + X)
        L.append('%s · 가중치 %d/2400 · 오류 %d · 조회 %s' % (now_kst().strftime('%m-%d %H:%M:%S'), S.used_w, S.err, api_txt))
        if S.daily_msg:
            L.append(S.daily_msg)
        L.append('기록 → ' + os.path.basename(CSV_DIR) + '\\')
        L.append('[Q 종료 (+Enter)] 가상봇 · 주문 없음 · 입력: ' + S.inbuf)
        L.append(C + FILE + X + ' [' + SLOT_KOR + ']')
        if len(L) <= height - 1:
            break
    if len(L) > height - 1:
        cut = len(L) - (height - 2)
        L = L[:-(cut + 2)] + [GR + '… %d줄 숨김' % cut + X] + L[-2:]
    return [clip(x, width) for x in L]


def screen_loop():
    if WIN:
        os.system('')
    sys.stdout.write('\033[2J')
    while S.run:
        try:
            ts = os.get_terminal_size()
            h, cw = ts.lines, ts.columns - 1
        except Exception:
            h, cw = 60, 99
        try:
            lines = render(h, cw)
            sys.stdout.write('\033[H' + '\n'.join(l + '\033[K' for l in lines) + '\033[J')
            sys.stdout.flush()
        except Exception as e:
            sys.stdout.write('\033[H화면 오류: %s\033[K\n' % e)
            log_error('render')
        time.sleep(1)


def key_loop():
    if WIN:
        import msvcrt
        while S.run:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ('\r', '\n'):
                    if S.inbuf.strip().lower() == 'q':
                        S.run = False
                    S.inbuf = ''
                elif ch == '\b':
                    S.inbuf = S.inbuf[:-1]
                else:
                    S.inbuf += ch
            time.sleep(0.05)
    else:
        while S.run:
            try:
                if input().strip().lower() == 'q':
                    S.run = False
            except EOFError:
                return


def data_loop():
    while S.run and not load_symbols():
        for _ in range(30):                       # 연결 실패 중에도 정지 표시·실행 표시(lock) 유지
            if os.path.exists(STOP_FILE):
                S.run = False
                return
            try:
                with open(LOCK_FILE, 'w') as f:
                    f.write(str(time.time()))
            except Exception:
                pass
            time.sleep(1)
    t_mark = t_tick = t_btc = 0
    while S.run:
        now = time.time()
        if os.path.exists(STOP_FILE):
            S.run = False
            break
        try:
            if now - t_mark >= MARK_SEC:
                t_mark = now
                if upd_marks():
                    update_positions()
            if now - t_tick >= TICKER_SEC:
                t_tick = now
                upd_ticker()
            if now - t_btc >= BTC_SEC:
                t_btc = now
                upd_btc()
            if now - S.last_scan >= SCAN_SEC and S.tick and S.marks and S.btc['t']:
                scan()
            if now - S.last_daily >= DAILY_SEC:
                write_daily()
        except Exception as e:
            S.err += 1
            S.last_err = str(e)[:40]
            log_error('data_loop')
        try:
            with open(LOCK_FILE, 'w') as f:
                f.write(str(now))
        except Exception:
            pass
        time.sleep(1)


def apply_params():
    """최적화기 결과(합격·EV후보)만 적용. 불합격이면 기본값 유지."""
    global COND_LINES, COND_SHORT, DIRS, PARAM_STATUS
    if not os.path.exists(PARAMS_JSON):
        return
    try:
        with open(PARAMS_JSON, encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        PARAM_STATUS = '기본값(설정파일 읽기 실패)'
        return
    st = d.get('status', '')
    if st not in ('합격', 'EV후보', '챔피언', '도전자'):
        PARAM_STATUS = '기본값 (최적화 결과 %s → 적용 안 함)' % (st or '없음')
        return
    for k, v in d.get('params', {}).items():
        if k in PARAM_KEYS:
            globals()[k] = tuple(v) if isinstance(v, list) else v
    if 'SIDE' in d.get('params', {}):
        DIRS = (globals()['SIDE'],)
    COND_LINES, COND_SHORT = build_cond()
    PARAM_STATUS = '최적화값 적용 (%s, %s)' % (st, d.get('made', ''))


def main():
    os.chdir(BASE_DIR)
    apply_params()
    os.makedirs(CSV_DIR, exist_ok=True)
    if '--backtest' in sys.argv:
        run_backtest()
        return
    if os.path.exists(LOCK_FILE):
        try:
            if time.time() - float(open(LOCK_FILE).read() or 0) < 30:
                print('이미 실행 중입니다 (%s). 종료합니다.' % LOCK_FILE)
                return
        except Exception:
            pass
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    load_trades()
    load_state()
    S.start = time.time()
    for fn in (data_loop, key_loop, screen_loop):
        threading.Thread(target=fn, daemon=True).start()
    try:
        while S.run:
            time.sleep(0.5)
    except KeyboardInterrupt:
        S.run = False
    save_state()
    write_trades()
    write_daily()
    try:
        os.remove(LOCK_FILE)
    except Exception:
        pass
    print('\n' + FILE + ' 종료 · 저장 완료 → ' + CSV_DIR)


if __name__ == '__main__':
    if sys.version_info < (3, 7):
        print('파이썬 3.7 이상이 필요합니다. 지금 버전: %s' % sys.version.split()[0])
        sys.exit(1)
    try:
        main()
    except Exception:
        log_error('main')
        import traceback
        traceback.print_exc()
        print('\n오류가 났습니다. 기록: ' + ERR_LOG)
