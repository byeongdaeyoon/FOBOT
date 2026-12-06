@echo off
if "%~1"=="__run" goto main
cmd /k call "%~f0" __run
exit /b
:main
title UprichShadowV2
set "STEM=1206_Virtual_UprichShadowV2_SL20_BETrail_RevShadow_10x_Core3_LowAPI_DailyCSV"
set "DIR=%~dp0uprich_shadow_v2"
set "LOG=%~dp0START_log.txt"
> "%LOG%" echo START %date% %time%
>>"%LOG%" echo [1/5] folder %~dp0
echo [1/5] Folder: %~dp0
echo %~dp0 | find /i "\Temp\" >nul && echo [ERROR] Running inside ZIP/Temp. Extract the ZIP first. && >>"%LOG%" echo ERROR temp && exit /b 1
echo [2/5] Finding Python...
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY python3 --version >nul 2>nul && set "PY=python3"
>>"%LOG%" echo [2/5] python=%PY%
if not defined PY echo [ERROR] Python not found. Install from python.org and check "Add python.exe to PATH". && >>"%LOG%" echo ERROR no python && exit /b 1
%PY% --version
%PY% --version >>"%LOG%" 2>&1
echo [3/5] Bot folder: %DIR%
if not exist "%DIR%" mkdir "%DIR%"
if exist "%DIR%\%STEM%.lock" echo stop> "%DIR%\%STEM%.STOP"
if exist "%DIR%\%STEM%.lock" echo Old bot running? STOP sent, waiting 15 sec... && timeout /t 15 /nobreak >nul
if exist "%DIR%\%STEM%.STOP" del "%DIR%\%STEM%.STOP"
>>"%LOG%" echo [3/5] dir ok
echo [4/5] Writing bot .py ...
%PY% -c "import sys;d=open(sys.argv[1],encoding='utf-8').read();m='\n#__PYCODE__\n';i=d.index(m);open(sys.argv[2],'w',encoding='utf-8').write(d[i+len(m):])" "%~f0" "%DIR%\%STEM%.py" 2>>"%LOG%"
if not exist "%DIR%\%STEM%.py" echo [ERROR] Could not write bot file. && >>"%LOG%" echo ERROR write py && exit /b 1
>>"%LOG%" echo [4/5] py written
echo [5/5] Starting bot...
>>"%LOG%" echo [5/5] bot start
cd /d "%DIR%"
%PY% "%STEM%.py" --run 2>>"%LOG%"
>>"%LOG%" echo bot ended code=%errorlevel%
echo.
echo Bot ended. See START_log.txt
exit /b 0
#__PYCODE__
# -*- coding: utf-8 -*-
# 1206 가상 업리치 그림자봇 v2 (1205 UprichShadow 대체판)
# 바뀐 점: 손절 -60 → -20, +15 본전보호, +25 뒤 -12 트레일, 구조손절, 90분 시간정리,
#          진입 확인 강화(음봉+전저 이탈+거래량 감소, 1H +30% 수직펌프 제외),
#          같은 날 2패 종목 금지, 롱(T1) 제거, 리버스 그림자(같은 신호 반대 방향) 비교, API 절약.
# 실거래 주문 없음. 바이낸스 공개 시세만 읽습니다.
import os, sys, json, time, csv, threading, unicodedata
import urllib.request, urllib.parse, urllib.error
from datetime import datetime, timedelta, timezone

FILE = os.path.basename(__file__)
STEM = os.path.splitext(FILE)[0]
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CSV_DIR = os.path.join(BASE_DIR, 'csv_shadow')
TAG = '1206_UprichShadowV2'
TRADES_CSV = os.path.join(CSV_DIR, TAG + '_trades.csv')
DAILY_CSV = os.path.join(CSV_DIR, TAG + '_DailyPerf.csv')
STATE_JSON = os.path.join(CSV_DIR, TAG + '_state.json')
STOP_FILE = os.path.join(BASE_DIR, STEM + '.STOP')
LOCK_FILE = os.path.join(BASE_DIR, STEM + '.lock')
KST = timezone(timedelta(hours=9))
WIN = os.name == 'nt'
API = 'https://fapi.binance.com'

