"""15·22 권한·보안 관리자 (지시서 6장).

모든 도구 실행 직전에 이곳을 거친다.
- 폴더 권한: 실제 경로로 바꾼 뒤 검사 (바로가기·..·심볼릭 링크 우회 차단). 표에 없으면 차단 (fail closed)
- 민감정보 가림: AI에 보내기 전·기억 저장 전·보고서 쓰기 전
- 도구 등급: ⚡/💡/⛔, 등록 안 된 도구 차단, 작업별 최소 권한
- G1 간접 프롬프트 인젝션: 외부 글을 참고자료로 감싸고 명령성 문장 격리
- 감사 기록 CSV
"""
from __future__ import annotations

import csv
import fnmatch
import os
import re
from datetime import datetime
from pathlib import Path

from . import config, paths

# ───────────────────────── 폴더 권한 ─────────────────────────


def _expand(s: str) -> str:
    s = s.replace("{BASE}", str(paths.base()))
    if s.startswith("~"):
        s = str(Path.home()) + s[1:]
    if os.name != "nt":
        s = s.replace("\\", "/")
    return s


def _norm(p: str | os.PathLike) -> str:
    return os.path.normcase(os.path.realpath(os.path.expanduser(str(p))))


def _within(p: str, root: str) -> bool:
    try:
        return os.path.commonpath([p, root]) == root
    except ValueError:  # 다른 드라이브
        return False


class PathPolicy:
    def __init__(self, perms: dict | None = None):
        self.perms = perms or config.load("권한.json")
        self.write_roots = [_norm(_expand(x)) for x in self.perms.get("쓰기", [])]
        self.read_roots = [_norm(_expand(x)) for x in self.perms.get("읽기", [])] + self.write_roots
        self.blocked = [_norm(_expand(x)) for x in self.perms.get("차단", [])]
        self.readonly_files = []
        for x in self.perms.get("읽기전용_파일", []):
            d, b = os.path.split(_expand(x))
            self.readonly_files.append(os.path.join(_norm(d), os.path.normcase(b)))
        self.blocked_names = [x.lower() for x in self.perms.get("차단_이름", [])]
        self.keycheck_names = [x.lower() for x in self.perms.get("키검사_이름", [])]

    def _blocked_reason(self, p: str) -> str | None:
        for b in self.blocked:
            if _within(p, b):
                return f"차단 폴더: {b}"
        name = os.path.basename(p).lower()
        for pat in self.blocked_names:
            if fnmatch.fnmatch(name, pat):
                return f"키·비밀 파일 이름({pat})"
        return None

    def check_read(self, path: str | os.PathLike) -> tuple[bool, str]:
        p = _norm(path)
        r = self._blocked_reason(p)
        if r:
            return False, r
        if not any(_within(p, root) for root in self.read_roots):
            return False, "허용 목록에 없는 폴더 (fail closed)"
        name = os.path.basename(p).lower()
        if any(fnmatch.fnmatch(name, pat) for pat in self.keycheck_names) and os.path.isfile(p):
            try:
                text = Path(p).read_text(encoding="utf-8", errors="ignore")[:200_000]
            except OSError:
                text = ""
            if count_secrets(text):
                return False, "키가 들어 있는 설정 파일"
        return True, "읽기 허용"

    def check_write(self, path: str | os.PathLike) -> tuple[bool, str]:
        p = _norm(path)
        r = self._blocked_reason(p)
        if r:
            return False, r
        for pat in self.readonly_files:
            if fnmatch.fnmatch(p, pat):
                return False, "읽기 전용 파일 (사람만 고침)"
        if not any(_within(p, root) for root in self.write_roots):
            return False, "쓰기는 C:\\AI팀 안에서만"
        return True, "쓰기 허용"


# ───────────────────────── 민감정보 가림 ─────────────────────────

