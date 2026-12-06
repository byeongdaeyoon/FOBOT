"""21 사용량·비용 계기판 (지시서 3-2 21, 6-5).

기록\\MMDD_사용량.json: 목적형 작업 수, 두뇌 호출 수, 막힘, 차단, 격리
"""
from __future__ import annotations

import json
import threading

from . import config, paths

_LOCK = threading.Lock()
KEYS = ["목적형작업", "두뇌호출", "빠른길", "막힘", "차단", "격리", "가림"]


def _path():
    return paths.log_dir() / f"{paths.mmdd()}_사용량.json"


def today() -> dict:
    p = _path()
    data = {k: 0 for k in KEYS}
    if p.exists():
        try:
            data.update(json.loads(p.read_text(encoding="utf-8")))
        except ValueError:
            pass
    return data


def add(key: str, n: int = 1) -> dict:
    with _LOCK:
        d = today()
        d[key] = d.get(key, 0) + n
        p = _path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return d


def call_state(limits: dict | None = None) -> str:
    """'ok' / 'warn'(80% 이상) / 'limit'(다 씀) — 하루 두뇌 호출 기준."""
    limits = limits or config.load("한도.json")
    cap = int(limits["하루_두뇌호출"])
    used = today()["두뇌호출"]
    if used >= cap:
        return "limit"
    if used >= cap * float(limits["경고_비율"]):
        return "warn"
    return "ok"


def task_state(limits: dict | None = None) -> str:
    limits = limits or config.load("한도.json")
    return "limit" if today()["목적형작업"] >= int(limits["하루_목적형작업"]) else "ok"


def summary(limits: dict | None = None) -> str:
    limits = limits or config.load("한도.json")
    d = today()
    st = call_state(limits)
    icon = {"ok": "🟢", "warn": "🟡", "limit": "🔴"}[st]
    return (f"{icon} 오늘 작업 {d['목적형작업']}/{limits['하루_목적형작업']} · "
            f"두뇌 호출 {d['두뇌호출']}/{limits['하루_두뇌호출']} · 빠른 길 {d['빠른길']} · "
            f"막힘 {d['막힘']} · 차단 {d['차단']} · 격리 {d['격리']}")