# ───────── 설정 (변경 전 1205 값은 주석) ─────────
LEV = 10
MARGIN = 10.0                 # 거래당 가상 증거금 USDT
FEE = 0.04                    # 편도 수수료 % (가격 기준)
SLIP = 0.05                   # 편도 슬리피지 % (가격 기준)
COST_ROI = (FEE + SLIP) * 2 * LEV   # 왕복 비용 1.8 (ROI%)

# 진입 (T3 스캐너, 숏)
CHG24_MIN = 8.0               # 24H +8%↑ (1205 같음)
QVOL_MIN = 20e6               # 24H 거래대금 2천만 USDT↑ (신규: 잡코인 제외)
VOL_MULT = 2.0                # 5분 클라이맥스 거래량 2배↑ (1205 같음)
RSI15_MIN = 60                # 15M RSI 60↑ (1205 같음)
PUMP1H_MAX = 30.0             # 최근 1시간 +30%↑ 수직펌프 제외 (신규)
TOPN = 8                      # 스캔당 캔들 조회 후보 수 (API 절약)
PER_HOUR = 2                  # 시간당 2건 (1205 같음)
PER_DAY = 30                  # 하루 30건 (1205 같음)
MAX_HOLD = 3                  # 동시 보유 3 (신규)
LOSS_BAN_MIN = 60             # 손실 종목 60분 금지 (1205 같음)
DAY_LOSS_BAN = 2              # 같은 날 2패 종목 당일 금지 (신규: CKB·BLESS·ACT 반복손실)
RELAX_AFTER_MIN = 180         # 3시간 무진입 → 완화모드
RELAX_CHG = 6.0
RELAX_VOL = 1.6
BTC_BLOCK_1H = 1.0            # BTC 1H +1%↑ 이고 RSI 70↑ 이면 숏 차단 (강한 펌프만)
BTC_BLOCK_RSI = 70

# 청산 (ROI%, 증거금 기준, 비용 빼기 전)
SL = -20.0                    # 1205: -60
BE_TRIG = 15.0                # 신규: +15 도달 시 본전보호
BE_LOCK = 3.0                 # 본전보호 청산선 (+3 → 비용 뺀 순 +1.2)
TRAIL_TRIG = 25.0             # 1205: +30 도달 후
TRAIL_GAP = 12.0              # 1205: -15 트레일
TP = 60.0                     # 신규: 고정 익절
TIME_MIN = 90                 # 신규: 90분 지나도 +5 미만이면 정리
TIME_ROI = 5.0
STRUCT_BUF = 0.5              # 클라이맥스 고가 +0.5% 넘으면 구조손절
LIQ = -95.0                   # 강제청산 가드 (1205 같음)

# 조회 주기 (초) — API 가중치 절약
MARK_SEC = 10                 # premiumIndex 전체 1회 (가중치 10)
TICKER_SEC = 60               # 24hr 전체 1회 (가중치 40)
SCAN_SEC = 60                 # 후보 5분봉 최대 8회 (가중치 각 1)
BTC_SEC = 300
DAILY_SEC = 600
WEIGHT_SOFT = 900             # 1분 가중치 900↑ 이면 스캔 쉼 (한도 2400)

# ───────── 색·글자폭 ─────────
G, R, Y, W, C, GR, X = ('\033[92m', '\033[91m', '\033[93m', '\033[97m',
                         '\033[96m', '\033[90m', '\033[0m')


def dw(s):
    n = 0
    skip = False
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


def f2(v, sign=True):
    if v is None:
        return 'N/A'
    return ('%+.2f' if sign else '%.2f') % v


def c_ev(v):
    if v is None:
        return GR + 'N/A' + X
    return (G if v > 0 else R if v < 0 else W) + '%+.2f' % v + X


def c_rr(v):
    if v is None:
        return GR + 'N/A' + X
    return (G if v >= 1.5 else R) + '%.2f' % v + X


def c_win(v):
    if v is None:
        return GR + 'N/A' + X
    return (G if v >= 50 else R) + '%.2f%%' % v + X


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
S.btc = {'chg1h': 0.0, 'rsi': 50.0, 't': 0}
S.pos = {}            # key 'mode|sym' -> dict
S.trades = []
S.bans = {}           # sym -> until ts
S.day_loss = {}       # 'date|sym' -> count
S.entries = []        # 정방향 진입 시각 목록
S.last_entry = time.time()
S.back60 = []         # 손절 후 60분 회복 감시
S.blk = {}            # 보류 사유 카운트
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


