"""Claude Code PreToolUse 훅 — 두뇌(Claude Code) 안에서 도구를 쓰기 직전에 guard 검사.

Claude Code 가 표준입력으로 {"tool_name": ..., "tool_input": {...}, "cwd": ...} 를 준다.
막을 때는 종료 코드 2 + 이유(stderr) → Claude Code 가 그 도구를 실행하지 않는다.
환경변수: CHUK_BASE (AI팀 폴더), CHUK_TASK (작업 ID)
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chuk_agent import guard  # noqa: E402

READ_TOOLS = {"Read", "Glob", "Grep", "NotebookRead", "LS"}
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
WEB_TOOLS = {"WebSearch", "WebFetch"}
BASH_BLOCK = re.compile(
    r"(?i)(^|[\s;&|])(rm|del|erase|rmdir|rd|format|shutdown|reg|curl|wget|Remove-Item|Invoke-WebRequest|"
    r"git\s+push|scp|ftp|net\s+user|cipher|takeown|icacls)\b")
WIN_PATH = re.compile(r"[A-Za-z]:\\[^\s\"'<>|]*")


def decide(event: dict, policy: guard.PathPolicy | None = None) -> tuple[bool, str]:
    policy = policy or guard.PathPolicy()
    name = event.get("tool_name", "")
    inp = event.get("tool_input") or {}
    cwd = event.get("cwd") or os.getcwd()

    def full(p: str) -> str:
        return p if os.path.isabs(p) else os.path.join(cwd, p)

    if name in READ_TOOLS:
        p = inp.get("file_path") or inp.get("path") or inp.get("notebook_path") or cwd
        return policy.check_read(full(p))
    if name in WRITE_TOOLS:
        p = inp.get("file_path") or inp.get("notebook_path") or ""
        return policy.check_write(full(p)) if p else (False, "쓰기 경로 없음")
    if name in WEB_TOOLS:
        return True, "웹 읽기 허용 (결과는 참고자료로만)"
    if name == "Bash":
        cmd = inp.get("command", "")
        if BASH_BLOCK.search(cmd):
            return False, "위험 명령(삭제·전송·시스템 변경)은 쓸 수 없음"
        for p in WIN_PATH.findall(cmd):
            ok, why = policy.check_read(p)
            if not ok:
                return False, f"허용 밖 경로 {p}: {why}"
        return True, "명령 허용"
    if name.startswith("mcp__chuk"):
        return True, "척척이소장 도구"
    if name in {"TodoWrite", "Task", "Agent", "ToolSearch"}:
        return True, "내부 도구"
    return False, f"등록 안 된 도구 '{name}' (fail closed)"


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        print("훅 입력을 읽지 못함", file=sys.stderr)
        return 2
    ok, why = decide(event)
    if not ok:
        guard.audit(작업ID=os.environ.get("CHUK_TASK", ""), 도구=event.get("tool_name", ""),
                    결과="차단", 차단사유=why, 메모="Claude Code 훅")
        print(f"척척이소장 보안 규칙으로 차단: {why}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
