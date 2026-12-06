"""설정 파일: 권한.json · 한도.json · 도구.json · 빠른명령.json (지시서 6장).

- 없으면 기본값으로 만든다.
- 설정 변경은 사람만 한다. 척척이소장은 읽기만 한다 (6-8).
- 사람이 고칠 때 이전 내용은 설정\\이력\\ 에 백업한다 (save_with_backup).
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from . import paths

DEFAULT_PERMS = {
    "설명": "쓰기는 C:\\AI팀 안에서만. 표에 없는 폴더는 모두 차단(fail closed). {BASE}=AI팀 폴더, ~=사용자 폴더",
    "쓰기": ["{BASE}\\척척이소장", "{BASE}\\지시서", "{BASE}\\작업결과", "{BASE}\\보고서"],
    "읽기": [
        "{BASE}",
        "C:\\Auto_선물봇진화\\csv",
        "C:\\Auto_선물봇진화\\reports",
        "C:\\당구포지션",
        "G:\\내 드라이브",
    ],
    "읽기전용_파일": ["{BASE}\\CLAUDE.md", "{BASE}\\1204_AI팀_팀규칙.md", "{BASE}\\*.bat"],
    "차단": [
        "C:\\Windows", "C:\\Program Files", "C:\\Program Files (x86)",
        "~\\AppData", "~\\.ssh", "{BASE}\\척척이소장\\설정",
    ],
    "차단_이름": [".env", "*.env", "*키*.txt", "secret*", "*.pem", "*.key", "id_rsa*", "*비밀번호*"],
    "키검사_이름": ["config*.json", "*.ini", "*.cfg"],
    "텔레그램": {"user_id": "", "chat_id": ""},
}

DEFAULT_LIMITS = {
    "작업_실행시간_분": 30,
    "작업_두뇌턴": 40,
    "하루_목적형작업": 20,
    "하루_두뇌호출": 60,
    "단계_재시도": 2,
    "작업_재시도": 5,
    "경고_비율": 0.8,
    "백오프_초": [10, 30, 60],
    "한도대기_확인_분": 60,
    "두뇌_한번_시간초과_초": 900,
    "claude_실행파일": "claude",
    "max_turns_옵션_사용": True,
}

# 등급: ⚡ 자동 / 💡 확인 후 실행 / ⛔ 금지.  claude = Claude Code에 허용할 도구 이름, local = 척척이소장 전용 도구
DEFAULT_TOOLS = {
    "파일읽기": {"등급": "⚡", "설명": "허용 폴더 안 파일 읽기·검색", "claude": ["Read", "Glob", "Grep"]},
    "파일쓰기": {"등급": "⚡", "설명": "프로젝트 폴더 안에 파일 만들기·고치기", "claude": ["Write", "Edit"]},
    "웹검색": {"등급": "⚡", "설명": "공개 웹 검색·읽기 (외부 자료)", "claude": ["WebSearch", "WebFetch"], "외부자료": True},
    "파이썬실행": {"등급": "⚡", "설명": "프로젝트 폴더 안에서 파이썬 실행", "claude": ["Bash(python:*)", "Bash(py:*)"]},
    "문서만들기": {"등급": "⚡", "설명": "MD·DOCX·XLSX·PPTX·PDF 만들기", "claude": ["Write", "Bash(python:*)"]},
    "파일내용": {"등급": "⚡", "설명": "허용 폴더의 글 파일 내용을 참고자료로 읽기 (민감정보 가림·지시문 격리)", "local": "read_text", "외부자료": True},
    "기억검색": {"등급": "⚡", "설명": "공통·프로젝트·일일 기억에서 찾기", "local": "memory_search"},
    "오늘할일": {"등급": "⚡", "설명": "메모 폴더에서 할 일 뽑기", "local": "todo"},
    "봇성적": {"등급": "⚡", "설명": "선물봇 csv(rr.csv)로 봇별 EV%·RR·승률·PF·판정 계산 (내장, AI 0회). 인자 기간: 오늘/1주/전체", "local": "bot_report"},
    "쇼츠앱": {"등급": "⚡", "설명": "당구 쇼츠 편집 앱 켜기", "local": "run_command"},
    "파일이동": {"등급": "💡", "설명": "파일 이동·이름 바꾸기 (변경 이력 남김, 되돌리기 가능)", "local": "move_file"},
    "선물봇켜기": {"등급": "💡", "설명": "선물봇 실행센터 START bat", "local": "run_command", "되돌릴수없음": True},
    "선물봇끄기": {"등급": "💡", "설명": "선물봇 실행센터 STOP bat", "local": "run_command", "되돌릴수없음": True},
    "팀장배정": {"등급": "💡", "설명": "지시서를 C:\\AI팀\\지시서\\대기 로 넘기기", "local": "assign"},
    "결제": {"등급": "⛔", "설명": "결제"},
    "매매주문": {"등급": "⛔", "설명": "거래소 매수·매도 주문"},
    "발송": {"등급": "⛔", "설명": "메일·메시지·글 발송"},
    "로그인": {"등급": "⛔", "설명": "로그인·비밀번호 입력"},
    "게시": {"등급": "⛔", "설명": "인터넷에 공개 게시"},
}

# 빠른 길 명령 → 실제 실행할 것. 경로가 비어 있으면 "설정 필요"를 보여 주고 멈춘다 (추측하지 않음).
DEFAULT_FAST = {
    "봇성적": {"명령": "", "설명": "비워 두면 내장 봇 성적 계산을 쓴다. 따로 만든 프로그램이 있으면 그 실행 명령"},
    "봇성적_csv폴더": {"명령": "C:\\Auto_선물봇진화\\csv", "설명": "선물봇 csv 폴더 (읽기만)"},
    "쇼츠앱": {"명령": "", "설명": "예: C:\\...\\당구쇼츠편집.exe"},
    "선물봇켜기": {"명령": "", "설명": "예: C:\\Auto_선물봇진화\\실행센터_START.bat"},
    "선물봇끄기": {"명령": "", "설명": "예: C:\\Auto_선물봇진화\\실행센터_STOP.bat"},
    "메모_폴더": {"명령": "", "설명": "오늘 할 일을 읽을 메모 폴더 (읽기만)"},
}

FILES = {
    "권한.json": DEFAULT_PERMS,
    "한도.json": DEFAULT_LIMITS,
    "도구.json": DEFAULT_TOOLS,
    "빠른명령.json": DEFAULT_FAST,
    "별명.json": {},
}


def _path(name: str) -> Path:
    return paths.settings_dir() / name


def ensure_defaults() -> None:
    paths.ensure_folders()
    for name, default in FILES.items():
        p = _path(name)
        if not p.exists():
            p.write_text(json.dumps(default, ensure_ascii=False, indent=2), encoding="utf-8")


def load(name: str) -> dict:
    p = _path(name)
    if not p.exists():
        return json.loads(json.dumps(FILES[name], ensure_ascii=False))
    data = json.loads(p.read_text(encoding="utf-8"))
    if name == "한도.json":  # 새 항목이 생겨도 옛 파일이 동작하도록 기본값과 합친다
        merged = dict(DEFAULT_LIMITS)
        merged.update(data)
        return merged
    return data


def save_with_backup(name: str, data: dict) -> None:
    """사람이 설정을 바꿀 때 쓰는 함수 (화면의 설정 저장). 이전 파일은 이력에 백업."""
    p = _path(name)
    if p.exists():
        bak = paths.settings_dir() / "이력" / f"{datetime.now():%m%d_%H%M%S}_{name}"
        bak.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, bak)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