# ───────── API ─────────
def api(path, params=None):
    if time.time() < S.ban_until:
        return None
    url = API + path + ('?' + urllib.parse.urlencode(params) if params else '')
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=10) as r:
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
        return
    t = {}
    for x in d:
        try:
            t[x['symbol']] = (float(x['priceChangePercent']), float(x['quoteVolume']))
        except Exception:
            pass
    with S.lock:
        S.tick = t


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


def klines(sym, iv, lim):
    d = api('/fapi/v1/klines', {'symbol': sym, 'interval': iv, 'limit': lim})
    if not d:
        return None
    now_ms = time.time() * 1000
    out = []
    for k in d:
        if int(k[6]) > now_ms:      # 아직 안 닫힌 봉 제외
            continue
        out.append((float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])))
    return out


def upd_btc():
    k = klines('BTCUSDT', '1h', 40)
    if not k or len(k) < 20:
        return
    c = [x[3] for x in k]
    with S.lock:
        S.btc = {'chg1h': (c[-1] / k[-1][0] - 1) * 100, 'rsi': rsi(c) or 50, 't': time.time()}


def btc_state():
    b = S.btc['chg1h']
    return '상승' if b >= 0.2 else '하락' if b <= -0.2 else '횡보'


def btc_rel_short():
    s = btc_state()
    return '역방향' if s == '상승' else '순방향' if s == '하락' else '횡보'


# ───────── 신호 ─────────
def detect(k, vmult):
    """5분봉: 클라이맥스 거래량 양봉 → 다음봉 거래량 감소 + 음봉 + 전저 이탈."""
    if not k or len(k) < 30:
        return None
    L = k[-1]
    P = k[-2]
    n = len(k)
    ci = None
    for i in range(n - 2, n - 7, -1):         # 확인봉 직전 5개 안에서 클라이맥스
        o, h, l, c, v = k[i]
        base = [x[4] for x in k[max(0, i - 20):i]]
        if len(base) < 10:
            continue
        av = sum(base) / len(base)
        if c > o and (c / o - 1) * 100 >= 1.0 and av > 0 and v >= av * vmult:
            ci = i
            ratio = v / av
            break
    if ci is None:
        return None
    clim = k[ci]
    if not (L[3] < L[0]):                       # 확인봉 음봉
        return None
    if not (L[3] < P[3]):                       # 전봉 종가 아래 마감
        return None
    if P is not clim and not (L[3] < P[2]):     # 클라이맥스 다음 봉이면 그 저가 이탈 (진입 직후 역행 줄이기)
        return None
    if not (L[4] < clim[4]):                    # 거래량 감소
        return None
    pump1h = (L[3] / k[-13][0] - 1) * 100
    if pump1h >= PUMP1H_MAX:
        return 'PUMP'
    chigh = max(x[1] for x in k[ci:])
    rng = L[1] - L[2]
    wick = (L[1] - max(L[0], L[3])) / rng * 100 if rng > 0 else 0
    return {'ratio': ratio, 'chigh': chigh, 'pump1h': pump1h, 'close': L[3],
            'score': ratio + wick / 50, 'wick': wick}


def can_enter_sym(sym, now):
    if S.bans.get(sym, 0) > now:
        return '금지60분'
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
        blk('동시3'); return
    if hour_n >= PER_HOUR:
        blk('시간당'); return
    if day_n >= PER_DAY:
        blk('하루30'); return
    if S.used_w >= WEIGHT_SOFT:
        blk('API'); return
    if S.btc['chg1h'] >= BTC_BLOCK_1H and S.btc['rsi'] >= BTC_BLOCK_RSI:
        blk('BTC'); return
    relaxed = now - S.last_entry >= RELAX_AFTER_MIN * 60
    cmin = RELAX_CHG if relaxed else CHG24_MIN
    vm = RELAX_VOL if relaxed else VOL_MULT
    with S.lock:
        cands = []
        for s, (chg, qv) in S.tick.items():
            if s in S.syms and s != 'BTCUSDT' and chg >= cmin and qv >= QVOL_MIN:
                why = can_enter_sym(s, now)
                if why:
                    if why != '보유중':
                        blk('종목금지')
                    continue
                cands.append((chg, s))
    cands.sort(reverse=True)
    sigs = []
    for chg, s in cands[:TOPN]:
        sg = detect(klines(s, '5m', 40), vm)
        if sg == 'PUMP':
            blk('수직펌프'); continue
        if sg:
            sg['chg'] = chg
            sigs.append((sg['score'], s, sg))
    sigs.sort(key=lambda x: -x[0])
    for _, s, sg in sigs[:3]:
        k15 = klines(s, '15m', 40)
        r15 = rsi([x[3] for x in k15]) if k15 else None
        if r15 is None or r15 < RSI15_MIN:
            blk('RSI'); continue
        sg['rsi15'] = r15
        open_pos(s, sg, 'T3완화' if relaxed else 'T3')
        return


