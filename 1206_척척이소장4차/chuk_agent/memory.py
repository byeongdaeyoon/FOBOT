"""04 프로젝트 장기 기억 + G4 기억 오염 방지 (지시서 3장 04).

- 공통 기억: C:\\AI팀\\척척이소장\\기억\\공통.md
- 프로젝트 기억: 프로젝트 폴더의 CLAUDE.md (Claude Code가 작업 폴더에서 자동으로 읽음)
- 일일 노트: 기억\\일일\\MMDD.md
규칙
- 확정된 사실만 장기 기억에 (병대님이 직접 말함 / 시험 통과 / 끝난 결정)
- 추측·실험값·외부 글 → 작업 메모(메모.md)에만
- 바뀐 규칙은 지우지 않고 [폐기 MMDD] 이전 → 새 로 표시. 두뇌는 [폐기] 줄을 따르지 않는다
- 같은 내용 두 번 저장 안 함, 민감정보 가림, 200줄 넘으면 요약 제안
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from . import guard, paths

SECTIONS = ["목표", "병대님 요구사항·취향", "결정한 것", "잘된 방법", "실패와 원인", "다음 할 일"]
CONFIRMED_ORIGINS = {"병대님", "시험", "결정"}
HEADER = (
    "# 프로젝트 기억 ({name})\n\n"
    "> 척척이소장이 관리하는 장기 기억. **`[폐기]` 표시가 있는 줄은 따르지 않는다.**\n"
    "> 확정된 사실만 적는다. 추측·실험값은 작업 메모에만 둔다.\n\n"
)
COMMON_DEFAULT = (
    "# 척척이소장 공통 기억\n\n"
    "> `[폐기]` 표시가 있는 줄은 따르지 않는다.\n\n"
    "## 병대님 요구사항·취향\n"
    "- 모든 파일은 C:\\AI팀 안에서 작성한다 (병대님 1206)\n"
    "- 파일 이름 앞에 오늘 날짜 MMDD를 붙인다 (병대님 1205)\n"
    "- 쉬운 한국어, 표 위주로 보고한다 (병대님 1205)\n\n"
    "## 금지사항\n"
    "- 결제·매매 주문·발송·로그인·게시는 하지 않는다 (병대님 1205)\n"
)
LIMIT_LINES = 200


def _norm(s: str) -> str:
    s = re.sub(r"\((병대님|시험|결정|작업)[^)]*\)\s*$", "", s.strip())
    return re.sub(r"[\s\-·.,]+", "", s).lower()


def common_path() -> Path:
    return paths.home() / "기억" / "공통.md"


def ensure_common() -> Path:
    p = common_path()
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(COMMON_DEFAULT, encoding="utf-8")
    return p


class Memory:
    def __init__(self, project: str):
        self.project = project
        self.path = paths.project_dir(project) / "CLAUDE.md"

    def ensure(self) -> None:
        ensure_common()
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            body = HEADER.format(name=self.project) + "".join(f"## {s}\n\n" for s in SECTIONS)
            self.path.write_text(body, encoding="utf-8")

    def lines(self) -> list[str]:
        self.ensure()
        return self.path.read_text(encoding="utf-8").splitlines()

    def active_items(self) -> list[str]:
        return [l for l in self.lines() if l.startswith("- ") and "[폐기" not in l]

    def _exists(self, text: str) -> bool:
        key = _norm(text)
        return any(_norm(l[2:]) == key for l in self.active_items())

    def add(self, section: str, text: str, origin: str, task_memo: Path | None = None,
            confirmed: bool = True) -> str:
        """장기 기억에 덧붙인다. 반환: '저장' / '중복' / '메모로' / '빈값'."""
        self.ensure()
        text, _ = guard.mask_secrets(text.strip())
        if not text:
            return "빈값"
        if origin == "외부" or not confirmed or origin not in CONFIRMED_ORIGINS:
            if task_memo is not None:
                task_memo.parent.mkdir(parents=True, exist_ok=True)
                with task_memo.open("a", encoding="utf-8") as f:
                    f.write(f"- (미확정·{origin}) {text}\n")
            return "메모로"
        if self._exists(text):
            return "중복"
        if section not in SECTIONS:
            section = "결정한 것"
        tag = f"({origin} {paths.mmdd()})"
        lines = self.lines()
        idx = lines.index(f"## {section}")
        insert_at = idx + 1
        while insert_at < len(lines) and not lines[insert_at].startswith("## "):
            insert_at += 1
        while insert_at - 1 > idx and lines[insert_at - 1].strip() == "":
            insert_at -= 1
        lines.insert(insert_at, f"- {text} {tag}")
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return "저장"

    def retire(self, old_contains: str, new_text: str, origin: str = "병대님") -> bool:
        """규칙 변경: 이전 줄을 [폐기 MMDD] 이전 → 새 로 바꾸고, 새 규칙을 같은 칸에 저장."""
        lines = self.lines()
        section = "결정한 것"
        for i, l in enumerate(lines):
            if l.startswith("## "):
                section = l[3:].strip()
            if l.startswith("- ") and "[폐기" not in l and old_contains in l:
                old = re.sub(r"\s*\((병대님|시험|결정|작업)[^)]*\)\s*$", "", l[2:])
                lines[i] = f"- [폐기 {paths.mmdd()}] {old} → {new_text}"
                self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                self.add(section, new_text, origin)
                return True
        return False

    def needs_summary(self) -> bool:
        return len(self.lines()) > LIMIT_LINES

    def context(self, max_chars: int = 4000) -> str:
        """두뇌에 넣을 기억 (폐기 줄 제외)."""
        common = [l for l in ensure_common().read_text(encoding="utf-8").splitlines()
                  if l.startswith("- ") and "[폐기" not in l]
        text = "[공통 기억]\n" + "\n".join(common) + "\n[프로젝트 기억]\n" + "\n".join(self.active_items())
        return text[:max_chars]


def daily_note(text: str) -> Path:
    p = paths.home() / "기억" / "일일" / f"{paths.mmdd()}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    text, _ = guard.mask_secrets(text)
    with p.open("a", encoding="utf-8") as f:
        f.write(f"- {datetime.now():%H:%M} {text}\n")
    return p


def search(query: str, project: str | None = None, limit: int = 20) -> list[str]:
    terms = [t for t in query.split() if t]
    files = [ensure_common()]
    if project:
        files.append(paths.project_dir(project) / "CLAUDE.md")
    files += sorted((paths.home() / "기억" / "일일").glob("*.md"), reverse=True)[:30]
    hits = []
    for f in files:
        if not f.exists():
            continue
        for l in f.read_text(encoding="utf-8").splitlines():
            if l.startswith("- ") and "[폐기" not in l and all(t in l for t in terms):
                hits.append(f"{f.name}: {l[2:]}")
                if len(hits) >= limit:
                    return hits
    return hits
