# -*- coding: utf-8 -*-
# 1209 1R 손익구조 가상매매봇 - 1시간봉 낮은고점/눌림(BTC 순방향) + ATR트레일, 손실1% 고정, 계단식 이익고정, 시간손절, 꼭지숏은 그림자기록
#
# 확인 실행 결과 (11-01~12-08, 144종목, 비용 반영, 전 구간 BTC 하락장)
#   15분봉 원안(꼭지+눌림, RR2, TP): 하루 40건, EV -0.17R  -> 폐기
#   1시간봉 눌림숏 트레일 BTC순방향: 하루 13.4건, EV +0.21R, RR 1.62, 승률 47%, PF 1.31, 앞 +0.16R / 뒤(잠금) +0.30R
#   꼭지숏(A): 앞 +0.43R -> 뒤 -0.07R (과적합) -> 진입 안 하고 그림자 기록만
#   주의: 상승장 데이터 없음 -> 롱 쪽은 미검증. 가상매매로 100건 이상 쌓은 뒤 판단
#
# 실행 방법
#   python 이파일.py --check    : 확인 실행(과거 1시간봉 백테스트, 주문 없음, API키 불필요) -> 하루 진입 수·EV(R)·RR·승률
#   python 이파일.py --run      : 가상매매(실시간, 주문 없음, API키 불필요)
#   python 이파일.py --replay   : 과거 데이터로 대시보드 화면만 그려 보기(화면 확인용)
#
# 설계 기준: 1209_손익구조_전략설계_정리.md
#   1R = 진입가~손절가 거리. 모든 결과를 R로 기록. 목표: 평균손실 -1R 이하, 평균이익 +2R 이상.
#   손절 = 틀렸다는 증거가 나오는 자리(꼬리 고점+0.3%, 눌림 고점+0.2ATR) / 손절 4% 초과 진입 금지
#   진입 전 RR 계산: 다음 지지(저항)까지 2R 미만이면 패스
#   익절 = 고정 TP(최대 3R) + 계단식 이익고정(+1.5R->+0.5R, +2.5R->+1.5R), 반쪽 익절 금지, +1R 전 본전이동 금지
#   시간손절 = 8봉(8시간) 안에 +0.5R 미도달이면 정리
#   금액 = 1회 손실 계좌 1% 고정(손절 넓으면 수량 자동 축소), 물타기·분할진입 금지
import os, sys, io, json, time, math, csv, zipfile, threading, datetime as dt, argparse, random
from collections import Counter, defaultdict

try:
    import numpy as np
    import pandas as pd
    import requests
except ImportError:
    print("필요 패키지 설치: pip install numpy pandas requests")
    sys.exit(1)

FILE = os.path.basename(__file__)
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # 윈도우 콘솔 한글·기호 깨짐 방지
except Exception:
    pass
BASE = os.path.dirname(os.path.abspath(__file__))
TAG = "1209_1R"
KST = dt.timezone(dt.timedelta(hours=9))
TF = "1h"                 # 1시간봉 (15분봉은 비용·노이즈로 EV 마이너스 확인)
BAR_MS = {"15m": 900_000, "1h": 3_600_000}[TF]

# ───────────────────── 설정 (매수·매도 조건) ─────────────────────
CFG = dict(
    # 금액·레버리지
    BALANCE=1000.0,        # 가상 자본 USDT
    RISK_PCT=1.0,          # 1회 손실 = 계좌 1%
    LEVERAGE=10,           # 화면 ROI(증거금) 기준 레버리지
    # 진입 필터 (1R 손익구조)
    MAX_RISK=4.0,          # 손절 거리 가격 4% 초과 진입 금지
    MIN_RISK=0.5,          # 손절 거리 0.5% 미만 = 수수료가 R의 1/3 이상 -> 패스
    MIN_RR=2.0,            # 다음 지지까지 기대 이익 2R 미만 패스
    RR_SETUPS="A",         # RR 필터 적용 진입방식 (B 눌림은 RR필터가 역효과: 확인실행 -0.17R vs 없음 +0.39R)
    BTC_ALIGN=True,        # BTC 순방향만 진입 (BTC 상승=롱만, 하락=숏만, 중립=양쪽) [확정 교훈]
    # 청산
    EXIT_A="TP",           # A 꼭지숏/바닥롱: 고정TP(최대 TP_MAX_R)+계단
    EXIT_B="TRAIL",        # B 낮은고점/눌림: TP 없이 계단+ATR 트레일 (큰 승 살리기)
    TP_MAX_R=3.0,          # 고정 TP 상한 3R (다음 지지가 더 가까우면 지지에서)
    STEP1=(1.5, 0.5),      # +1.5R 도달 -> 손절을 +0.5R로
    STEP2=(2.5, 1.5),      # +2.5R 도달 -> 손절을 +1.5R로
    TRAIL_START_R=2.0, TRAIL_ATR=1.5,
    TIME_BARS=8,           # 시간손절: 8봉(1H봉 8시간) 안에
    TIME_MIN_R=0.5,        #           +0.5R 미도달이면 정리
    # 비용 (가상)
    FEE=0.04, SLIP=0.05, FUND_8H=0.01,   # % (진입·청산 각각), 펀딩은 백테스트 추정
    # 포트폴리오 규칙 (1005 규칙 + 후보 규칙)
    MAX_OPEN=10,           # 동시 보유 상한
    SIDE_GAP_MIN=60,       # 측별(롱/숏) 진입 간격 60분 (1005 규칙)
    PER_SCAN_SIDE=1,       # 스캔당 측별 1건, 점수 최고 신호만
    SL_COOL_MIN=120,       # 손절 후 같은 종목 2시간 재진입 금지
    DAY_SL_BAN=2,          # 같은 날 SL 2회 종목 당일 금지
    ULTRA_VOL=20.0,        # 최근 4봉 중 한 봉 변동 20%↑ 종목 제외
    BTC_FILTER=True,       # BTC 상승+RSI60↑ 숏 차단 / 하락+RSI40↓ 롱 차단
    # 신호 파라미터
    A_VOL=2.0,             # 꼭지숏/바닥롱: 클라이맥스봉 거래량 >= 20봉 평균 x2
    A_EXT=1.5,             #   EMA20에서 ATR x1.5 이상 벗어난 꼬리
    A_LOOK=24,             #   다음 지지 = 클라이맥스 전 24봉(6시간) 저점
    B_LOOK=96,             # 낮은고점/눌림: 다음 지지 = 24시간 저점
    # 실시간
    SETUPS="B",            # 실제 진입 방식 (A 꼭지숏은 잠금구간 EV-라 그림자 기록만)
    UNIVERSE=120,          # 거래대금 상위 종목 수
    KLINE_LIMIT=320,
)
SETUP_NAME = {"A": "꼭지숏/바닥롱", "B": "낮은고점/눌림"}

FALLBACK_SYMS = """BTC ETH SOL XRP DOGE BNB ADA AVAX LINK SUI LTC DOT TRX BCH NEAR APT ARB OP FIL ATOM ETC INJ TIA SEI WIF 1000PEPE 1000SHIB 1000BONK 1000FLOKI ORDI WLD FET RENDER TAO ENA ONDO JUP PYTH STRK ZRO NOT TON HBAR AAVE UNI CRV LDO PENDLE ENS DYDX GMX RUNE STX IMX SAND MANA AXS GALA APE CHZ ALGO XLM VET ICP EGLD THETA KAVA ZEC DASH NEO IOTA GRT SNX COMP 1INCH SUSHI YFI BLUR JTO W ETHFI AEVO ALT MEME PEOPLE TRB BOME POPCAT MEW BRETT GOAT PNUT MOODENG ACT VIRTUAL FARTCOIN TRUMP HYPE KAITO IP BERA LAYER S WLFI PUMP XPL ASTER LINEA AVNT MYX 0G ZORA PENGU SPX TURBO NEIRO 1000SATS HMSTR DOGS CATI EIGEN ZK MANTA DYM PIXEL PORTAL SAGA OM AR KAS JASMY CFX ROSE MINA FLOW XTZ QNT ARKM CYBER ID HOOK SSV LPT GAS""".split()

# ───────────────────── 공통 도구 ─────────────────────
G, R_, Y, W, C_, GR, RST = "\033[92m", "\033[91m", "\033[93m", "\033[97m", "\033[96m", "\033[90m", "\033[0m"


def col(v, s=None, good=0.0):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return GR + "N/A" + RST
    s = s if s is not None else f"{v:+.2f}"
    return (G if v > good else R_ if v < good else W) + s + RST


def kst(ms):
    return dt.datetime.fromtimestamp(ms / 1000, KST)


def day_of(ms):
    return kst(ms).strftime("%m-%d")


def ema(x, n):
    return pd.Series(x).ewm(span=n, adjust=False).mean().values


