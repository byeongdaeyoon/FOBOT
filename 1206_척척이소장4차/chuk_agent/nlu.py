"""02 자연어 접수 (지시서 3장 02).

① 등록 명령과 딱 맞으면 '빠른 길' (두뇌 호출 0)
② 아니면 목적형 작업으로 → 계획 엔진
복합 명령("봇 성적 보고 안 좋으면 개선안 PPT로")은 단어가 들어 있어도 빠른 길로 보내지 않는다.
"""
from __future__ import annotations

import json
import re

from . import config

FAST_COMMANDS: dict[str, list[str]] = {
    "봇성적": ["봇 성적", "봇성적", "성적 알려", "봇 결과", "오늘 봇"],
    "선물봇켜기": ["선물봇 켜", "봇 켜", "봇 시작"],
    "선물봇끄기": ["선물봇 꺼", "봇 꺼", "봇 정지"],
    "오늘할일": ["오늘 할 일", "할 일 정리", "할일", "할 일", "오늘 일정"],
    "쇼츠앱": ["쇼츠 만들", "쇼츠 켜", "편집 앱"],
}
FILLER = ["알려", "줘", "주세요", "해", "좀", "지금", "오늘", "정리", "보여", "부탁", "요", "봐", "어때", "줄래", "!", "?", ".", "~"]
MAX_LEFTOVER = 3


def _squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def route(text: str) -> tuple[str, str]:
    """('fast', 도구이름) 또는 ('goal', 원문)."""
    t = text.strip()
    if not t:
        return "goal", t
    aliases = config.load("별명.json")
    for alias, tool in aliases.items():
        if _squash(alias) == _squash(t):
            return "fast", tool
    sq = _squash(t)
    for tool, words in FAST_COMMANDS.items():
        for w in sorted(words, key=len, reverse=True):
            if _squash(w) in sq:
                rest = sq.replace(_squash(w), "", 1)
                for f in FILLER:
                    rest = rest.replace(f, "")
                if len(rest) <= MAX_LEFTOVER:
                    return "fast", tool
    return "goal", t


def learn_alias(text: str, tool: str) -> None:
    """해석이 맞았던 문장은 별명으로 저장 → 다음엔 빠른 길 (설정 변경이 아니라 별명 기록이라 허용)."""
    data = config.load("별명.json")
    data[text.strip()] = tool
    p = config._path("별명.json")
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
