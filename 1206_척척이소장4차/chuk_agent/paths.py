"""폴더 지도 (지시서 2-1). 모든 쓰기는 C:\\AI팀 안에서만."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

DATA_SUBDIRS = [
    "프로젝트", "미션", "봇성적", "계획", "웹", "스킬",
    "기억", os.path.join("기억", "일일"),
    "설정", os.path.join("설정", "이력"), "기록",
]
TEAM_SUBDIRS = [
    "지시서", os.path.join("지시서", "대기"), os.path.join("지시서", "진행"),
    os.path.join("지시서", "완료"), "보고서", "작업결과",
]


def base() -> Path:
    """AI팀 폴더. 시험 때는 환경변수 CHUK_BASE로 바꿀 수 있다."""
    return Path(os.environ.get("CHUK_BASE", r"C:\AI팀"))


def home() -> Path:
    return base() / "척척이소장"


def settings_dir() -> Path:
    return home() / "설정"


def log_dir() -> Path:
    return home() / "기록"


def projects_dir() -> Path:
    return home() / "프로젝트"


def project_dir(name: str) -> Path:
    safe = "".join(c for c in name if c not in '<>:"/\\|?*').strip() or "기본"
    return projects_dir() / safe


def mmdd(dt: datetime | None = None) -> str:
    return (dt or datetime.now()).strftime("%m%d")


def ensure_folders() -> None:
    """없는 폴더만 만든다. 기존 파일(CLAUDE.md, 팀규칙, bat)은 건드리지 않는다."""
    for d in TEAM_SUBDIRS:
        (base() / d).mkdir(parents=True, exist_ok=True)
    for d in DATA_SUBDIRS:
        (home() / d).mkdir(parents=True, exist_ok=True)