def indicators(df):
    o, h, l, c, v = (df[k].values.astype(float) for k in ("o", "h", "l", "c", "v"))
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    atr = pd.Series(tr).ewm(alpha=1 / 14, adjust=False).mean().values
    d = np.diff(c, prepend=c[0])
    up = pd.Series(np.where(d > 0, d, 0)).ewm(alpha=1 / 14, adjust=False).mean().values
    dn = pd.Series(np.where(d < 0, -d, 0)).ewm(alpha=1 / 14, adjust=False).mean().values
    rsi = 100 - 100 / (1 + up / np.where(dn == 0, 1e-12, dn))
    vma = pd.Series(v).rolling(20).mean().shift(1).values
    return dict(t=df["t"].values.astype(np.int64), o=o, h=h, l=l, c=c, v=v, atr=atr, rsi=rsi, vma=vma,
                e20=ema(c, 20), e50=ema(c, 50), e80=ema(c, 80), e200=ema(c, 200))


def btc_state(a, i):
    """BTC 국면: 1시간봉 EMA80 vs EMA200 + RSI14 (느린 장세 판정)"""
    c, e80, e200, rsi = a["c"][i], a["e80"][i], a["e200"][i], a["rsi"][i]
    if c > e200 and e80 > e200:
        d = "상승"
    elif c < e200 and e80 < e200:
        d = "하락"
    else:
        d = "중립"
    return d, float(rsi)


# ───────────────────── 진입 신호 (매수·매도 조건) ─────────────────────
def scan_at(a, i, P=CFG):
    """닫힌 봉 i 기준 신호 목록. 각 신호: side(+1롱/-1숏), setup, entry, stop, support, risk%, tgtR, 근거"""
    out = []
    if i < 210:
        return out
    o, h, l, c, v, atr = a["o"], a["h"], a["l"], a["c"], a["v"], a["atr"]
    e20, e80, e200, vma = a["e20"], a["e80"], a["e200"], a["vma"]
    A = atr[i]
    if A <= 0 or c[i] <= 0:
        return out
    ultra = max((h[j] - l[j]) / l[j] * 100 for j in range(i - 3, i + 1))
    # ── A: 꼭지숏 / 바닥롱 (클라이맥스 거래량 + 꼬리 후 첫 반대 마감) ──
    for cb in (i - 1, i - 2, i - 3):
        if not (vma[cb] > 0 and v[cb] >= P["A_VOL"] * vma[cb]):
            continue
        mid = range(cb + 1, i)
        # 꼭지숏: 클라이맥스 고가 = 20봉 최고, EMA20에서 멀리, 이후 신고가 없음, i가 첫 음봉 마감, 거래량 감소
        if (h[cb] >= h[cb - 20:cb].max() and h[cb] - e20[cb] >= P["A_EXT"] * atr[cb]
                and h[cb + 1:i + 1].max() <= h[cb] and c[i] < o[i] and v[i] < v[cb]
                and all(c[j] >= o[j] for j in mid)):
            stop = h[cb] * 1.003
            sup = l[max(0, cb - P["A_LOOK"]):cb].min()
            out.append(dict(side=-1, setup="A", stop=stop, sup=sup, cb=cb,
                            why=f"꼭지숏 거래량x{v[cb] / vma[cb]:.1f} 첫음봉"))
        # 바닥롱: 대칭
        if (l[cb] <= l[cb - 20:cb].min() and e20[cb] - l[cb] >= P["A_EXT"] * atr[cb]
                and l[cb + 1:i + 1].min() >= l[cb] and c[i] > o[i] and v[i] < v[cb]
                and all(c[j] <= o[j] for j in mid)):
            stop = l[cb] * 0.997
            sup = h[max(0, cb - P["A_LOOK"]):cb].max()
            out.append(dict(side=1, setup="A", stop=stop, sup=sup, cb=cb,
                            why=f"바닥롱 거래량x{v[cb] / vma[cb]:.1f} 첫양봉"))
        if out:
            break
    # ── B: 낮은고점 숏 / 높은저점 롱 (추세 눌림 반등 끝) ──
    w0 = i - 5
    greens = sum(1 for j in range(w0, i) if c[j] > o[j])
    reds = 5 - greens
    if e80[i] < e200[i] and c[i] < e200[i] and e80[i] < e80[i - 8]:
        k = w0 + int(np.argmax(h[w0:i + 1]))
        ph = h[k]
        if (ph >= e20[k] - 0.2 * A and ph < h[i - 48:w0].max() and greens >= 2
                and c[i] < o[i] and c[i] < e20[i] and c[i] < l[i - 1]):
            out.append(dict(side=-1, setup="B", stop=max(ph + 0.2 * A, ph * 1.002),
                            sup=l[i - P["B_LOOK"]:i].min(), cb=k, why="낮은고점 눌림숏 EMA20반락"))
    if e80[i] > e200[i] and c[i] > e200[i] and e80[i] > e80[i - 8]:
        k = w0 + int(np.argmin(l[w0:i + 1]))
        pl = l[k]
        if (pl <= e20[k] + 0.2 * A and pl > l[i - 48:w0].min() and reds >= 2
                and c[i] > o[i] and c[i] > e20[i] and c[i] > h[i - 1]):
            out.append(dict(side=1, setup="B", stop=min(pl - 0.2 * A, pl * 0.998),
                            sup=h[i - P["B_LOOK"]:i].max(), cb=k, why="높은저점 눌림롱 EMA20반등"))
    for s in out:
        e = c[i]
        s["entry"] = e
        s["risk"] = abs(e - s["stop"]) / e * 100
        s["tgtR"] = (s["sup"] - e) * s["side"] / max(abs(e - s["stop"]), 1e-12)
        s["ultra"] = ultra
        s["atr"] = A
        # 점수: B(주력) = 손절이 가까울수록 우선, A = 기대R 클수록 우선
        s["score"] = (3.0 - min(s["risk"], 4) / 2) if s["setup"] == "B" else min(s["tgtR"], 4) / 2
    return out