def open_pos(sym, sg, tag):
    now = time.time()
    with S.lock:
        m = S.marks.get(sym)
        if not m:
            return
        px = m[0]
        if px >= sg['chigh']:
            blk('고가위'); return
        why = '24H+%.0f%% 거래량%.1f배 음봉전저이탈 RSI%.0f' % (sg['chg'], sg['ratio'], sg['rsi15'])
        for mode, side in (('정', 'SHORT'), ('리', 'LONG')):
            S.pos[mode + '|' + sym] = {
                'mode': mode, 'side': side, 'sym': sym, 'tag': tag, 'entry': px, 'cur': px,
                't': now, 'gross': 0.0, 'mfe': 0.0, 'mae': 0.0, 'mae15': 0.0, 'fund': 0.0,
                'nf': m[2], 'chigh': sg['chigh'], 'why': why,
                'btc_rel': btc_rel_short() if side == 'SHORT' else
                {'역방향': '순방향', '순방향': '역방향'}.get(btc_rel_short(), '횡보'),
                'btc1h': S.btc['chg1h']}
        S.entries.append(now)
        S.last_entry = now
    save_state()


# ───────── 포지션 갱신·청산 ─────────
def update_positions():
    now = time.time()
    closed = False
    with S.lock:
        for key, p in list(S.pos.items()):
            m = S.marks.get(p['sym'])
            if not m:
                continue
            px, rate, nft = m
            e = p['entry']
            g = ((e - px) if p['side'] == 'SHORT' else (px - e)) / e * 100 * LEV
            p['cur'], p['gross'] = px, g
            p['mfe'] = max(p['mfe'], g)
            p['mae'] = min(p['mae'], g)
            age = (now - p['t']) / 60
            if age <= 15:
                p['mae15'] = min(p['mae15'], g)
            # 펀딩 정산 추정 (숏은 +펀딩비 받음)
            if p['nf'] and now * 1000 >= p['nf']:
                amt = p.get('rate', rate) * 100 * LEV
                p['fund'] += -amt if p['side'] == 'SHORT' else amt
                p['nf'] = nft if nft > now * 1000 else p['nf'] + 8 * 3600 * 1000
            p['rate'] = rate
            pay = (rate < 0) if p['side'] == 'SHORT' else (rate > 0)
            reason = None
            if g <= LIQ:
                reason = 'LIQ'
            elif g <= SL:
                reason = 'SL'
            elif p['side'] == 'SHORT' and px >= p['chigh'] * (1 + STRUCT_BUF / 100):
                reason = '구조손절'
            elif g >= TP:
                reason = 'TP'
            elif p['mfe'] >= TRAIL_TRIG and g <= p['mfe'] - TRAIL_GAP:
                reason = 'TRAIL'
            elif p['mfe'] >= BE_TRIG and g <= BE_LOCK:
                reason = '본전보호'
            elif age >= TIME_MIN and g < TIME_ROI:
                reason = '시간정리'
            elif pay and g < 0 and p['nf'] and 0 < p['nf'] - now * 1000 < 300000:
                reason = '펀딩전정리'
            if reason:
                close_pos(key, p, reason, now)
                closed = True
        # 손절 뒤 60분 진입가 회복 감시
        for b in list(S.back60):
            m = S.marks.get(b['sym'])
            t = next((x for x in S.trades if x['no'] == b['no']), None)
            if not t:
                S.back60.remove(b); continue
            if m and ((b['side'] == 'SHORT' and m[0] <= b['entry']) or
                      (b['side'] == 'LONG' and m[0] >= b['entry'])):
                t['back60'] = 1
                S.back60.remove(b); closed = True
            elif now >= b['until']:
                t['back60'] = 0
                S.back60.remove(b); closed = True
    if closed:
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