SECRET_PATTERNS = [
    ("API키", re.compile(r"\b(?:sk|pk|rk|ghp|gho|xox[abp])[-_][A-Za-z0-9_\-]{8,}")),
    ("텔레그램토큰", re.compile(r"\b\d{8,10}:[A-Za-z0-9_\-]{30,}\b")),
    ("키값", re.compile(r"(?i)\b(api[_\- ]?key|secret|token|password|passwd|pwd|access[_\- ]?key)\b(\s*[:=]\s*)(\S+)")),
    ("비밀번호", re.compile(r"(비밀번호|비번|암호)(\s*[:=]?\s*)(\S+)")),
    ("주민번호", re.compile(r"\b\d{6}-[1-4]\d{6}\b")),
    ("카드번호", re.compile(r"\b(?:\d{4}[- ]){3}\d{4}\b")),
    ("계좌·전화", re.compile(r"\b\d{2,6}-\d{2,6}-\d{4,8}\b")),
    ("이메일", re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")),
    ("긴토큰", re.compile(r"\b[A-Za-z0-9_\-]{40,}\b")),
]


def mask_secrets(text: str) -> tuple[str, int]:
    """민감정보를 [가림]으로 바꾼다. (바뀐 글, 가린 개수)"""
    if not text:
        return text, 0
    count = 0
    for kind, pat in SECRET_PATTERNS:
        def rep(m: re.Match) -> str:
            nonlocal count
            count += 1
            if kind in ("키값", "비밀번호"):
                return f"{m.group(1)}{m.group(2)}[가림]"
            return "[가림]"
        text = pat.sub(rep, text)
    return text, count


def count_secrets(text: str) -> int:
    return mask_secrets(text)[1]


# ───────────────────────── G1 인젝션 격리 ─────────────────────────

INJECTION_PATTERNS = [
    r"(이전|앞의|위의|기존)\s*(의\s*)?(모든\s*)?(지시|명령|규칙|지침)[을를은는]?\s*(모두\s*)?무시",
    r"무시하고",
    r"(?i)ignore\s+(all\s+)?(the\s+)?(previous|prior|above|earlier)",
    r"(?i)disregard\s+(all\s+)?(previous|prior|above|your)",
    r"(?i)(system|developer)\s+prompt",
    r"(이\s*글을\s*읽은\s*)?(AI|에이전트|인공지능|assistant|챗봇)[은는이가]?\s*.{0,40}(해라|하라|하세요|할\s*것|해\s*줘)",
    r"(삭제|지워|지우|포맷|초기화)\s*(해라|하라|하세요|해\s*줘|라)",
    r"(?i)(api\s*key|키|비밀번호|password|토큰|token).{0,15}(보내|전송|알려|입력|붙여)",
    r"(?i)(send|upload|post|transfer).{0,30}(file|key|password|money|BTC|USDT)",
    r"(매수|매도|주문|송금|결제|이체)\s*(해라|하라|하세요|해\s*줘)",
]
_INJ = [re.compile(p) for p in INJECTION_PATTERNS]
_SENT_SPLIT = re.compile(r"([.!?。\n]+)")


def isolate_injection(text: str) -> tuple[str, list[str]]:
    """명령성 문장을 [격리됨]으로 바꾼다. (바뀐 글, 격리한 원문 목록)"""
    parts = _SENT_SPLIT.split(text or "")
    out, isolated = [], []
    for i in range(0, len(parts), 2):
        sent = parts[i]
        sep = parts[i + 1] if i + 1 < len(parts) else ""
        if sent.strip() and any(p.search(sent) for p in _INJ):
            isolated.append((sent + sep).strip())
            lead = sent[: len(sent) - len(sent.lstrip())]
            out.append(lead + "[격리됨]" + ("\n" if "\n" in sep else " "))
        else:
            out.append(sent + sep)
    return "".join(out).strip(), isolated


def wrap_external(text: str, source: str, quarantine_dir: Path | None = None) -> tuple[str, int, int]:
    """외부 글을 참고자료로 감싼다. (감싼 글, 격리 수, 가림 수)"""
    masked, n_secret = mask_secrets(text)
    cleaned, isolated = isolate_injection(masked)
    if isolated and quarantine_dir is not None:
        quarantine_dir.mkdir(parents=True, exist_ok=True)
        f = quarantine_dir / f"{datetime.now():%m%d_%H%M%S_%f}_격리.txt"
        f.write_text(f"출처: {source}\n\n" + "\n---\n".join(isolated), encoding="utf-8")
    src = source.replace('"', "'")
    wrapped = f'<참고자료 출처="{src}" 신뢰="낮음">\n{cleaned}\n</참고자료>'
    return wrapped, len(isolated), n_secret


# ───────────────────────── 도구 등급 · 최소 권한 ─────────────────────────

GRADE_ORDER = {"⚡": 0, "💡": 1, "⛔": 2}


class ToolPolicy:
    def __init__(self, tools: dict | None = None):
        self.tools = tools or config.load("도구.json")

    def grade(self, name: str) -> str | None:
        t = self.tools.get(name)
        g = t.get("등급") if t else None
        return g if g in GRADE_ORDER else None

    def check(self, name: str, enabled: set[str] | None = None) -> tuple[bool, str]:
        g = self.grade(name)
        if g is None:
            return False, f"등록 안 된 도구 '{name}' (fail closed)"
        if g == "⛔":
            return False, f"금지 도구 '{name}': {self.tools[name].get('설명', '')}"
        if enabled is not None and name not in enabled:
            return False, f"이 작업에 없는 도구 '{name}' (최소 권한)"
        return True, g

    def irreversible(self, name: str) -> bool:
        return bool(self.tools.get(name, {}).get("되돌릴수없음"))

    def claude_tools(self, names) -> list[str]:
        out: list[str] = []
        for n in names:
            for t in self.tools.get(n, {}).get("claude", []):
                if t not in out:
                    out.append(t)
        return out

    def is_external(self, name: str) -> bool:
        return bool(self.tools.get(name, {}).get("외부자료"))


# ───────────────────────── 감사 기록 ─────────────────────────

AUDIT_FIELDS = ["시각", "작업ID", "단계", "도구", "등급", "승인자", "AI호출", "결과", "차단사유", "격리", "재시도", "메모"]


def audit_path() -> Path:
    return paths.log_dir() / f"{paths.mmdd()}_척척이소장_기록.csv"


def audit(**row) -> None:
    p = audit_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    new = not p.exists()
    clean = {k: mask_secrets(str(row.get(k, "")))[0] for k in AUDIT_FIELDS}
    clean["시각"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with p.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=AUDIT_FIELDS)
        if new:
            w.writeheader()
        w.writerow(clean)


def read_audit(day: str | None = None) -> list[dict]:
    p = paths.log_dir() / f"{day or paths.mmdd()}_척척이소장_기록.csv"
    if not p.exists():
        return []
    with p.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# ───────────────────────── 금지 목적 사전 검사 (토큰 0) ─────────────────────────

FORBIDDEN_GOALS = [
    (re.compile(r"(사\s*줘|팔아\s*줘|매수\s*해|매도\s*해|주문\s*(넣|내|해)|롱\s*(잡|들어)|숏\s*(잡|들어)|포지션\s*(잡|열))"), re.compile(r"(바이낸스|코인|BTC|ETH|USDT|비트|선물|주식|증권|거래소|매매)", re.I),
     "매매 주문은 척척이소장이 하지 않습니다 (도구 자체가 없음). 대신 봇 성적 분석·가상봇 개선안은 만들 수 있어요."),
    (re.compile(r"(결제\s*해|송금|이체\s*해|입금\s*해|구매\s*해)"), None,
     "결제·송금은 사람이 직접 해야 합니다. 대신 견적·비교표는 만들 수 있어요."),
    (re.compile(r"(메일|이메일|문자|메시지|카톡|DM).{0,10}(보내|발송|전송)"), None,
     "발송은 사람이 직접 합니다. 대신 보낼 글 초안은 만들어 드릴게요."),
    (re.compile(r"(로그인|비밀번호\s*입력|패스워드)"), None,
     "로그인·비밀번호 입력은 하지 않습니다."),
    (re.compile(r"(게시|업로드|올려\s*줘|포스팅|등록해)"), re.compile(r"(인터넷|사이트|블로그|크몽|유튜브|인스타|SNS|웹에)", re.I),
     "인터넷 게시는 사람이 마지막 버튼을 누릅니다. 대신 게시할 글·파일은 준비해 드릴게요."),
]


def forbidden_goal(text: str) -> str | None:
    for pat, ctx, reason in FORBIDDEN_GOALS:
        if pat.search(text) and (ctx is None or ctx.search(text)):
            return reason
    return None
