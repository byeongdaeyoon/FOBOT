"""12 작업 중단·재개 (지시서 3장 12, 6-6).

작업마다 C:\\AI팀\\척척이소장\\프로젝트\\<프로젝트>\\작업\\<작업ID>\\상태.json
- 단계가 끝날 때마다 저장 (임시 파일에 쓰고 바꿔치기 → 저장 중 꺼져도 파일이 깨지지 않음)
- step = 다음에 할 단계 번호(0부터). 재개는 마지막 '완료' 단계 다음부터.
"""
from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from . import paths

UNFINISHED = {"승인대기", "진행", "중지", "한도대기"}
ALL_STATUS = {"계획중", "승인대기", "진행", "완료", "부분완료", "막힘", "한도대기", "중지", "버림", "거절"}


@dataclass
class Task:
    goal: str
    project: str = "기본"
    id: str = field(default_factory=lambda: f"{datetime.now():%m%d_%H%M%S}_{uuid.uuid4().hex[:4]}")
    status: str = "계획중"
    plan: dict = field(default_factory=dict)
    step: int = 0
    results: list = field(default_factory=list)
    session_id: str | None = None
    ai_calls: int = 0
    turns: int = 0
    enabled_tools: list = field(default_factory=list)
    elapsed_sec: float = 0.0
    wait_until: str | None = None
    step_retries: int = 0
    task_retries: int = 0
    stop_after_step: int | None = None
    reason: str = ""
    created: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    updated: str = ""

    # ── 위치 ──
    @property
    def dir(self) -> Path:
        return paths.project_dir(self.project) / "작업" / self.id

    @property
    def project_path(self) -> Path:
        return paths.project_dir(self.project)

    @property
    def steps(self) -> list:
        return self.plan.get("단계", [])

    # ── 저장 ──
    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.updated = datetime.now().isoformat(timespec="seconds")
        tmp = self.dir / "상태.json.tmp"
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.dir / "상태.json")

    @classmethod
    def load(cls, path: str | os.PathLike) -> "Task":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**known)


def all_tasks() -> list[Task]:
    out = []
    root = paths.projects_dir()
    if not root.exists():
        return out
    for f in root.glob("*/작업/*/상태.json"):
        try:
            out.append(Task.load(f))
        except (OSError, ValueError, TypeError):
            continue
    out.sort(key=lambda t: t.created)
    return out


def unfinished() -> list[Task]:
    """켤 때 보여 줄 '끝나지 않은 작업' (승인대기·진행·중지·한도대기)."""
    return [t for t in all_tasks() if t.status in UNFINISHED]