def close_pos(key, p, reason, now):
    net = p['gross'] - COST_ROI - p['fund']
    S.no += 1
    t = {'no': S.no, 'mode': p['mode'], 'tag': p['tag'], 'sym': p['sym'], 'side': p['side'],
         'entry_t': p['t'], 'exit_t': now, 'entry': p['entry'], 'exit': p['cur'],
         'hold_min': (now - p['t']) / 60, 'gross': p['gross'], 'fund': p['fund'], 'net': net,
         'mfe': p['mfe'], 'mae': p['mae'], 'mae15': p['mae15'], 'reason': reason,
         'verdict': verdict_trade(net, p['mfe'], p['mae15'], reason),
         'btc_rel': p['btc_rel'], 'btc1h': p['btc1h'], 'why': p['why'], 'back60': '',
         'date': kst_date(now)}
    S.trades.append(t)
    del S.pos[key]
    if p['mode'] == '정' and net <= 0:
        S.bans[p['sym']] = now + LOSS_BAN_MIN * 60
        dk = kst_date(now) + '|' + p['sym']
        S.day_loss[dk] = S.day_loss.get(dk, 0) + 1
    if reason in ('SL', '구조손절', 'LIQ'):
        S.back60.append({'no': t['no'], 'sym': p['sym'], 'side': p['side'],
                         'entry': p['entry'], 'until': now + 3600})


# ───────── 저장 ─────────
TCOLS = ['no', 'date', 'mode', 'tag', 'sym', 'side', 'entry_time', 'exit_time', 'entry', 'exit',
         'hold_min', 'gross_roi', 'fund_roi', 'net_roi', 'net_price_pct', 'pnl_usdt', 'mfe', 'mae',
         'mae15', 'back60', 'reason', 'verdict', 'btc_rel', 'btc1h', 'why_in', 'breakeven_win']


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


def write_trades():
    with S.lock:
        tr = list(S.trades)
    rows = []
    for t in tr:
        rows.append([t['no'], t['date'], t['mode'], t['tag'], t['sym'], t['side'],
                     fmt_t(t['entry_t']), fmt_t(t['exit_t']), '%.8g' % t['entry'], '%.8g' % t['exit'],
                     '%.1f' % t['hold_min'], '%.2f' % t['gross'], '%.2f' % t['fund'], '%.2f' % t['net'],
                     '%.2f' % (t['net'] / LEV), '%.4f' % (t['net'] / 100 * MARGIN), '%.2f' % t['mfe'],
                     '%.2f' % t['mae'], '%.2f' % t['mae15'], t['back60'], t['reason'], t['verdict'],
                     t['btc_rel'], '%.2f' % t['btc1h'], t['why'], ''])
    try:
        write_atomic(TRADES_CSV, rows, TCOLS)
    except Exception as e:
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
             'last_entry': S.last_entry, 'back60': S.back60, 'blk': S.blk}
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
        S.last_entry = d.get('last_entry', time.time())
        S.back60 = d.get('back60', [])
    except Exception:
        pass


# ───────── 통계 ─────────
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
            'min': min(t['mae'] for t in ts), 'pnl': sum(nets) / 100 * MARGIN}


def judge(s):
    if not s:
        return GR + 'N/A' + X
    if s['n'] < 30:
        return Y + '보류' + X
    ok = s['ev'] > 0 and (s['rr'] or 0) >= 1.5 and s['win'] >= 50
    if ok and s['ev'] >= 1 and (s['rr'] or 0) >= 2 and (s['pf'] or 0) >= 1.5:
        return G + '우수' + X
    return (G + '합격' + X) if ok else (R + '불합격' + X)


def checklist(fw):
    """정방향 청산만. 30건 미만은 보류."""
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
            'sl': (s['rr'] or 0) >= 1 and back < 40, 'adv': adv, 'keep': keep, 'gave': gave, 'back': back}


def week_ago():
    return time.time() - 7 * 86400