# ───────────────────── 포지션 (매도 조건) ─────────────────────
class Pos:
    def __init__(self, sym, sig, ts, P, bal, btc):
        self.sym, self.side, self.setup, self.why = sym, sig["side"], sig["setup"], sig["why"]
        s = self.side
        self.entry = sig["entry"] * (1 + s * P["SLIP"] / 100)          # 시장가 진입 슬리피지
        self.stop0 = self.stop = sig["stop"]
        self.R = abs(self.entry - self.stop)
        if self.R <= 0:
            self.R = self.entry * 0.001
        self.risk_pct = self.R / self.entry * 100
        self.mode = P["EXIT_" + self.setup]
        tp_r = max(min(sig["tgtR"], P["TP_MAX_R"]), 1.0)
        self.tp = self.entry + s * tp_r * self.R if self.mode == "TP" else None
        self.tgtR = sig["tgtR"]
        # 수량: 손실 = 계좌 1%, 증거금 상한 = 자본 / 동시보유상한 (레버리지 기준)
        risk_usdt = bal * P["RISK_PCT"] / 100
        notional = min(risk_usdt / (self.risk_pct / 100), bal * P["LEVERAGE"] / P["MAX_OPEN"])
        self.qty = notional / self.entry
        self.notional = notional
        self.ts = ts
        self.bars = 0
        self.best = self.entry
        self.mfeR = 0.0
        self.maeR = 0.0
        self.mae1R = 0.0      # 진입 직후 최저 R (실시간=15분, 백테스트=첫 봉)
        self.fund = 0.0       # 펀딩 비용 USDT
        self.atr = sig.get("atr", 0)
        self.btc = btc
        self.cur = self.entry
        self.lock = ""
        self.P = P

    def r_of(self, price):
        return (price - self.entry) * self.side / self.R

    def _step(self):
        P, s = self.P, self.side
        for trig, lock in (P["STEP1"], P["STEP2"]):
            if self.mfeR >= trig:
                ns = self.entry + s * lock * self.R
                if (ns - self.stop) * s > 0:
                    self.stop, self.lock = ns, f"+{lock}R고정"
        if self.mode == "TRAIL" and self.mfeR >= P["TRAIL_START_R"] and self.atr > 0:
            ns = self.best - s * P["TRAIL_ATR"] * self.atr
            if (ns - self.stop) * s > 0:
                self.stop, self.lock = ns, "ATR트레일"

    def on_bar(self, h, l, c, atr):
        """백테스트·실시간 공통 봉 마감 처리. 청산이면 (가격, 사유) 반환"""
        s = self.side
        self.atr = atr or self.atr
        worst, bestp = (l, h) if s > 0 else (h, l)
        if (worst - self.stop) * s <= 0:                               # 손절(보수적: 손절 먼저)
            return self.stop, ("이익고정" if (self.stop - self.entry) * s > 0 else "구조손절")
        if self.tp is not None and (bestp - self.tp) * s >= 0:
            return self.tp, "목표익절"
        self.bars += 1
        if self.bars == 1 and self.P.get("_bt"):
            self.mae1R = min(0.0, self.r_of(worst))
        self.maeR = min(self.maeR, self.r_of(worst))
        if (bestp - self.best) * s > 0:
            self.best = bestp
        self.mfeR = max(self.mfeR, self.r_of(bestp))
        self.cur = c
        self._step()
        if self.bars >= self.P["TIME_BARS"] and self.mfeR < self.P["TIME_MIN_R"]:
            return c, "시간손절"
        return None

    def on_mark(self, price, now=None):
        """실시간 마크가격 감시 (거래소 STOP 주문 대용)"""
        s = self.side
        self.cur = price
        if now is not None and now - self.ts <= 15 * 60e3:
            self.mae1R = min(self.mae1R, self.r_of(price))
        if (price - self.stop) * s <= 0:
            return self.stop, ("이익고정" if (self.stop - self.entry) * s > 0 else "구조손절")
        if self.tp is not None and (price - self.tp) * s >= 0:
            return self.tp, "목표익절"
        if (price - self.best) * s > 0:
            self.best = price
        self.mfeR = max(self.mfeR, self.r_of(price))
        self.maeR = min(self.maeR, self.r_of(price))
        self._step()
        return None

    def close(self, px, reason, ts, n):
        P, s = self.P, self.side
        exit_px = px * (1 - s * P["SLIP"] / 100)
        gross = (exit_px - self.entry) * s * self.qty
        fee = (self.entry + exit_px) * self.qty * P["FEE"] / 100
        if self.fund == 0 and P.get("_bt"):                             # 백테스트 펀딩 추정
            self.fund = self.notional * P["FUND_8H"] / 100 * (ts - self.ts) / (8 * 3600e3)
        pnl = gross - fee - self.fund
        price_net = pnl / self.notional * 100
        Rn = pnl / (self.R * self.qty)
        roi = price_net * P["LEVERAGE"]
        mfe_roi = self.mfeR * self.risk_pct * P["LEVERAGE"]
        if pnl > 0:
            verdict = "계획대로" if reason == "목표익절" or Rn >= 1.5 else (
                "수익반납" if self.mfeR >= 1.5 else "익절빠름")
        else:
            verdict = "진입직후역행" if self.mae1R <= -0.7 else ("시간정리" if reason == "시간손절" else "손절")
        btcdir = "중립" if self.btc == "중립" else ("순" if (self.btc == "상승") == (s > 0) else "역")
        return dict(no=n, day=day_of(ts), sym=self.sym, side="LONG" if s > 0 else "SHORT", setup=self.setup,
                    why_in=self.why, why_out=reason + (f"({self.lock})" if self.lock and reason == "이익고정" else ""),
                    t_in=kst(self.ts).strftime("%m-%d %H:%M"), t_out=kst(ts).strftime("%m-%d %H:%M"),
                    ts_in=self.ts, ts_out=ts, entry=self.entry, exit=exit_px, stop0=self.stop0,
                    tp=self.tp or 0, risk_pct=self.risk_pct, tgtR=self.tgtR, R=Rn, price_pct=price_net, roi=roi,
                    pnl=pnl, fee=fee, fund=self.fund, mfeR=self.mfeR, maeR=self.maeR, mae1R=self.mae1R,
                    mfe_roi=mfe_roi, mae15_roi=self.mae1R * self.risk_pct * P["LEVERAGE"],
                    bars=self.bars, btc=btcdir, verdict=verdict, back60="")


# ───────────────────── 엔진 (백테스트·실시간 공통 포트폴리오 규칙) ─────────────────────
class Engine:
    def __init__(self, P, shadow=False):
        self.P = P
        self.bal = P["BALANCE"]
        self.pos = {}
        self.trades = []
        self.last_side = {1: 0, -1: 0}
        self.cool = {}
        self.day_sl = Counter()
        self.funnel = Counter()
        self.funnel_day = defaultdict(Counter)
        self.shadow_on = shadow
        self.shadow = []          # 막힌 신호 가상 추적 (그림자 기록)
        self.shadow_done = []
        self.blocked = 0

    def filt(self, sym, s, ts, btc):
        P = self.P
        if s["setup"] not in P["SETUPS"]:
            return "그림자" + s["setup"]
        if s["risk"] > P["MAX_RISK"]:
            return "손절>%.0f%%" % P["MAX_RISK"]
        if s["risk"] < P["MIN_RISK"]:
            return "손절<%.1f%%" % P["MIN_RISK"]
        if s["setup"] in P["RR_SETUPS"] and s["tgtR"] < P["MIN_RR"]:
            return "기대<%.1fR" % P["MIN_RR"]
        if s["ultra"] >= P["ULTRA_VOL"]:
            return "초고변동"
        if P["BTC_ALIGN"] and btc:
            if (btc[0] == "상승" and s["side"] < 0) or (btc[0] == "하락" and s["side"] > 0):
                return "BTC역방향"
        if P["BTC_FILTER"] and btc:
            d, r = btc
            if s["side"] < 0 and d == "상승" and r >= 60:
                return "BTC필터"
            if s["side"] > 0 and d == "하락" and r <= 40:
                return "BTC필터"
        if sym in self.pos:
            return "보유중"
        if self.cool.get(sym, 0) > ts:
            return "SL쿨다운"
        if self.day_sl[(sym, day_of(ts))] >= P["DAY_SL_BAN"]:
            return "당일SL2회"
        return None

    def on_signals(self, ts, cands, btc):
        """cands: [(sym, sig)]. 필터 -> 측별 점수 최고 1건 -> 간격·상한"""
        P = self.P
        d = day_of(ts)
        ok = {1: [], -1: []}
        for sym, s in cands:
            self.funnel["패턴"] += 1
            self.funnel_day[d]["패턴"] += 1
            why = self.filt(sym, s, ts, btc)
            if why:
                self.funnel[why] += 1
                self.funnel_day[d][why] += 1
                self.blocked += 1
                if self.shadow_on and why not in ("보유중", "SL쿨다운", "당일SL2회") and s["risk"] < 8:
                    self.shadow.append((why, Pos(sym, s, ts, P, self.bal, btc[0] if btc else "중립")))
            else:
                ok[s["side"]].append((sym, s))
        opened = []
        for side in (1, -1):
            lst = sorted(ok[side], key=lambda x: -x[1]["score"])
            for k, (sym, s) in enumerate(lst):
                why = None
                if k >= P["PER_SCAN_SIDE"]:
                    why = "스캔1건"
                elif ts - self.last_side[side] < P["SIDE_GAP_MIN"] * 60e3:
                    why = "측간격"
                elif len(self.pos) >= P["MAX_OPEN"]:
                    why = "보유상한"
                elif sym in self.pos:
                    why = "보유중"
                if why:
                    self.funnel[why] += 1
                    self.funnel_day[d][why] += 1
                    self.blocked += 1
                    continue
                p = Pos(sym, s, ts, P, self.bal, btc[0] if btc else "중립")
                self.pos[sym] = p
                self.last_side[side] = ts
                self.funnel["진입"] += 1
                self.funnel_day[d]["진입"] += 1
                opened.append(p)
        return opened

    def do_close(self, sym, px, reason, ts):
        p = self.pos.pop(sym)
        t = p.close(px, reason, ts, len(self.trades) + 1)
        self.bal += t["pnl"]
        t["bal"] = self.bal
        if t["pnl"] < 0 and reason == "구조손절":
            self.cool[sym] = ts + self.P["SL_COOL_MIN"] * 60e3
            self.day_sl[(sym, day_of(ts))] += 1
        self.trades.append(t)
        return t

    def shadow_bar(self, sym, h, l, c, atr, ts):
        keep = []
        for why, p in self.shadow:
            if p.sym == sym:
                r = p.on_bar(h, l, c, atr)
                if r:
                    t = p.close(r[0], r[1], ts, 0)
                    t["block"] = why
                    self.shadow_done.append(t)
                    continue
            keep.append((why, p))
        self.shadow = keep


# ───────────────────── 통계 (EV · RR · 승률) ─────────────────────
def stats(tr, key="roi"):
    n = len(tr)
    if n == 0:
        return dict(n=0, win=None, rr=None, ev=None, evR=None, pf=None, pnl=0.0, be=None, mdd=None, worst=None)
    xs = [t[key] for t in tr]
    w = [x for x in xs if x > 0]
    lo = [x for x in xs if x <= 0]
    # RR은 R 기준 (1R 손익구조): 평균이익R ÷ 평균손실R
    rw = [t["R"] for t in tr if t["R"] > 0]
    rl = [-t["R"] for t in tr if t["R"] <= 0]
    rr = (sum(rw) / len(rw)) / (sum(rl) / len(rl)) if (rw and rl and sum(rl) > 0) else None
    pw = sum(t["pnl"] for t in tr if t["pnl"] > 0)
    pl = -sum(t["pnl"] for t in tr if t["pnl"] <= 0)
    eq, peak, mdd = 0.0, 0.0, 0.0
    for t in tr:
        eq += t["pnl"]
        peak = max(peak, eq)
        mdd = max(mdd, (peak - eq) / (CFG["BALANCE"] + peak) * 100)
    return dict(n=n, win=len(w) / n * 100, rr=rr, ev=sum(xs) / n, evR=sum(t["R"] for t in tr) / n,
                pf=pw / pl if pl > 0 else None, pnl=sum(t["pnl"] for t in tr),
                be=(1 / (1 + rr) * 100) if rr else None, mdd=mdd, worst=min(xs),
                avgw=sum(t["R"] for t in tr if t["R"] > 0) / max(1, sum(1 for t in tr if t["R"] > 0)),
                avgl=sum(t["R"] for t in tr if t["R"] <= 0) / max(1, sum(1 for t in tr if t["R"] <= 0)))


