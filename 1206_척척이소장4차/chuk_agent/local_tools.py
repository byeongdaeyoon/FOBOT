"""척척이소장 전용 도구 (두뇌 없이 파이썬으로 실행, 토큰 0).

- read_text    : 허용 폴더 글 파일 → 민감정보 가림 + 지시문 격리 + <참고자료>로 감싸기
- memory_search: 기억 검색
- todo         : 메모 폴더에서 할 일 뽑기 (읽기만)
- run_command  : 빠른명령.json 에 연결된 bat/exe/py 실행 (경로 없으면 '설정 필요')
- move_file    : 파일 이동·이름 바꾸기 + 변경이력.json (G5) → undo_task 로 되돌리기
- assign       : 지시서를 C:\\AI팀\\지시서\\대기 로 복사
모든 도구: 결과 dict {'ok': bool, 'text': str, 'files': [...]}
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from . import config, guard, memory, paths

MAX_READ = 60_000


def _res(ok: bool, text: str, files=None, **kw) -> dict:
    d = {"ok": ok, "text": text, "files": files or []}
    d.update(kw)
    return d


def read_text(task, args: dict, policy: guard.PathPolicy) -> dict:
    p = args.get("경로") or args.get("path") or ""
    ok, why = policy.check_read(p)
    if not ok:
        return _res(False, f"읽기 차단: {why}", blocked=why)
    try:
        text = Path(p).read_text(encoding="utf-8", errors="replace")[:MAX_READ]
    except OSError as e:
        return _res(False, f"읽기 실패: {e}")
    wrapped, n_iso, n_sec = guard.wrap_external(text, str(p), task.dir / "격리" if task else None)
    return _res(True, wrapped, external=True, isolated=n_iso, masked=n_sec)


def memory_search(task, args: dict, policy) -> dict:
    q = args.get("검색어") or (task.goal if task else "")
    hits = memory.search(q, task.project if task else None)
    return _res(True, "\n".join(hits) or "찾은 기억 없음")


TODO_RE = re.compile(r"^\s*(?:- \[ \]|\* \[ \]|TODO[:\s]|할 ?일[:\s]|\d+[.)]\s)(.+)$")


def todo(task, args: dict, policy: guard.PathPolicy) -> dict:
    folder = config.load("빠른명령.json").get("메모_폴더", {}).get("명령", "")
    if not folder:
        return _res(False, "설정 필요: 빠른명령.json 의 메모_폴더 경로")
    ok, why = policy.check_read(folder)
    if not ok:
        return _res(False, f"메모 폴더 읽기 차단: {why}", blocked=why)
    items = []
    cutoff = datetime.now().timestamp() - 3 * 86400
    for f in sorted(Path(folder).glob("*")):
        if f.suffix.lower() not in (".md", ".txt") or f.stat().st_mtime < cutoff:
            continue
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = TODO_RE.match(line)
            if m:
                items.append(f"- [ ] {m.group(1).strip()}  ({f.name})")
    text = "\n".join(items) or "남은 할 일 없음"
    text, _ = guard.mask_secrets(text)
    return _res(True, f"오늘 할 일 {len(items)}개\n{text}")


def bot_report(task, args: dict, policy) -> dict:
    from . import bot_report as br
    return br.run(period=args.get("기간") or "오늘", policy=policy)


def available(tool: str, tools: dict) -> bool:
    """설정이 비어 있어 쓸 수 없는 실행 도구는 계획에 내놓지 않는다."""
    t = tools.get(tool, {})
    if t.get("local") != "run_command" or tool == "봇성적":
        return True
    return bool(config.load("빠른명령.json").get(tool, {}).get("명령"))


def run_command(task, args: dict, policy) -> dict:
    tool = args.get("도구") or ""
    cmd = config.load("빠른명령.json").get(tool, {}).get("명령", "")
    if not cmd and tool == "봇성적":  # 따로 연결한 프로그램이 없으면 내장 계산
        return bot_report(task, args, policy)
    if not cmd:
        return _res(False, f"설정 필요: 빠른명령.json 의 '{tool}' 명령 경로")
    parts = shlex.split(cmd, posix=(os.name != "nt"))
    exe = parts[0].strip('"')
    if not Path(exe).exists() and shutil.which(exe) is None:
        return _res(False, f"설정 필요: 실행 파일이 없음 → {exe}")
    try:
        if exe.lower().endswith((".bat", ".cmd")) or args.get("창으로"):
            subprocess.Popen(parts, creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
            return _res(True, f"실행함: {cmd}")
        r = subprocess.run(parts, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        out, _ = guard.mask_secrets((r.stdout or "") + (r.stderr or ""))
        return _res(r.returncode == 0, out.strip()[-4000:] or f"끝 (코드 {r.returncode})")
    except (OSError, subprocess.SubprocessError) as e:
        return _res(False, f"실행 실패: {e}")


def _history_path(task) -> Path:
    return task.dir / "변경이력.json"


def _append_history(task, entry: dict) -> None:
    p = _history_path(task)
    hist = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    entry["시각"] = datetime.now().isoformat(timespec="seconds")
    hist.append(entry)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")


def move_file(task, args: dict, policy: guard.PathPolicy) -> dict:
    src, dst = args.get("원래") or "", args.get("새") or ""
    for p, check in ((src, policy.check_write), (dst, policy.check_write)):
        ok, why = check(p)
        if not ok:
            return _res(False, f"이동 차단 ({p}): {why}", blocked=why)
    if not Path(src).exists():
        return _res(False, f"원래 파일 없음: {src}")
    if Path(dst).exists():
        return _res(False, f"같은 이름이 이미 있음 (덮어쓰지 않음): {dst}")
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    shutil.move(src, dst)
    _append_history(task, {"종류": "이동", "원래": str(src), "새": str(dst)})
    return _res(True, f"이동: {src} → {dst}", files=[str(dst)])


def assign(task, args: dict, policy: guard.PathPolicy) -> dict:
    src = args.get("지시서") or ""
    ok, why = policy.check_read(src)
    if not ok:
        return _res(False, f"지시서 읽기 차단: {why}", blocked=why)
    dst = paths.base() / "지시서" / "대기" / Path(src).name
    ok, why = policy.check_write(dst)
    if not ok:
        return _res(False, f"배정 차단: {why}", blocked=why)
    shutil.copy2(src, dst)
    _append_history(task, {"종류": "복사", "원래": str(src), "새": str(dst)})
    return _res(True, f"팀장 대기함에 넣음: {dst}", files=[str(dst)])


def undo_task(task) -> list[str]:
    """[이 작업 되돌리기]: 변경 이력을 거꾸로 적용."""
    p = _history_path(task)
    if not p.exists():
        return ["되돌릴 변경 없음"]
    hist = json.loads(p.read_text(encoding="utf-8"))
    msgs = []
    for e in reversed(hist):
        if e.get("되돌림"):
            continue
        try:
            if e["종류"] == "이동" and Path(e["새"]).exists() and not Path(e["원래"]).exists():
                Path(e["원래"]).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(e["새"], e["원래"])
                msgs.append(f"되돌림: {e['새']} → {e['원래']}")
            elif e["종류"] == "복사" and Path(e["새"]).exists():
                Path(e["새"]).unlink()
                msgs.append(f"복사본 치움: {e['새']}")
            else:
                msgs.append(f"건너뜀(상태가 바뀜): {e}")
                continue
            e["되돌림"] = datetime.now().isoformat(timespec="seconds")
        except OSError as ex:
            msgs.append(f"되돌리기 실패: {ex}")
    p.write_text(json.dumps(hist, ensure_ascii=False, indent=2), encoding="utf-8")
    guard.audit(작업ID=task.id, 도구="되돌리기", 결과="완료", 메모=" / ".join(msgs)[:500])
    return msgs


REGISTRY = {
    "read_text": read_text,
    "memory_search": memory_search,
    "todo": todo,
    "run_command": run_command,
    "bot_report": bot_report,
    "move_file": move_file,
    "assign": assign,
}
