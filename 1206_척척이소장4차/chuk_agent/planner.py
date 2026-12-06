"""01 자율 업무 계획 엔진 — 계획서 만들기와 검사 (지시서 3장 01).

계획서(JSON): 목표, 완성기준, 단계[번호·할일·도구·결과물], 예상호출, (질문)
- 두뇌가 쓴 '등급'은 믿지 않고 도구.json 기준으로 다시 매긴다
- 등록 안 된 도구·⛔ 도구가 든 단계는 빼고 '거절된단계'에 이유와 함께 남긴다
- 💡 단계가 하나라도 있으면 승인 필요 (계획 미리보기 → [시작] 1회)
"""
from __future__ import annotations

from . import guard

PLAN_PROMPT = """너는 척척이소장의 계획 담당이다. 아래 목적을 끝내기 위한 계획서를 만든다.
실행은 하지 말고 계획만 세운다. 도구는 [쓸 수 있는 도구] 목록의 이름만 쓴다. 목록에 없는 일은 계획에 넣지 않는다.
결제·매매 주문·발송·로그인·게시는 절대 계획에 넣지 않는다.
뜻이 두 가지 이상으로 크게 갈릴 때만 "질문"을 채운다 (보기 2~3개). 사소한 것은 합리적인 기본값으로 정하고 "가정"에 적는다.

[목적]
{goal}

[기억]
{memory}

[쓸 수 있는 도구]
{tools}

척척이소장 전용 도구(파일내용·기억검색·오늘할일·봇성적·쇼츠앱·파일이동·선물봇켜기·선물봇끄기·팀장배정)는 한 단계에 하나만 쓰고 "인자"를 채운다:
파일내용 {{"경로": "..."}}, 기억검색 {{"검색어": "..."}}, 봇성적 {{"기간": "오늘|1주|전체"}}, 파일이동 {{"원래": "...", "새": "..."}}, 팀장배정 {{"지시서": "..."}}.
결과물 파일 이름은 프로젝트 폴더 기준 상대 경로로 쓴다.
답은 아래 JSON 하나만 쓴다:
```json
{{"목표": "...", "완성기준": ["...", "..."], "가정": ["..."],
  "단계": [{{"번호": 1, "할일": "...", "도구": ["도구이름"], "결과물": ["MMDD_파일이름.md"], "인자": {{}}}}],
  "예상호출": 3, "질문": null}}
```"""


def tools_for_prompt(policy: guard.ToolPolicy) -> str:
    from .local_tools import available
    rows = []
    for name, t in policy.tools.items():
        if t.get("등급") in ("⚡", "💡") and available(name, policy.tools):
            rows.append(f"- {name} ({t['등급']}): {t.get('설명', '')}")
    return "\n".join(rows)


def validate(plan: dict, policy: guard.ToolPolicy) -> dict:
    """두뇌가 만든 계획을 검사해 정리한 계획을 돌려준다."""
    steps_in = plan.get("단계") or []
    ok_steps, rejected = [], list(plan.get("거절된단계") or [])
    for i, s in enumerate(steps_in, 1):
        tools = [t for t in (s.get("도구") or []) if isinstance(t, str)]
        bad = []
        for t in tools:
            allowed, why = policy.check(t)
            if not allowed:
                bad.append(why)
        if bad or not tools:
            rejected.append({"할일": s.get("할일", ""), "이유": "; ".join(bad) or "도구 없음"})
            continue
        grade = max((policy.grade(t) for t in tools), key=lambda g: guard.GRADE_ORDER[g])
        ok_steps.append({
            "번호": len(ok_steps) + 1,
            "할일": str(s.get("할일", "")).strip(),
            "도구": tools,
            "결과물": [str(x) for x in (s.get("결과물") or [])],
            "등급": grade,
            "되돌릴수없음": any(policy.irreversible(t) for t in tools),
            "인자": s.get("인자") if isinstance(s.get("인자"), dict) else {},
            "상태": "대기",
        })
    clean = {
        "목표": plan.get("목표", ""),
        "완성기준": plan.get("완성기준") or [],
        "가정": plan.get("가정") or [],
        "단계": ok_steps,
        "거절된단계": rejected,
        "예상호출": int(plan.get("예상호출") or len(ok_steps) + 1),
        "질문": plan.get("질문"),
    }
    clean["승인필요"] = any(s["등급"] == "💡" for s in ok_steps)
    clean["되돌릴수없음"] = any(s["되돌릴수없음"] for s in ok_steps)
    return clean


def enabled_tools(plan: dict) -> list[str]:
    """22 작업별 최소 권한: 계획에 나온 도구만 이 작업에서 켠다."""
    out: list[str] = []
    for s in plan.get("단계", []):
        for t in s["도구"]:
            if t not in out:
                out.append(t)
    return out


def preview(plan: dict) -> str:
    """승인함·화면용 계획 미리보기 (19 승인 카드)."""
    lines = [f"🎯 목표: {plan.get('목표', '')}"]
    if plan.get("완성기준"):
        lines.append("✅ 완성 기준: " + " / ".join(plan["완성기준"]))
    if plan.get("가정"):
        lines.append("📝 가정: " + " / ".join(plan["가정"]))
    lines.append("")
    for s in plan.get("단계", []):
        flag = " ⚠️되돌릴 수 없음" if s.get("되돌릴수없음") else (" (↩ 되돌리기 가능)" if s["등급"] == "💡" else "")
        out = (" → " + ", ".join(s["결과물"])) if s.get("결과물") else ""
        lines.append(f"{s['번호']}. {s['등급']} {s['할일']} [{', '.join(s['도구'])}]{out}{flag}")
    for r in plan.get("거절된단계", []):
        lines.append(f"⛔ 뺀 단계: {r.get('할일', '')} — {r.get('이유', '')}")
    lines.append("")
    lines.append(f"예상 두뇌 호출: {plan.get('예상호출', '?')}회 · 승인 필요: {'예' if plan.get('승인필요') else '아니오'}")
    return "\n".join(lines)