def win_ok(st):
    """1209 MD: 승률이 아니라 EV로 판단 -> 승률 기준 = 본전승률 초과 (50% 고정 아님)"""
    return st["win"] is not None and st["be"] is not None and st["win"] > st["be"]


def judge(st):
    if st["n"] < 30:
        return Y + "보류" + RST
    ok = st["ev"] > 0 and (st["rr"] or 0) >= 1.5 and win_ok(st)
    if ok and st["ev"] >= 1 and (st["rr"] or 0) >= 2 and (st["pf"] or 0) >= 1.5:
        return G + "우수" + RST
    if ok:
        return G + "합격" + RST
    return R_ + "불합격" + RST


def f2(v, fmt="{:.2f}"):
    return "N/A" if v is None else fmt.format(v)


# ───────────────────── 데이터 ─────────────────────
SESSION = requests.Session()
API_BAN = {"until": 0, "msg": ""}


def api_get(path, params=None):
    if time.time() < API_BAN["until"]:
        return None
    try:
        r = SESSION.get("https://fapi.binance.com" + path, params=params, timeout=10)
    except Exception:
        return None
    if r.status_code in (429, 418):
        wait = int(r.headers.get("Retry-After", 60))
        API_BAN["until"] = time.time() + wait
        API_BAN["msg"] = f"API {r.status_code} 제한! {wait}초 호출중지"
        try:
            import winsound
            winsound.Beep(1500, 400)
        except Exception:
            print("\a", end="")
        return None
    if r.status_code != 200:
        return None
    return r.json()


def top_symbols(n):
    t = api_get("/fapi/v1/ticker/24hr")
    if not t:
        return None
    ex = api_get("/fapi/v1/exchangeInfo")
    ok = None
    if ex:
        ok = {s["symbol"] for s in ex["symbols"] if s.get("status") == "TRADING"
              and s.get("contractType") == "PERPETUAL" and s.get("quoteAsset") == "USDT"}
    rows = [x for x in t if x["symbol"].endswith("USDT") and (ok is None or x["symbol"] in ok)
            and not x["symbol"].startswith(("USDC", "FDUSD", "BTCDOM"))]
    rows.sort(key=lambda x: -float(x["quoteVolume"]))
    syms = [x["symbol"] for x in rows[:n]]
    if "BTCUSDT" not in syms:
        syms.insert(0, "BTCUSDT")
    return syms


def kl_df(rows):
    df = pd.DataFrame([[int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[7])] for r in rows],
                      columns=["t", "o", "h", "l", "c", "v"])
    return df.drop_duplicates("t").sort_values("t").reset_index(drop=True)


def vision_history(sym, days, cache):
    """data.binance.vision 캔들 (지난 달 = 월 파일, 이번 달 = 일 파일). 캐시 저장"""
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, f"{sym}_{TF}_{days[0]}_{days[-1]}.csv")
    if os.path.exists(path):
        return pd.read_csv(path)
    urls, months = [], sorted({d[:7] for d in days})
    cur = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    for m in months:
        md = [d for d in days if d.startswith(m)]
        if m < cur and len(md) > 3:
            urls.append(f"https://data.binance.vision/data/futures/um/monthly/klines/{sym}/{TF}/{sym}-{TF}-{m}.zip")
        else:
            urls += [f"https://data.binance.vision/data/futures/um/daily/klines/{sym}/{TF}/{sym}-{TF}-{d}.zip" for d in md]
    rows = []
    for u in urls:
        try:
            r = SESSION.get(u, timeout=30)
            if r.status_code != 200:
                continue
            z = zipfile.ZipFile(io.BytesIO(r.content))
            for line in z.read(z.namelist()[0]).decode().splitlines():
                if line and line[0].isdigit():
                    rows.append(line.split(","))
        except Exception:
            continue
    if len(rows) < 300:
        return None
    df = kl_df(rows)
    t0 = int(dt.datetime.strptime(days[0], "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
    df = df[df.t >= t0].reset_index(drop=True)
    df.to_csv(path, index=False)
    return df


def fapi_history(sym, n_days):
    out, end = [], None
    need = n_days * 86400_000 // BAR_MS
    while len(out) < need:
        p = dict(symbol=sym, interval=TF, limit=1500)
        if end:
            p["endTime"] = end
        rows = api_get("/fapi/v1/klines", p)
        if not rows:
            break
        out = rows + out
        end = int(rows[0][0]) - 1
        if len(rows) < 1500:
            break
        time.sleep(0.2)
    return kl_df(out) if len(out) > 300 else None


# ───────────────────── 백테스트 (확인 실행) ─────────────────────
def precompute(data):
    """종목별 지표 + 모든 봉의 신호를 한 번만 계산"""
    ind, sigs = {}, defaultdict(list)
    for sym, df in data.items():
        a = indicators(df)
        ind[sym] = a
        for i in range(210, len(a["t"])):
            for s in scan_at(a, i):
                sigs[int(a["t"][i])].append((sym, s))
    return ind, sigs


def backtest(ind, sigs, P, t_from, t_to, shadow=False):
    P = dict(P, _bt=True)
    eng = Engine(P, shadow=shadow)
    btc = ind.get("BTCUSDT")
    bidx = {int(t): k for k, t in enumerate(btc["t"])} if btc else {}
    idx = {s: {int(t): k for k, t in enumerate(a["t"])} for s, a in ind.items()}
    times = sorted({int(t) for a in ind.values() for t in a["t"] if t_from <= t < t_to})
    for ts in times:
        for sym in list(eng.pos):
            k = idx[sym].get(ts)
            if k is None:
                continue
            a = ind[sym]
            r = eng.pos[sym].on_bar(a["h"][k], a["l"][k], a["c"][k], a["atr"][k])
            if r:
                eng.do_close(sym, r[0], r[1], ts + BAR_MS)
        if shadow and eng.shadow:
            for sym in {p.sym for _, p in eng.shadow}:
                k = idx[sym].get(ts)
                if k is not None:
                    a = ind[sym]
                    eng.shadow_bar(sym, a["h"][k], a["l"][k], a["c"][k], a["atr"][k], ts + BAR_MS)
        c = sigs.get(ts)
        if c:
            b = btc_state(btc, bidx[ts]) if ts in bidx else None
            # 신호 ts = 봉 시작 시각, 진입은 봉 마감(ts+1봉)
            eng.on_signals(ts + BAR_MS, c, b)
    # 백테스트 끝: 보유는 미청산으로 남김
    for t in eng.trades:  # 손절 후 60분 진입가 회복 여부
        if t["why_out"].startswith("구조손절"):
            a, k0 = ind[t["sym"]], idx[t["sym"]].get(t["ts_out"])
            if k0 is not None:
                seg = a["h"][k0:k0 + 4] if t["side"] == "SHORT" else a["l"][k0:k0 + 4]
                back = (seg.min() <= t["entry"]) if t["side"] == "SHORT" else (seg.max() >= t["entry"])
                t["back60"] = "Y" if back else "N"
    return eng


def monte_carlo(rs, n=1000, risk=1.0):
    worst_streak, mdds = [], []
    for _ in range(n):
        x = rs[:]
        random.shuffle(x)
        eq, peak, mdd, st, mx = 0.0, 0.0, 0.0, 0, 0
        for r in x:
            eq += r * risk
            peak = max(peak, eq)
            mdd = max(mdd, peak - eq)
            st = st + 1 if r <= 0 else 0
            mx = max(mx, st)
        worst_streak.append(mx)
        mdds.append(mdd)
    worst_streak.sort()
    mdds.sort()
    return worst_streak[int(n * 0.95)], mdds[int(n * 0.95)]


def save_csv(path, rows, fields=None):
    if not rows:
        return
    fields = fields or list(rows[0].keys())
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in r.items()})
    for _ in range(3):
        try:
            os.replace(tmp, path)
            return True
        except PermissionError:
            print(Y + f"엑셀이 {os.path.basename(path)}을 잡고 있음 → 닫아 주세요" + RST)
            time.sleep(2)
    return False