# ───────── 날짜별 CSV ─────────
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
                rows.append([d, g, item, 0] + ['N/A'] * 7 + ['N/A'])
                continue
            v = judge(s)
            for code in (G, R, Y, W, GR, X):
                v = v.replace(code, '')
            rows.append([d, g, item, s['n'], f2(s['ev']), f2(s['ev'] / LEV),
                         f2(s['rr'], False), '%.2f' % s['win'], f2(s['pf'], False),
                         '%.4f' % s['pnl'], '%.2f' % s['min'], v])
    try:
        write_atomic(DAILY_CSV, rows, ['날짜', '구분', '항목', '청산건수', 'EV%(증거금)', 'EV%(가격)',
                                       'RR', '승률%', 'PF', '실현순손익USDT', '최저ROI%', '판정'])
        S.last_daily = time.time()
        S.daily_msg = ''
    except Exception:
        S.last_daily = time.time() - DAILY_SEC + 60
        S.daily_msg = Y + '날짜별CSV 저장 실패(엑셀 열림?) 1분 뒤 재시도' + X


# ───────── 화면 ─────────
LV = [  # (날짜일수, 보유, 청산, 셀프줄, 조건 전체, BTC줄)
    (7, 4, 3, 2, True, True), (7, 4, 3, 1, True, True), (7, 4, 3, 1, False, True),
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
            good.append('TP·트레일 %d건 평균 %+.2f%%' % (len(tp), sum(t['net'] for t in tp) / len(tp)))
        sl = [t for t in fw if t['net'] <= 0]
        if sl:
            avg_l = sum(t['net'] for t in sl) / len(sl)
            (good if avg_l > -25 else bad).append('평균손실 %+.2f%%' % avg_l)
        for rel in ('순방향', '역방향'):
            rs = stats([t for t in fw if t['btc_rel'] == rel])
            if rs and rs['n'] >= 5:
                (good if rs['ev'] > 0 else bad).append('BTC %s EV %+.2f(%d건)' % (rel, rs['ev'], rs['n']))
        loss = [t for t in fw if t['net'] <= 0]
        if loss:
            adv = sum(1 for t in loss if t['verdict'] == '진입직후역행') / len(loss) * 100
            if adv >= 25:
                bad.append('진입직후역행 %.0f%%' % adv)
        cnt = {}
        for t in fw:
            if t['net'] <= 0:
                cnt[t['sym']] = cnt.get(t['sym'], 0) + 1
        rep = [k.replace('USDT', '') + str(v) for k, v in sorted(cnt.items(), key=lambda x: -x[1]) if v >= 2]
        if rep:
            bad.append('반복손실 ' + ','.join(rep[:3]))
        if s['rr']:
            bad_be = 100 / (1 + s['rr'])
            (good if s['win'] >= bad_be else bad).append('본전승률 %.0f%% vs 실제 %.0f%%' % (bad_be, s['win']))
    r = stats(rv)
    if s and r and r['n'] >= 5:
        (bad if r['ev'] > s['ev'] else good).append('리버스 EV %+.2f vs 정 %+.2f' % (r['ev'], s['ev']))
    return good, bad


def next_entry_txt(now):
    hour = sorted(t for t in S.entries if now - t < 3600)
    if len(hour) >= PER_HOUR:
        sec = int(hour[0] + 3600 - now)
        return '다음 진입 %02d:%02d' % (sec // 60, sec % 60)
    sec = max(0, int(S.last_scan + SCAN_SEC - now))
    return '다음 스캔 %d초' % sec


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


def render(height, width=100):
    now = time.time()
    with S.lock:
        tr = list(S.trades)
        pos = list(S.pos.values())
    today = kst_date(now)
    fw = [t for t in tr if t['mode'] == '정']
    rv = [t for t in tr if t['mode'] == '리']
    fw_t = [t for t in fw if t['date'] == today]
    fw_w = [t for t in fw if t['exit_t'] >= week_ago()]
    s_all, s_w, s_t = stats(fw), stats(fw_w), stats(fw_t)
    hp = [p for p in pos if p['mode'] == '정']
    rp = [p for p in pos if p['mode'] == '리']
    for lvi, (days, nh, nc, ns, full, btcrow) in enumerate(LV):
        L = []
        L.append(C + FILE + X + (Y + ' 약식' + X if lvi else ''))
        el = int(now - S.start)
        L.append('시작 %s · 현재 %s · 경과 %d시간 %d분' % (
            datetime.fromtimestamp(S.start, KST).strftime('%m-%d %H:%M'),
            now_kst().strftime('%m-%d %H:%M:%S'), el // 3600, el % 3600 // 60))
        bs = btc_state()
        blocked = S.btc['chg1h'] >= BTC_BLOCK_1H and S.btc['rsi'] >= BTC_BLOCK_RSI
        L.append('BTC %s 1H %+.2f%% RSI %.0f → 숏 %s · %s' % (
            (G if bs == '상승' else R if bs == '하락' else W) + bs + X, S.btc['chg1h'], S.btc['rsi'],
            btc_rel_short(), (R + '숏차단' + X) if blocked else (G + '허용' + X)))
        if now < S.ban_until:
            L.append(R + '■ API %d 제한! %d초 뒤 재개 (호출 중지)' % (S.ban_code, S.ban_until - now) + X)
        if full:
            L.append('[진입] T3 숏: 24H+%.0f%%↑ 5분 클라이맥스(거래량%.0f배)' % (CHG24_MIN, VOL_MULT))
            L.append('  →거래량감소+음봉+전저이탈 · 15M RSI%d↑ · 1H+%.0f%%↑제외' % (RSI15_MIN, PUMP1H_MAX))
            L.append('  시간당%d·하루%d·동시%d · 손실60분/당일2패 금지 · 3h무진입 완화' % (PER_HOUR, PER_DAY, MAX_HOLD))
            L.append('[청산] 손절%d · +%d본전(+%d) · +%d후 -%d트레일 · TP+%d' % (SL, BE_TRIG, BE_LOCK, TRAIL_TRIG, TRAIL_GAP, TP))
            L.append('  구조손절 · %d분 +%d미만 정리 · 강제청산%d · 비용%.1f' % (TIME_MIN, TIME_ROI, LIQ, COST_ROI))
        else:
            L.append('[진입] T3숏 24H+8%%·클라이맥스→음봉전저이탈 [청산] SL%d BE+%d TR+%d/-%d TP+%d' % (
                SL, BE_TRIG, TRAIL_TRIG, TRAIL_GAP, TP))
        L.append(SEP)
        # 3대 핵심
        hold = s_w and s_w['n'] < 30
        tag = (Y + ' 보류(%d건)' % s_w['n'] + X) if hold else ''
        if s_w:
            if hold:
                core = Y + '승률 %.2f%%  RR %s  EV %+.2f%%' % (s_w['win'], f2(s_w['rr'], False), s_w['ev']) + X
            else:
                core = '승률 %s  RR %s  EV %s' % (c_win(s_w['win']), c_rr(s_w['rr']), c_roi(s_w['ev']))
        else:
            core = GR + '승률 N/A  RR N/A  EV N/A' + X
        L.append('[3대 핵심 성과지표] 정방향 1주' + tag + ' ' + core)
        ck = checklist(fw_w)
        if ck:
            def ok(b):
                return (G + '적정' + X) if b else (R + '부적정' + X)
            L.append('[3대 핵심 개선 체크리스트] ①진입 %s ②익절 %s ③손절 %s' % (ok(ck['entry']), ok(ck['tp']), ok(ck['sl'])))
            parts = []
            if not ck['entry']:
                parts.append('진입 직후 역행 감소')
            if not ck['tp']:
                parts.append('익절 위치(수익 반납) 조정')
            if not ck['sl']:
                parts.append('손절 거리 최적화')
            ai = ' 및 '.join(parts) if parts else '현재 조건 유지, 표본 확대'
        else:
            L.append('[3대 핵심 개선 체크리스트] ' + Y + '①진입 보류 ②익절 보류 ③손절 보류' + X)
            ai = '청산 30건까지 데이터 축적 (조건 변경 보류)'
        L.append('[AI 자체 분석 및 개선 방향] ' + ai)
        day_n = sum(1 for t in S.entries if kst_date(t) == today)
        bk = ' '.join('%s%d' % (k, v) for k, v in sorted(S.blk.items(), key=lambda x: -x[1])[:4])
        L.append('오늘 진입 %d/%d · %s · 보류 %s' % (day_n, PER_DAY, next_entry_txt(now), bk or '0'))
        L.append(SEP)
        # 보유
        if hp:
            rois = [p['gross'] - COST_ROI - p['fund'] for p in hp]
            up = sum(1 for r in rois if r > 0) / len(rois) * 100
            L.append('[보유 %d건] 평균 %s 수익중 %.0f%% 최저 %s (확정전)' % (
                len(hp), c_roi(sum(rois) / len(rois)), up, c_roi(min(p['mae'] for p in hp))))
            for p in sorted(hp, key=lambda x: -x['gross'])[:nh]:
                r = p['gross'] - COST_ROI - p['fund']
                rr = next((q for q in rp if q['sym'] == p['sym']), None)
                L.append(' %s %s %s %s %.6g/%.6g %d분%s' % (
                    p['tag'], pad(p['sym'], 13), (R + '▼' + X), pad(c_roi(r), 8), p['entry'], p['cur'],
                    (now - p['t']) / 60, (' 리%+.0f' % (rr['gross'] - COST_ROI)) if rr else ''))
            if len(hp) > nh:
                L.append(GR + ' 외 %d건 숨김' % (len(hp) - nh) + X)
        else:
            L.append('[보유 0건]')
        # 청산 오늘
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
        # 성적
        L.append('[성적] ' + pad('구분', 6) + '   건  EV%      RR    승률    판정')
        L.append(row_stat('오늘', s_t))
        L.append(row_stat('1주', s_w))
        L.append(row_stat('전체', s_all))
        for tg in ('T3', 'T3완화'):
            st = stats([t for t in fw if t['tag'] == tg])
            if st:
                L.append(row_stat(tg, st))
        L.append(pad(' LONG', 12) + '   ' + GR + 'N/A (정방향은 숏 전용)' + X)
        L.append(row_stat('SHORT', stats([t for t in fw if t['side'] == 'SHORT'])))
        L.append(row_stat('정방향', s_all))
        L.append(row_stat('리버스', stats(rv)))
        if btcrow:
            parts = []
            for rel in ('순방향', '역방향', '횡보'):
                rs = stats([t for t in fw if t['btc_rel'] == rel])
                parts.append('%s %s' % (rel, ('%d건 EV ' % rs['n'] + c_ev(rs['ev'])) if rs else 'N/A'))
            L.append('[BTC 연동] ' + ' | '.join(parts))
        L.append(SEP)
        # 날짜별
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
        # 셀프분석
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
        L.append('날짜별 → csv_shadow\\' + os.path.basename(DAILY_CSV))
        L.append('[Q 종료 (+Enter)] 가상봇 · 주문 없음 · 입력: ' + S.inbuf)
        L.append(C + FILE + X)
        if len(L) <= height - 1 or lvi == len(LV) - 1:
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
        time.sleep(30)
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
            if now - S.last_scan >= SCAN_SEC and S.tick and S.marks:
                scan()
            if now - S.last_daily >= DAILY_SEC:
                write_daily()
        except Exception as e:          # 한 번 오류로 데이터 스레드가 멈추지 않게
            S.err += 1
            S.last_err = str(e)[:40]
            log_error('data_loop')
        try:
            with open(LOCK_FILE, 'w') as f:
                f.write(str(now))
        except Exception:
            pass
        time.sleep(1)


ERR_LOG = os.path.join(CSV_DIR, TAG + '_error.log')


def log_error(where):
    import traceback
    try:
        os.makedirs(CSV_DIR, exist_ok=True)
        with open(ERR_LOG, 'a', encoding='utf-8') as f:
            f.write('[%s] %s\n%s\n' % (now_kst().strftime('%Y-%m-%d %H:%M:%S'), where, traceback.format_exc()))
    except Exception:
        pass


def main():
    os.chdir(BASE_DIR)                  # 어느 폴더에서 실행해도 이 파일 폴더 기준으로 저장
    if os.path.exists(LOCK_FILE):
        try:
            if time.time() - float(open(LOCK_FILE).read() or 0) < 30:
                print('이미 실행 중입니다 (%s). 종료합니다.' % LOCK_FILE)
                return
        except Exception:
            pass
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    os.makedirs(CSV_DIR, exist_ok=True)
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
