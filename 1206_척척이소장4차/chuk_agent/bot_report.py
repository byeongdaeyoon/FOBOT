"""2차 "봇 성적 알려 줘" — 선물봇 CSV를 파이썬만으로 읽어 핵심3(EV%·RR·승률) 계산 (AI 호출 0회).

지시서: 1205_척척이소장_2차_봇성적_지시서.md (4차 v3 경로 규칙 적용)
- 읽기만: C:\\Auto_선물봇진화\\csv\\ 아래 (빠른명령.json 의 '봇성적_csv폴더'로 바꿀 수 있음)
- 쓰기: C:\\AI팀\\척척이소장\\봇성적\\MMDD_HHMM_척척이소장_봇성적.md, MMDD_척척이소장_날짜별성적.csv
- 계산 기준은 *_rr.csv (거래 한 건씩). 날짜별성과.csv 는 실거래 실현순손익 읽기용
- 봇 전체 합계에서는 진입시각+심볼+방향이 같은 거래를 1건으로 (트랙 중복 제거)
- 깨진 파일은 건너뛰고 "읽기 실패: 파일명"
- 2차 지시서 바로잡기 반영: ② 익절 부적정 = RR < 1.5
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from . import config, paths

DEFAULT_CSV_DIR = r"C:\Auto_선물봇진화\csv"
RECENT_DAYS = 7
MIN_SAMPLE = 30

COLS = {
    "roi": ["roi%", "roi(%)", "roi", "수익률", "손익%", "pnl%"],
    "track": ["트랙", "변형", "track", "variant", "전략", "strategy", "봇"],
    "symbol": ["심볼", "symbol", "종목", "코인", "ticker"],
    "side": ["방향", "side", "direction", "포지션", "position"],
    "entry": ["진입시각", "진입시간", "entry_time", "entrytime", "open_time", "진입"],
    "date": ["청산시각", "청산시간", "exit_time", "close_time", "날짜", "date", "시각", "time"],
    "reason": ["사유", "청산사유", "reason", "exit_reason"],
    "maxroi": ["최고roi", "최고roi%", "max_roi", "maxroi", "mfe"],
}


def _find_col(header: list[str], kind: str) -> str | None:
    low = {h: re.sub(r"\s", "", h.lower()) for h in header}
    for want in COLS[kind]:
        for h, l in low.items():
            if l == want:
                return h
    for want in COLS[kind]:
        for h, l in low.items():
            if want in l:
                return h
    return None


def _num(v) -> float | None:
    try:
        return float(str(v).replace("%", "").replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _date(v) -> datetime | None:
    """청산 시각 글 → 날짜. 여러 모양을 받는다 (못 읽으면 None → 기간 계산에서 따로 셈)."""
    s = str(v or "").strip()
    if not s:
        return None
    if re.fullmatch(r"\d{10}(\.\d+)?|\d{13}", s):  # 유닉스 시각 (초·밀리초)
        try:
            ts = float(s) / (1000 if len(s) == 13 else 1)
            return datetime.fromtimestamp(ts)
        except (OverflowError, OSError, ValueError):
            return None
    y = datetime.now().year
    t = re.sub(r"[./]", "-", s.replace("T", " "))  # 2026.12.06 · 2026/12/06 · ISO → 2026-12-06
    t = re.sub(r"(\d)(오전|오후|AM|PM|am|pm)", r"\1 \2", t)
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.match(r"(\d{1,2})-(\d{1,2})(\s|$)", t)  # 12-06 20:56 (연도 없음)
    if m:
        try:
            d = datetime(y, int(m.group(1)), int(m.group(2)))
            return d if d <= datetime.now() + timedelta(days=1) else datetime(y - 1, d.month, d.day)
        except ValueError:
            return None
    m = re.match(r"(\d{4})(\d{2})(\d{2})", t)  # 20261206
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    if re.fullmatch(r"\d{4}", s):  # MMDD
        try:
            return datetime.strptime(f"{y}{s}", "%Y%m%d")
        except ValueError:
            return None
    return None


def _read_csv(path: Path) -> list[dict]:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError("글자 인코딩을 읽지 못함")
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        raise ValueError("빈 파일")
    return rows


def stats(rois: list[float]) -> dict:
    n = len(rois)
    wins = [r for r in rois if r > 0]
    losses = [r for r in rois if r <= 0]
    avg_w = sum(wins) / len(wins) if wins else None
    avg_l = abs(sum(losses) / len(losses)) if losses else None
    rr = (avg_w / avg_l) if (avg_w and avg_l) else None
    pf = (sum(wins) / abs(sum(losses))) if (wins and losses and sum(losses) != 0) else None
    return {
        "청산": n,
        "승률": (len(wins) / n * 100) if n else None,
        "RR": rr,
        "EV": (sum(rois) / n) if n else None,
        "PF": pf,
        "평균이익": avg_w,
        "평균손실": avg_l,
        "최대손실": abs(min(losses)) if losses else None,
        "본전승률": (100 / (1 + rr)) if rr else None,
    }


def judge(s: dict) -> str:
    if s["청산"] < MIN_SAMPLE:
        return "🟡 보류"
    ok = [(s["EV"] or 0) > 0, (s["RR"] or 0) >= 1.5, (s["승률"] or 0) >= 50]
    if (s["EV"] or 0) >= 1.0 and (s["RR"] or 0) >= 2.0 and (s["PF"] or 0) >= 1.5:
        return "⭐ 우수"
    return "🟢 합격" if all(ok) else "🔴 미달"


def fmt(v, suffix="") -> str:
    return "N/A" if v is None else f"{v:+.2f}{suffix}" if suffix == "%" else f"{v:.2f}{suffix}"


def checklist(trades: list[dict], s: dict) -> dict:
    out = {}
    losers = [t for t in trades if t["roi"] <= 0]
    with_max = [t for t in losers if t.get("maxroi") is not None]
    if with_max:
        early = sum(1 for t in with_max if t["maxroi"] < 15)
        out["①진입"] = "부적정" if early >= len(with_max) / 2 else "적정"
    else:
        out["①진입"] = "N/A"
    out["②익절"] = "N/A" if s["RR"] is None else ("부적정" if s["RR"] < 1.5 else "적정")
    if s["최대손실"] is None or s["평균이익"] is None:
        out["③손절"] = "N/A"
    else:
        out["③손절"] = "부적정" if s["최대손실"] > s["평균이익"] * 1.5 else "적정"
    return out


def one_line(chk: dict, s: dict) -> str:
    if chk.get("③손절") == "부적정":
        return f"손절 폭을 평균 이익 이하로 줄이기 (현재 최대 손실 -{s['최대손실']:.2f}% vs 평균 이익 +{s['평균이익']:.2f}%)"
    if chk.get("①진입") == "부적정":
        return "진입 직후 역행 감소 — 반전 확인 후 진입"
    if chk.get("②익절") == "부적정":
        return "익절을 더 길게 — 트레일링 시작점 늦추기"
    return f"현재 구조 유지, 표본({MIN_SAMPLE}건) 쌓기"


def run(period: str = "오늘", csv_dir: str | None = None, policy=None, save: bool = True) -> dict:
    """period: 오늘 / 1주 / 전체"""
    fast = config.load("빠른명령.json")
    folder = Path(csv_dir or fast.get("봇성적_csv폴더", {}).get("명령") or DEFAULT_CSV_DIR)
    if policy is not None:
        ok, why = policy.check_read(folder)
        if not ok:
            return {"ok": False, "text": f"봇 csv 폴더 읽기 차단: {why}", "blocked": why}
    if not folder.exists():
        return {"ok": False, "text": f"설정 필요: 봇 csv 폴더가 없음 → {folder} (빠른명령.json 의 '봇성적_csv폴더')"}

    now = datetime.now()
    recent = now - timedelta(days=RECENT_DAYS)
    today0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    since = {"오늘": today0, "1주": today0 - timedelta(days=6)}.get(period)  # 1주 = 오늘 포함 7일
    fails, bots = [], defaultdict(list)
    real_rows, open_pos = [], []
    cnt = {"rr": 0, "날짜별": 0, "보유": 0, "오래됨": 0}
    nodate = defaultdict(int)   # 봇별: 날짜를 못 읽어 기간(오늘·1주)에서 뺀 거래 수
    nodate_ex = {}              # 봇별: 못 읽은 열 이름·값 예시 (고치기용)
    by_sub = defaultdict(int)  # 하위 폴더(업리치·피보 등)별 rr.csv 수

    for f in sorted(folder.rglob("*")):
        if not f.is_file():
            continue
        name = f.name
        kind = ("rr" if name.endswith("_rr.csv") else "날짜별" if name.endswith("_날짜별성과.csv")
                else "보유" if name.endswith("_rr_open.json") else "")
        if not kind:
            continue
        if datetime.fromtimestamp(f.stat().st_mtime) < recent:
            cnt["오래됨"] += 1
            continue
        cnt[kind] += 1
        if kind == "rr":
            rel = f.parent.relative_to(folder)
            by_sub[str(rel) if str(rel) != "." else "(csv 바로 아래)"] += 1
        try:
            if name.endswith("_rr.csv"):
                rows = _read_csv(f)
                h = list(rows[0].keys())
                c = {k: _find_col(h, k) for k in COLS}
                if not c["roi"]:
                    raise ValueError("ROI 열 없음")
                bot = name[:-len("_rr.csv")]
                for r in rows:
                    roi = _num(r.get(c["roi"]))
                    if roi is None:
                        continue
                    d = _date(r.get(c["date"])) if c["date"] else None
                    if since and d is None:  # 날짜를 모르면 오늘·1주에 넣지 않는다 (전체와 똑같아지는 것 방지)
                        nodate[bot] += 1
                        nodate_ex.setdefault(bot, f"열 '{c['date']}' 값 '{r.get(c['date'], '')}'" if c["date"]
                                             else f"청산시각 열 없음 (열: {', '.join(h[:12])})")
                        continue
                    if since and d < since:
                        continue
                    bots[bot].append({
                        "roi": roi,
                        "track": (r.get(c["track"]) or "-").strip() if c["track"] else "-",
                        "symbol": (r.get(c["symbol"]) or "").strip() if c["symbol"] else "",
                        "side": (r.get(c["side"]) or "").strip() if c["side"] else "",
                        "entry": (r.get(c["entry"]) or "").strip() if c["entry"] else "",
                        "date": r.get(c["date"], "") if c["date"] else "",
                        "reason": (r.get(c["reason"]) or "-").strip() if c["reason"] else "-",
                        "maxroi": _num(r.get(c["maxroi"])) if c["maxroi"] else None,
                    })
            elif name.endswith("_날짜별성과.csv"):
                for r in _read_csv(f):
                    v = None
                    for k in r:
                        if "실현순손익" in k:
                            v = _num(r[k])
                    if v is not None:
                        real_rows.append((name, r, v))
            elif name.endswith("_rr_open.json"):
                data = json.loads(f.read_text(encoding="utf-8"))
                for p in data.get("pos", []):
                    if len(p) >= 4 and _num(p[3]) is not None:
                        open_pos.append((str(p[0]), str(p[1]), str(p[2]), _num(p[3])))
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as e:
            fails.append(f"{name} ({e})")

    # ── 계산 ──
    summary_rows, track_rows, loss_src = [], [], defaultdict(float)
    hidden = 0
    for bot, trades in sorted(bots.items()):
        seen, uniq = set(), []
        for t in trades:
            key = (t["entry"], t["symbol"], t["side"]) if t["entry"] else (t["date"], t["symbol"], t["side"], t["roi"])
            if key in seen:
                continue
            seen.add(key)
            uniq.append(t)
        s = stats([t["roi"] for t in uniq])
        if s["청산"] == 0:
            hidden += 1
            continue
        chk = checklist(uniq, s)
        summary_rows.append((bot, s, judge(s), chk, one_line(chk, s)))
        by_track = defaultdict(list)
        for t in trades:
            by_track[t["track"]].append(t)
            if t["roi"] <= 0:
                loss_src[t["reason"]] += t["roi"]
        for tr, ts in sorted(by_track.items()):
            st = stats([t["roi"] for t in ts])
            track_rows.append((bot, tr, st, judge(st)))

    best = max((r for r in track_rows if r[2]["청산"] >= 2 and r[2]["EV"] is not None),
               key=lambda r: r[2]["EV"], default=None)
    stamp = now.strftime("%H:%M")
    old = f", 오래된 파일 {cnt['오래됨']}개 건너뜀" if cnt["오래됨"] else ""
    src = [f"[읽은 폴더] {folder}",
           f"  rr.csv {cnt['rr']}개 · 날짜별성과 {cnt['날짜별']}개 · 보유 {cnt['보유']}개 (최근 {RECENT_DAYS}일 안에 바뀐 파일{old})"]
    if by_sub:
        src.append("  폴더별 rr.csv: " + ", ".join(f"{k} {v}개" for k, v in sorted(by_sub.items())))
    if nodate:
        src.append(f"  ⚠️ 날짜를 못 읽어 '{period}'에서 뺀 거래: "
                   + ", ".join(f"{b} {n}건 ({nodate_ex.get(b, '')})" for b, n in sorted(nodate.items())))
    if cnt["rr"] == 0:
        src.append("  ⚠️ rr.csv 를 하나도 못 찾았어요 — 선물봇이 켜져 있는지, 폴더가 맞는지 확인해 주세요"
                   " (설정\\빠른명령.json 의 봇성적_csv폴더)")
    L = [f"==== {paths.mmdd()}_척척이소장 봇 성적 ====  (조회 {stamp}, 기준: {period})", *src, "",
         "[3대 핵심 성과지표]  봇 | 청산 | EV% | RR | 승률 | 판정"]
    for bot, s, j, _, _ in summary_rows:
        L.append(f"  {bot} | {s['청산']} | {fmt(s['EV'], '%')} | {fmt(s['RR'])} | {fmt(s['승률'])}% | {j}")
    if not summary_rows:
        L.append("  (기간 안 청산 거래 없음)")
    if hidden:
        L.append(f"  숨김 {hidden}개 (청산 0건)")
    if real_rows:
        tot = sum(v for _, _, v in real_rows)
        L += ["", f"[실거래] 날짜별성과 실현순손익 합계: {tot:+.2f} USDT ({len(real_rows)}일) — 대시보드가 늦게 갱신될 수 있어 성적은 rr.csv 기준"]
    if open_pos:
        srt = sorted(open_pos, key=lambda p: p[3], reverse=True)
        L += ["", "[보유 중] 미실현 상위 3개: " + ", ".join(f"🟢{p[1]} {p[2]} {p[3]:+.2f}%" for p in srt[:3]),
              "          하위 3개: " + ", ".join(f"🔴{p[1]} {p[2]} {p[3]:+.2f}%" for p in srt[-3:][::-1])]
    if summary_rows:
        L += ["", "[3대 핵심 개선 체크리스트]"]
        for bot, s, _, chk, line in summary_rows:
            L.append(f"  {bot}: " + " · ".join(f"{k} {v}" for k, v in chk.items()))
        L += ["", "[AI 자체 분석 및 개선 방향]"]
        for bot, s, _, _, line in summary_rows:
            L.append(f"  {bot}: {line}")
        if best:
            L.append(f"  잘된 점: {best[0]} / {best[1]} — {best[2]['청산']}건 EV {fmt(best[2]['EV'], '%')}")
    L += ["", f"==== {paths.mmdd()}_척척이소장 봇 성적 ===="]
    screen = "\n".join(L)

    files = []
    if save:
        out_dir = paths.home() / "봇성적"
        out_dir.mkdir(parents=True, exist_ok=True)
        md = [f"# {paths.mmdd()} 척척이소장 봇 성적 ({period}, {stamp})", "", "```", screen, "```", "",
              "## 트랙별 상세", "", "| 봇 | 트랙 | 청산 | EV% | RR | 승률 | PF | 본전승률 | 판정 |", "|---|---|---|---|---|---|---|---|---|"]
        for bot, tr, s, j in track_rows:
            md.append(f"| {bot} | {tr} | {s['청산']} | {fmt(s['EV'], '%')} | {fmt(s['RR'])} | {fmt(s['승률'])} | "
                      f"{fmt(s['PF'])} | {fmt(s['본전승률'])} | {j} |")
        if loss_src:
            md += ["", "## 손실원 (사유별 손실 합)", ""] + [f"- {k}: {v:.2f}%" for k, v in sorted(loss_src.items(), key=lambda x: x[1])]
        md += ["", "## 읽기 실패", ""] + ([f"- {x}" for x in fails] or ["- 없음"])
        p = out_dir / f"{paths.mmdd()}_{now:%H%M}_척척이소장_봇성적.md"
        p.write_text("\n".join(md) + "\n", encoding="utf-8")
        files.append(str(p))
        # 날짜별 핵심3: 하루 한 줄씩, 같은 날짜·봇이면 덮어쓰기
        daily = out_dir / "척척이소장_날짜별성적.csv"
        rows = []
        if daily.exists():
            with daily.open(encoding="utf-8-sig") as fh:
                rows = [r for r in csv.DictReader(fh) if r.get("날짜") != now.strftime("%Y-%m-%d")]
        for bot, s, j, _, _ in summary_rows:
            rows.append({"날짜": now.strftime("%Y-%m-%d"), "봇": bot, "청산": s["청산"], "EV%": fmt(s["EV"]),
                         "RR": fmt(s["RR"]), "승률": fmt(s["승률"]), "판정": j})
        with daily.open("w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=["날짜", "봇", "청산", "EV%", "RR", "승률", "판정"])
            w.writeheader()
            w.writerows(rows)
        files.append(str(daily))
    if fails:
        screen += "\n읽기 실패: " + ", ".join(fails)
    return {"ok": True, "text": screen, "files": files, "bots": {b: s for b, s, *_ in summary_rows}}