def load_data(n_days, syms=None, cache_dir=None):
    """n_days = 매매 구간. 지표 준비(210봉)용 날짜를 앞에 더 받음"""
    today = dt.datetime.now(dt.timezone.utc).date()
    warm = math.ceil(215 * BAR_MS / 86400_000)
    days = [(today - dt.timedelta(days=k)).strftime("%Y-%m-%d") for k in range(n_days + warm, 0, -1)]
    syms = syms or top_symbols(150) or [s + "USDT" for s in FALLBACK_SYMS]
    cache_dir = cache_dir or os.path.join(BASE, "1209_cache")
    data = {}
    print(f"데이터 받기: {len(syms)}종목 x {n_days}일+준비{warm}일 ({TF}봉) ...")
    import concurrent.futures as cf

    def one(s):
        df = vision_history(s, days, cache_dir)
        if df is None:
            df = fapi_history(s, n_days + warm)
        return s, df
    with cf.ThreadPoolExecutor(8) as ex:
        for k, (s, df) in enumerate(ex.map(one, syms)):
            if df is not None and len(df) > 400:
                data[s] = df
            if (k + 1) % 20 == 0:
                print(f"  {k + 1}/{len(syms)}")
    t0 = int(dt.datetime.strptime(days[warm], "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)
    t1 = int(dt.datetime.strptime(days[-1], "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp() * 1000) + 86400000
    return data, t0, t1


SETTINGS = [
    ("추천 B눌림", dict()),
    ("A+B 합산", dict(SETUPS="AB")),
    ("A꼭지만", dict(SETUPS="A")),
    ("완화 RR1.5", dict(MIN_RR=1.5)),
    ("엄격 3%", dict(MAX_RISK=3.0)),
    ("동시보유15", dict(MAX_OPEN=15)),
    ("BTC순방향끔", dict(BTC_ALIGN=False)),
    ("B에 RR2+TP", dict(RR_SETUPS="AB", EXIT_B="TP")),
]


def run_check(args):
    os.system("")
    data, t0, t1 = load_data(args.days, cache_dir=args.cache)
    print(f"신호 계산 중 ... ({len(data)}종목)")
    ind, sigs = precompute(data)
    split = t0 + int((t1 - t0) * 0.67)       # 앞 2/3 = 설계구간, 뒤 1/3 = 잠금구간
    ndays = (t1 - t0) / 86400000
    L = []

    def p(s=""):
        print(s)
        L.append(s)
    p("═" * 20)
    p(f"{FILE}")
    p(f"확인 실행 {kst(t0).strftime('%m-%d')}~{kst(t1 - 1).strftime('%m-%d')} {ndays:.0f}일 {len(data)}종목")
    p(f"앞 {(split - t0) / 864e5:.0f}일 설계 / 뒤 {(t1 - split) / 864e5:.0f}일 잠금확인")
    p("─" * 20)
    p("설정         일평균 최소 EV_R  RR  승률  PF  앞EV 뒤EV")
    res = {}
    for name, ov in SETTINGS:
        P = dict(CFG, **ov)
        eng = backtest(ind, sigs, P, t0, t1, shadow=(name == SETTINGS[0][0]))
        tr = eng.trades
        st = stats(tr, "R")
        per_day = Counter(day_of(t["ts_in"]) for t in tr)   # 진입한 날 기준
        alld = [kst(t0 + k * 864e5).strftime("%m-%d") for k in range(int(ndays))]
        cnts = [per_day.get(d, 0) for d in alld]
        fr = stats([t for t in tr if t["ts_in"] < split], "R")
        bk = stats([t for t in tr if t["ts_in"] >= split], "R")
        res[name] = (eng, st, cnts, alld, fr, bk)
        p(f"{name:<11}{sum(cnts) / len(cnts):>5.1f}{min(cnts):>4}{f2(st['evR'], '{:+.2f}'):>6}"
          f"{f2(st['rr']):>5}{f2(st['win'], '{:.0f}%'):>5}{f2(st['pf']):>5}"
          f"{f2(fr['evR'], '{:+.2f}'):>6}{f2(bk['evR'], '{:+.2f}'):>6}")
    p("─" * 20)
    name = SETTINGS[0][0]
    eng, st, cnts, alld, fr, bk = res[name]
    tr = eng.trades
    p(f"[{name}] 상세 (R=손절거리, 비용 반영)")
    stp = stats(tr, "roi")
    p(f"청산 {st['n']}건 EV {f2(st['evR'], '{:+.2f}')}R  EV% {f2(stp['ev'], '{:+.2f}')}(10x증거금)")
    p(f"승률 {f2(st['win'])}%  RR {f2(st['rr'])}(R기준)  본전승률 {f2(st['be'])}%")
    p(f"평균이익 {st['avgw']:+.2f}R  평균손실 {st['avgl']:+.2f}R  PF {f2(st['pf'])}")
    if tr:
        rs = sorted([t["R"] for t in tr])
        top1 = (sum(rs) - rs[-1]) / max(1, len(rs) - 1)
        symsh = Counter()
        for t in tr:
            if t["R"] > 0:
                symsh[t["sym"]] += t["R"]
        totw = sum(symsh.values()) or 1
        topsym = symsh.most_common(1)[0] if symsh else ("-", 0)
        ws, md = monte_carlo([t["R"] for t in tr])
        p(f"상위1건 빼면 EV {top1:+.2f}R / 최대종목 {topsym[0][:-4]} {topsym[1] / totw * 100:.0f}%")
        p(f"몬테카를로95%: 연패 {ws}회, MDD {md:.1f}R(=계좌{md * CFG['RISK_PCT']:.1f}%)")
        wins = [t for t in tr if t["R"] > 0]
        loss = [t for t in tr if t["R"] <= 0]
        adv = sum(1 for t in tr if t["mae1R"] <= -0.7) / len(tr) * 100
        mae90 = sorted(-t["maeR"] for t in wins)[int(len(wins) * 0.9) - 1] if len(wins) >= 10 else None
        mfe_l = sum(1 for t in loss if t["mfeR"] >= 1) / max(1, len(loss)) * 100
        p(f"진입직후역행 {adv:.0f}% (목표 30%↓)  진거래 MFE+1R↑ {mfe_l:.0f}%")
        p(f"이긴거래 MAE90% {f2(mae90)}R (손절=1R보다 작아야 정상)")
    p("─" * 20)
    p("[구분]          건  EV_R   RR  승률")
    for lab, sub in (("LONG", [t for t in tr if t["side"] == "LONG"]), ("SHORT", [t for t in tr if t["side"] == "SHORT"]),
                     ("A 꼭지숏/바닥롱", [t for t in tr if t["setup"] == "A"]),
                     ("B 낮은고점/눌림", [t for t in tr if t["setup"] == "B"]),
                     ("BTC 순방향", [t for t in tr if t["btc"] == "순"]), ("BTC 역방향", [t for t in tr if t["btc"] == "역"])):
        s2 = stats(sub, "R")
        p(f"{lab:<14}{s2['n']:>4}{f2(s2['evR'], '{:+.2f}'):>6}{f2(s2['rr']):>5}{f2(s2['win'], '{:.0f}%'):>5}")
    p("─" * 20)
    p("[청산사유]       건  EV_R")
    rsn = defaultdict(list)
    for t in tr:
        rsn[t["why_out"].split("(")[0]].append(t)
    for k, v in sorted(rsn.items(), key=lambda x: -len(x[1])):
        p(f"{k:<12}{len(v):>5}{sum(t['R'] for t in v) / len(v):>+7.2f}")
    p("─" * 20)
    p("[필터 퍼널] 패턴 -> 진입 (어디서 막혔나)")
    fn = eng.funnel
    p(f"패턴 {fn['패턴']} -> 진입 {fn['진입']}")
    for k, v in fn.most_common():
        if k not in ("패턴", "진입"):
            p(f"  {k:<10}{v:>6}")
    if eng.shadow_done:
        p("[그림자] 막힌 신호의 가상 결과 (참고)")
        sh = defaultdict(list)
        for t in eng.shadow_done:
            sh[t["block"]].append(t)
        for k, v in sorted(sh.items(), key=lambda x: -len(x[1])):
            s2 = stats(v, "R")
            p(f"  {k:<10}{s2['n']:>5}건 EV {f2(s2['evR'], '{:+.2f}')}R 승률 {f2(s2['win'], '{:.0f}')}%")
    p("─" * 20)
    p("[날짜별 진입 수]")
    line = ""
    for d, n in zip(alld, cnts):
        line += f"{d[3:]}:{n:<3}"
        if len(line) > 40:
            p(line)
            line = ""
    if line:
        p(line)
    days_ok = sum(1 for n in cnts if n >= 8)
    p(f"하루 평균 {sum(cnts) / len(cnts):.1f}건, 8건↑ {days_ok}/{len(cnts)}일, 5건 미만 {sum(1 for n in cnts if n < 5)}일")
    p("─" * 20)
    p("합격선: 100건↑ / 뒤EV+ / PF1.3↑ / 상위1건 빼도+ / 한종목 30%↓")
    ok = [st["n"] >= 100, (bk["evR"] or -1) > 0, (st["pf"] or 0) >= 1.3]
    p(f"현재: 건수{'✓' if ok[0] else '✗'} 뒤EV{'✓' if ok[1] else '✗'} PF{'✓' if ok[2] else '✗'}")
    p("주의: 현재 상위종목 기준 = 생존편향. 진입 수는 믿을만, EV는 참고")
    p(FILE)
    out = os.path.join(BASE, f"{TAG}_check_trades.csv")
    save_csv(out, tr)
    save_csv(os.path.join(BASE, f"{TAG}_check_shadow.csv"), eng.shadow_done)
    with open(os.path.join(BASE, f"{TAG}_check_report.txt"), "w", encoding="utf-8-sig") as f:
        import re
        f.write("\n".join(re.sub(r"\033\[\d+m", "", x) for x in L))
    print(f"\n저장: {out}\n      {TAG}_check_report.txt / {TAG}_check_shadow.csv")
    return eng


# ───────────────────── 화면 (1202/1203 표준, 한 페이지) ─────────────────────
def perf_line(lab, st, w=8):
    if st["n"] == 0:
        return f"{lab:<{w}} 0  {GR}N/A{RST}"
    evs = "%+.2f" % st["ev"]
    return (f"{lab:<{w}}{st['n']:>3} {col(st['ev'], evs)} "
            f"{col((st['rr'] or 0) - 1.5, f2(st['rr']))} {col(1 if win_ok(st) else -1, f2(st['win'], '{:.1f}'))} {judge(st)}")


def checklist(tr):
    n = len(tr)
    if n < 30:
        return [Y + "보류" + RST] * 3, "청산 30건까지 데이터 축적 (조건 변경 보류)", {}
    loss = [t for t in tr if t["pnl"] <= 0]
    wins = [t for t in tr if t["pnl"] > 0]
    adv = sum(1 for t in loss if t["mae15_roi"] <= -20) / max(1, len(loss)) * 100
    cap = sum(t["roi"] / t["mfe_roi"] for t in wins if t["mfe_roi"] > 0) / max(1, len(wins)) * 100
    pre = sum(1 for t in loss if t["mfe_roi"] >= 20) / max(1, len(loss)) * 100
    sl = [t for t in tr if t["why_out"].startswith("구조손절") and t["back60"]]
    back = sum(1 for t in sl if t["back60"] == "Y") / max(1, len(sl)) * 100
    st = stats(tr)
    e_ok = adv < 25
    t_ok = cap >= 50 and pre < 30
    s_ok = (st["rr"] or 0) >= 1 and back < 40
    c = lambda ok: (G + "적정" + RST) if ok else (R_ + "부적정" + RST)
    msg = [m for ok, m in ((e_ok, "진입 직후 역행 감소"), (t_ok, "익절 위치(수익 반납) 조정"),
                           (s_ok, "손절 거리 최적화")) if not ok]
    return [c(e_ok), c(t_ok), c(s_ok)], (" 및 ".join(msg) if msg else "현재 조건 유지, 표본 확대"), \
        dict(adv=adv, cap=cap, pre=pre, back=back)


def render(eng, now_ms, height, status, btc, next_scan, start_ms, page=1):
    P = eng.P
    tr = eng.trades
    today = day_of(now_ms)
    td = [t for t in tr if t["day"] == today]
    wk = [t for t in tr if t["ts_out"] >= now_ms - 7 * 864e5]
    hold = sorted(eng.pos.values(), key=lambda p: -p.r_of(p.cur))
    st = stats(tr)
    sep, sep2 = "─" * 20, "═" * 20
    fixed_head = []
    lines = []
    fixed_head.append(C_ + FILE[:45] + RST)
    fixed_head.append(f"시작 {kst(start_ms).strftime('%m-%d %H:%M')} 현재 {kst(now_ms).strftime('%m-%d %H:%M:%S')}")
    if API_BAN["until"] > time.time():
        fixed_head.append(R_ + "■ " + API_BAN["msg"] + RST)
    bd, brsi = btc if btc else ("?", 0)
    bcol = G if bd == "상승" else R_ if bd == "하락" else W
    flt = []
    if (P["BTC_ALIGN"] and bd == "상승") or (P["BTC_FILTER"] and bd == "상승" and brsi >= 60):
        flt.append("숏차단")
    if (P["BTC_ALIGN"] and bd == "하락") or (P["BTC_FILTER"] and bd == "하락" and brsi <= 40):
        flt.append("롱차단")
    fixed_head.append(f"BTC {bcol}{bd}{RST} RSI {brsi:.1f} 필터 {Y + ','.join(flt) + RST if flt else '없음'} {status}")
    ns = max(0, int((next_scan - now_ms) / 1000))
    gaps = []
    for sd, nm in ((1, "롱"), (-1, "숏")):
        g = max(0, int((eng.last_side[sd] + P["SIDE_GAP_MIN"] * 60e3 - now_ms) / 60e3))
        gaps.append(f"{nm}{g}분" if g else f"{nm}가능")
    fdt = eng.funnel_day.get(day_of(now_ms), Counter())
    held = sum(v for k, v in fdt.items() if k not in ("패턴", "진입"))
    fixed_head.append(f"다음스캔 {ns // 60}:{ns % 60:02d} {' '.join(gaps)} 오늘보류 {held}")
    # 3대 핵심
    ck, ai, _ = checklist(tr)
    n_ = st["n"]
    if n_ < 30:
        core = (f"{Y}승률 {f2(st['win'])}%  RR {f2(st['rr'])}  EV {f2(st['ev'], '{:+.2f}')}%{RST}"
                f" {Y}보류({n_}건){RST}")
    else:
        core = (f"승률 {col(1 if win_ok(st) else -1, f2(st['win']) + '%')}  RR {col((st['rr'] or 0) - 1.5, f2(st['rr']))}"
                f"  EV {col(st['ev'], f2(st['ev'], '{:+.2f}') + '%')}")
    evr = f" {f2(st['evR'], '{:+.2f}')}R 본전승률{f2(st['be'], '{:.0f}')}%" if n_ else ""
    core_blk = [sep, "[3대 핵심 성과지표]" + evr, core,
                f"[체크] ①진입 {ck[0]} ②익절 {ck[1]} ③손절 {ck[2]}", "[AI] " + ai]
    # 손익
    real_td = sum(t["pnl"] for t in td)
    unreal = sum((p.cur - p.entry) * p.side * p.qty for p in hold)
    real_all = sum(t["pnl"] for t in tr)
    base = P["BALANCE"]
    money = [f"실현(오늘) {col(real_td)} 미실현 {col(unreal)}",
             f"종합 {col(real_all + unreal)}USDT {col((real_all + unreal) / base * 100, f'{(real_all + unreal) / base * 100:+.2f}%')}"]

    def hold_blk(k):
        if not hold:
            return [f"[보유 0건]"]
        rois = [p.r_of(p.cur) * p.risk_pct * P["LEVERAGE"] for p in hold]
        wr = sum(1 for x in rois if x > 0) / len(rois) * 100
        out = [f"[보유 {len(hold)}건] 평균 {col(sum(rois) / len(rois))}% 승률 {wr:.0f}% 최저 {col(min(rois))}%"]
        for j, p in enumerate(hold[:k]):
            roi = p.r_of(p.cur) * p.risk_pct * P["LEVERAGE"]
            m = int((now_ms - p.ts) / 60e3)
            rs = "%+.1fR" % p.r_of(p.cur)
            out.append(f"{j + 1} {p.sym[:-4][:8]:<8}{'▲' if p.side > 0 else '▼'}{col(roi):>6} {col(p.r_of(p.cur), rs)} {m}분")
            out.append(f"  {p.entry:.5g}→{p.cur:.5g} {GR}{p.why[:16]}{RST}")
        if len(hold) > k:
            out.append(f"  외 {len(hold) - k}건 숨김")
        return out

    def close_blk(k):
        s2 = stats(td)
        out = [f"[청산 오늘 {len(td)}건] EV {col(s2['ev']) if s2['n'] else 'N/A'} RR {f2(s2['rr'])} 승률 {f2(s2['win'], '{:.0f}')}%"]
        for t in tr[::-1][:k]:
            vc = G if t["verdict"] == "계획대로" else (Y if t["verdict"] in ("익절빠름", "수익반납", "시간정리") else R_)
            rs = "%+.1fR" % t["R"]
            out.append(f"{t['sym'][:-4][:8]:<8}{'▲' if t['side'] == 'LONG' else '▼'}{col(t['roi']):>6} {col(t['R'], rs)} {vc}{t['verdict']}{RST}")
            out.append(f"  {t['t_in'][6:]}→{t['t_out'][6:]} {t['entry']:.5g}→{t['exit']:.5g} {t['why_out'][:10]}")
        if len(tr) > k:
            out.append(f"  외 {len(tr) - k}건 숨김")
        return out

    def perf_blk(full):
        rows = [("오늘", td), ("1주", wk), ("전체", tr)]
        if full:
            rows += [("LONG", [t for t in tr if t["side"] == "LONG"]), ("SHORT", [t for t in tr if t["side"] == "SHORT"]),
                     ("A꼭지", [t for t in tr if t["setup"] == "A"]), ("B눌림", [t for t in tr if t["setup"] == "B"]),
                     ("BTC순", [t for t in tr if t["btc"] == "순"]), ("BTC역", [t for t in tr if t["btc"] == "역"])]
        out = ["[성적] 구분    건  EV%  RR  승률 판정"]
        for lab, sub in rows:
            out.append(perf_line(lab, stats(sub)))
        out.append("리버스      N/A (정방향 전용)")
        return out

    def day_blk(k):
        days = sorted({t["day"] for t in tr}, reverse=True)
        if k == 0:
            pos = sum(1 for d in days[:7] if (stats([t for t in tr if t["day"] == d])["ev"] or 0) > 0)
            return [f"[날짜별] EV플러스 {pos}/{min(7, len(days))}일"]
        out = ["[날짜별] 날짜  건  EV%  RR  승률"]
        for d in days[:k]:
            out.append(perf_line(d, stats([t for t in tr if t["day"] == d]), 6))
        return out

    def self_blk(full):
        good, bad = [], []
        if tr:
            byv = Counter(t["verdict"] for t in tr)
            good.append(f"계획대로 {byv.get('계획대로', 0)}건")
            if st["rr"] and st["rr"] >= 2:
                good.append(f"RR {st['rr']:.2f}≥2")
            al = st.get("avgl", 0)
            if al < -1.2:
                bad.append(f"평균손실 {al:.2f}R(STOP점검)")
            if byv.get("진입직후역행"):
                bad.append(f"직후역행 {byv['진입직후역행']}건")
            if byv.get("수익반납"):
                bad.append(f"수익반납 {byv['수익반납']}건")
        fd = eng.funnel_day.get(today, Counter())
        top = [f"{k}{v}" for k, v in fd.most_common() if k not in ("패턴", "진입")][:2]
        out = [f"[셀프] 잘된점 {G}{', '.join(good) or '-'}{RST}",
               f"       못된점 {R_}{', '.join(bad) or '-'}{RST}",
               f"[필터] 패턴{fd['패턴']}→진입{fd['진입']} {' '.join(top) or '-'}"]
        return out if full else out[2:]

    rule = [f"{GR}진입: {TF} 낮은고점/눌림 BTC순방향, 손절≤{P['MAX_RISK']:.0f}%{RST}",
            f"{GR}청산: 계단 1.5→0.5R 2.5→1.5R, 2R후 ATR×{P['TRAIL_ATR']} 트레일, 시간{P['TIME_BARS']}봉 손실{P['RISK_PCT']}%{RST}"]
    if page == 2:   # 종목별 + 퍼널 전체
        bysym = defaultdict(list)
        for t in tr:
            bysym[t["sym"]].append(t)
        lines = [sep2, "[종목별] 종목    건  EV%  RR  승률"]
        ss = sorted(bysym.items(), key=lambda x: -(stats(x[1])["ev"] or 0))
        for s, v in ss[:max(3, (height - 14) // 2)] + (ss[-3:] if len(ss) > 6 else []):
            lines.append(perf_line(s[:-4][:7], stats(v), 7))
        lines.append(sep)
        lines.append("[필터 퍼널 전체]")
        lines.append(" ".join(f"{k}{v}" for k, v in eng.funnel.most_common()))
        body = fixed_head + lines + [sep, "1=요약 2=종목/퍼널 q=종료", C_ + FILE[:45] + RST]
        return "\n".join(body[:height - 1])
    # 단계별 축소: 한 페이지 절대 넘김 금지
    levels = [
        dict(rule=True, hold=4, close=3, full=True, days=7, self=True),
        dict(rule=False, hold=4, close=3, full=True, days=5, self=True),
        dict(rule=False, hold=3, close=2, full=True, days=3, self=True),
        dict(rule=False, hold=2, close=2, full=False, days=3, self=False),
        dict(rule=False, hold=2, close=1, full=False, days=0, self=False),
        dict(rule=False, hold=1, close=1, full=False, days=0, self=False),
        dict(rule=False, hold=0, close=0, full=False, days=0, self=False),
    ]
    for lv, L in enumerate(levels):
        body = list(fixed_head)
        if lv:
            body[0] += Y + " 약식" + RST
        body += core_blk + [sep] + money
        if L["rule"]:
            body += rule
        body += [sep] + (hold_blk(L["hold"]) if L["hold"] else hold_blk(0)[:1])
        body += [sep] + (close_blk(L["close"]) if L["close"] else close_blk(0)[:1])
        body += [sep] + perf_blk(L["full"]) + day_blk(L["days"]) + [sep] + self_blk(L["self"])
        body += ["1=요약 2=종목/퍼널 q=종료", C_ + FILE[:45] + RST]
        if len(body) <= height - 1:
            return "\n".join(body)
    return "\n".join(body[:height - 2] + [f"… {len(body) - height + 2}줄 숨김"])


# ───────────────────── 실시간 가상매매 ─────────────────────
class Live:
    def __init__(self, args):
        self.args = args
        self.P = dict(CFG)
        self.eng = Engine(self.P, shadow=True)
        self.start = int(time.time() * 1000)
        self.btc = None
        self.next_scan = 0
        self.status = "시작"
        self.page = 1
        self.stop = False
        self.syms = []
        self.ind = {}
        self.funding = {}
        self.last_fund_ts = 0
        self.f_trades = os.path.join(BASE, f"{TAG}_trades.csv")
        self.f_shadow = os.path.join(BASE, f"{TAG}_shadow.csv")
        self.f_state = os.path.join(BASE, f"{TAG}_state.json")
        self.f_daily = os.path.join(BASE, f"{TAG}_DailyPerf.csv")
        self.f_stop = os.path.join(BASE, f"{TAG}.stop")
        self.f_lock = os.path.join(BASE, f"{TAG}.lock")
        self.lock = threading.Lock()
        self.pending_back = []
        self.last_daily = 0
        self.load()

    # 상태 저장/복구 (재시작해도 통계·보유·쿨다운 이어짐)
    def load(self):
        if os.path.exists(self.f_trades):
            with open(self.f_trades, encoding="utf-8-sig") as f:
                for r in csv.DictReader(f):
                    for k, v in r.items():
                        try:
                            r[k] = float(v) if k not in ("day", "sym", "side", "setup", "why_in", "why_out", "t_in",
                                                         "t_out", "btc", "verdict", "back60") else v
                        except ValueError:
                            pass
                    self.eng.trades.append(r)
            if self.eng.trades:
                self.eng.bal = float(self.eng.trades[-1].get("bal", CFG["BALANCE"]))
        if os.path.exists(self.f_state):
            try:
                s = json.load(open(self.f_state, encoding="utf-8"))
                for d in s.get("pos", []):
                    p = Pos.__new__(Pos)
                    p.__dict__.update(d)
                    p.P = self.P
                    self.eng.pos[p.sym] = p
                self.eng.cool = s.get("cool", {})
                self.eng.last_side = {1: s.get("ls", [0, 0])[0], -1: s.get("ls", [0, 0])[1]}
                for k, v in s.get("daysl", {}).items():
                    sym, d = k.split("|")
                    self.eng.day_sl[(sym, d)] = v
            except Exception as e:
                print("상태 복구 실패:", e)

    def save(self):
        pos = []
        for p in self.eng.pos.values():
            d = {k: v for k, v in p.__dict__.items() if k != "P"}
            pos.append(d)
        s = dict(pos=pos, cool=self.eng.cool, ls=[self.eng.last_side[1], self.eng.last_side[-1]],
                 daysl={f"{a}|{b}": v for (a, b), v in self.eng.day_sl.items()})
        tmp = self.f_state + ".tmp"
        json.dump(s, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, default=float)
        os.replace(tmp, self.f_state)

    def append_trade(self, t, path):
        new = not os.path.exists(path)
        with open(path, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=list(t.keys()))
            if new:
                w.writeheader()
            w.writerow({k: (f"{v:.6g}" if isinstance(v, float) else v) for k, v in t.items()})

    def daily_csv(self):
        tr = self.eng.trades
        rows = []
        for d in sorted({t["day"] for t in tr}, reverse=True):
            dtr = [t for t in tr if t["day"] == d]
            groups = [("전체", "전체", dtr), ("방향", "LONG", [t for t in dtr if t["side"] == "LONG"]),
                      ("방향", "SHORT", [t for t in dtr if t["side"] == "SHORT"]),
                      ("정/리버스", "정방향", dtr), ("정/리버스", "리버스", [])]
            groups += [("전략", SETUP_NAME[k], [t for t in dtr if t["setup"] == k]) for k in "AB"]
            groups += [("종목", s, [t for t in dtr if t["sym"] == s]) for s in sorted({t["sym"] for t in dtr})]
            for g, item, sub in groups:
                s = stats(sub)
                rows.append({"날짜": d, "구분": g, "항목": item, "청산건수": s["n"], "EV%(증거금)": f2(s["ev"]),
                             "EV%(가격)": f2(s["ev"] / self.P["LEVERAGE"] if s["ev"] is not None else None),
                             "EV_R": f2(s["evR"]), "RR": f2(s["rr"]), "승률%": f2(s["win"]), "본전승률%": f2(s["be"]),
                             "PF": f2(s["pf"]), "실현순손익USDT": f2(s["pnl"]), "최저ROI%": f2(s["worst"]),
                             "판정": judge(s).replace(G, "").replace(R_, "").replace(Y, "").replace(RST, "") if s["n"] else "N/A"})
        if rows and not save_csv(self.f_daily, rows):
            self.status = Y + "날짜별CSV 저장실패(엑셀 닫기)" + RST

    def close_pos(self, sym, px, reason, ts):
        t = self.eng.do_close(sym, px, reason, ts)
        t["back60"] = ""
        self.append_trade(t, self.f_trades)
        self.pending_back.append(t)
        self.save()

    def check_back60(self, marks, now):
        keep, done = [], False
        for t in self.pending_back:
            if not t["why_out"].startswith("구조손절"):
                continue
            px = marks.get(t["sym"])
            if px and ((t["side"] == "LONG" and px >= t["entry"]) or (t["side"] == "SHORT" and px <= t["entry"])):
                t["back60"], done = "Y", True
            elif now - t["ts_out"] > 3600e3:
                t["back60"], done = "N", True
            else:
                keep.append(t)
        self.pending_back = keep
        if done:                                   # 손절 후 60분 회복 여부를 CSV에 반영
            save_csv(self.f_trades, self.eng.trades)

    def scan(self):
        """봉 마감 직후: 종목 갱신 -> 캔들 -> 보유 봉처리 -> 신호 -> 진입"""
        now = int(time.time() * 1000)
        if not self.syms or kst(now).hour % 4 == 0:
            s = top_symbols(self.P["UNIVERSE"])
            if s:
                self.syms = s
        cands = []
        btc = None
        for k, sym in enumerate(self.syms):
            if self.stop:
                return
            self.status = f"스캔 {k + 1}/{len(self.syms)}"
            rows = api_get("/fapi/v1/klines", dict(symbol=sym, interval=TF, limit=self.P["KLINE_LIMIT"]))
            time.sleep(0.12)
            if not rows or len(rows) < 260:
                continue
            df = kl_df(rows[:-1])          # 마지막 = 진행 중 봉 제외
            a = indicators(df)
            i = len(a["t"]) - 1
            with self.lock:
                if sym == "BTCUSDT":
                    btc = btc_state(a, i)
                    self.btc = btc
                p = self.eng.pos.get(sym)
                # 진입한 봉 마감 이후의 봉만, 같은 봉은 한 번만 처리 (시간손절 봉 수 정확히)
                if p and int(a["t"][i]) >= p.ts // BAR_MS * BAR_MS and int(a["t"][i]) > getattr(p, "last_bar", 0):
                    p.last_bar = int(a["t"][i])
                    r = p.on_bar(a["h"][i], a["l"][i], a["c"][i], a["atr"][i])
                    if r:
                        self.close_pos(sym, r[0], r[1], now)
                self.eng.shadow_bar(sym, a["h"][i], a["l"][i], a["c"][i], a["atr"][i], now)
            for s in scan_at(a, i):
                cands.append((sym, s))
        with self.lock:
            for t in self.eng.shadow_done:
                self.append_trade(t, self.f_shadow)
            self.eng.shadow_done = []
            if len(self.eng.shadow) > 80:
                self.eng.shadow = self.eng.shadow[-80:]
            opened = self.eng.on_signals(now, cands, btc or self.btc)
            if opened:
                self.save()
        self.status = f"스캔완료 신호{len(cands)} 진입{len(opened)}"

    def funding_tick(self, prem, now):
        """실제 펀딩률로 00/08/16 UTC 정산 (롱은 +펀딩 지불, 숏은 수취)"""
        slot = now // (8 * 3600e3)
        if self.last_fund_ts and slot != self.last_fund_ts:
            for p in self.eng.pos.values():
                fr = prem.get(p.sym, (0, 0))[1]
                p.fund += p.side * fr * p.qty * p.cur
        self.last_fund_ts = slot

    def tick(self):
        """데이터 루프 한 바퀴: STOP 파일 -> 봉 마감 스캔 -> 마크가격 손절/익절 -> 날짜별 CSV"""
        now = int(time.time() * 1000)
        if os.path.exists(self.f_stop):
            self.status = "STOP 파일 감지 → 저장 후 종료"
            self.stop = True
            return
        nxt = (now // BAR_MS + 1) * BAR_MS + 40_000      # 봉 마감 + 40초 (다른 봇과 엇갈리게)
        if self.next_scan == 0:
            self.next_scan = nxt
        elif now >= self.next_scan:
            self.scan()
            self.next_scan = (int(time.time() * 1000) // BAR_MS + 1) * BAR_MS + 40_000
        prem = api_get("/fapi/v1/premiumIndex")
        if prem:
            marks = {x["symbol"]: float(x["markPrice"]) for x in prem}
            pr = {x["symbol"]: (float(x["markPrice"]), float(x.get("lastFundingRate", 0) or 0)) for x in prem}
            with self.lock:
                self.funding_tick(pr, now)
                for sym in list(self.eng.pos):
                    if sym in marks:
                        r = self.eng.pos[sym].on_mark(marks[sym], now)
                        if r:
                            self.close_pos(sym, r[0], r[1], now)
                self.check_back60(marks, now)
        if now - self.last_daily > 600e3:
            self.daily_csv()
            self.last_daily = now

    def data_loop(self):
        while not self.stop:
            try:
                self.tick()
            except Exception as e:                  # 네트워크 오류 등으로 봇이 죽지 않게
                self.status = R_ + f"오류: {str(e)[:30]}" + RST
            for _ in range(10):
                if self.stop:
                    break
                time.sleep(1)
        with self.lock:
            self.save()
            self.daily_csv()

    def key_loop(self):
        try:
            import msvcrt
            while not self.stop:
                if msvcrt.kbhit():
                    k = msvcrt.getwch().lower()
                    if k == "q":
                        self.stop = True
                    elif k in "12":
                        self.page = int(k)
                time.sleep(0.1)
        except ImportError:
            while not self.stop:
                k = sys.stdin.readline().strip().lower()
                if k == "q":
                    self.stop = True
                elif k in ("1", "2"):
                    self.page = int(k)

    def run(self):
        os.system("")
        if os.name == "nt":
            os.system("mode con cols=58 lines=50")
            os.system("title " + FILE)
        if os.path.exists(self.f_stop):
            os.remove(self.f_stop)
        if os.path.exists(self.f_lock):
            try:
                pid = int(open(self.f_lock).read())
                if pid != os.getpid() and time.time() - os.path.getmtime(self.f_lock) < 60:
                    print("이미 실행 중입니다 (lock). 종료합니다.")
                    return
            except Exception:
                pass
        threading.Thread(target=self.data_loop, daemon=True).start()
        threading.Thread(target=self.key_loop, daemon=True).start()
        while not self.stop:
            open(self.f_lock, "w").write(str(os.getpid()))
            try:
                h = os.get_terminal_size().lines
            except OSError:
                h = 45
            with self.lock:
                scr = render(self.eng, int(time.time() * 1000), h, self.status, self.btc, self.next_scan,
                             self.start, self.page)
            sys.stdout.write("\033[H\033[J" + scr)
            sys.stdout.flush()
            time.sleep(2)
        time.sleep(1.5)
        try:
            os.remove(self.f_lock)
        except OSError:
            pass
        print("\n저장 완료. 종료합니다.", FILE)


def run_replay(args):
    os.system("")
    data, t0, t1 = load_data(args.days, cache_dir=args.cache)
    ind, sigs = precompute(data)
    eng = backtest(ind, sigs, CFG, t0, t1)
    # 마지막 보유 현재가 갱신
    for sym, p in eng.pos.items():
        p.cur = ind[sym]["c"][-1]
    b = ind["BTCUSDT"]
    for h in (60, 45, 35):
        scr = render(eng, t1, h, "리플레이", btc_state(b, len(b["t"]) - 1), t1 + 300e3, t0)
        n = scr.count("\n") + 1
        print(f"\n===== 창 높이 {h}줄 → 출력 {n}줄 {'OK' if n < h else '넘침!'} =====")
        print(scr)
    r2 = render(eng, t1, 45, "리플레이", None, t1, t0, page=2)
    print("\n===== 2페이지 =====")
    print(r2)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="확인 실행 (백테스트)")
    ap.add_argument("--run", action="store_true", help="가상매매 실행")
    ap.add_argument("--replay", action="store_true", help="화면 확인")
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--cache", default=None)
    a = ap.parse_args()
    if a.check:
        run_check(a)
    elif a.replay:
        run_replay(a)
    else:
        Live(a).run()
