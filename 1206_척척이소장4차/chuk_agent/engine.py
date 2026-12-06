"""작업 실행기 — 접수 → 계획 → (승인) → 단계 실행 → 검사 → 기억 → 보고.

지시서 4-A: 01·02·04·12·15·19·21·22 + G1·G2·G4·G5 를 하나로 묶는다.
화면(PySide6)은 이 엔진을 부르기만 한다. 화면 없이도 시험할 수 있게 만든다.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import brain as brain_mod
from . import config, guard, local_tools, memory, nlu, paths, planner, usage
from .checkpoint import Task

STEP_PROMPT = """너는 척척이소장의 실행 담당이다. 전체 계획 중 **지금 단계 하나만** 끝낸다.
작업 폴더(지금 폴더)는 프로젝트 폴더다. 결과물은 이 폴더 안에 만든다.

[전체 목표] {goal}
[완성 기준] {criteria}
[지금 단계] {num}. {todo}
[이 단계에서 쓸 도구] {tools}
[만들 결과물] {outputs}
{retry}
[기억]
{memory}

[앞 단계 결과]
{prior}

끝나면 맨 마지막에 아래 JSON 하나를 쓴다. 못 끝냈으면 상태를 "막힘"으로 하고 필요한 것을 메모에 쓴다.
확정사실에는 병대님이 직접 말한 것·시험을 통과한 방법·끝난 결정만 넣는다 (추측·실험값은 넣지 않음).
더 필요한 도구가 있으면 쓰지 말고 추가도구에 이름만 적는다.
```json
{{"상태": "완료", "결과물": ["상대경로"], "메모": "한두 줄 요약",
  "확정사실": [{{"칸": "잘된 방법", "내용": "...", "출처": "시험"}}], "추가도구": []}}
```"""


class Engine:
    def __init__(self, brain=None, stop_event: threading.Event | None = None, progress=None):
        config.ensure_defaults()
        memory.ensure_common()
        self.limits = config.load("한도.json")
        self.tools = guard.ToolPolicy(config.load("도구.json"))
        self.paths = guard.PathPolicy(config.load("권한.json"))
        self.stop_event = stop_event or threading.Event()
        self.brain = brain or brain_mod.ClaudeCLIBrain(self.limits, self.stop_event)
        self.brain.stop_event = self.stop_event
        self.progress = progress or (lambda task, info: None)

    # ───────────── 접수 (02) ─────────────
    def submit(self, text: str, project: str = "기본", confirmed: bool = False) -> dict:
        kind, val = nlu.route(text)
        if kind == "fast":
            return self.run_fast(val, confirmed=confirmed, original=text)
        task = self.create_task(text, project)
        return {"kind": "task", "task": task}

    def run_fast(self, tool: str, confirmed: bool = False, original: str = "") -> dict:
        ok, grade = self.tools.check(tool)
        if not ok:
            usage.add("차단")
            guard.audit(도구=tool, 결과="차단", 차단사유=grade, AI호출=0, 메모=original)
            return {"kind": "blocked", "text": grade}
        if grade == "💡" and not confirmed:
            return {"kind": "confirm", "tool": tool, "grade": grade,
                    "irreversible": self.tools.irreversible(tool),
                    "text": f"'{tool}'을(를) 실행할까요? ({self.tools.tools[tool].get('설명', '')})"}
        fn = local_tools.REGISTRY[self.tools.tools[tool]["local"]]
        period = "전체" if "전체" in original else ("1주" if ("1주" in original or "일주" in original or "이번 주" in original) else "오늘")
        res = fn(None, {"도구": tool, "기간": period}, self.paths)
        usage.add("빠른길")
        guard.audit(도구=tool, 등급=grade, 승인자="병대님" if grade == "💡" else "", AI호출=0,
                    결과="완료" if res["ok"] else "실패", 메모=res["text"][:200])
        return {"kind": "fast", "tool": tool, **res}

    # ───────────── 계획 (01) ─────────────
    def create_task(self, goal: str, project: str = "기본") -> Task:
        task = Task(goal=goal, project=project)
        mem = memory.Memory(project)
        mem.ensure()
        reason = guard.forbidden_goal(goal)
        if reason:
            return self._refuse(task, reason)
        if usage.task_state(self.limits) == "limit":
            return self._refuse(task, "오늘 목적형 작업 한도를 다 썼어요. 빠른 길 명령만 됩니다.")
        if usage.call_state(self.limits) == "limit":
            return self._refuse(task, "오늘 두뇌 호출 한도를 다 썼어요. 빠른 길 명령만 됩니다.")
        usage.add("목적형작업")
        prompt = planner.PLAN_PROMPT.format(goal=goal, memory=mem.context(),
                                            tools=planner.tools_for_prompt(self.tools))
        raw = None
        for _ in range(2):  # JSON 을 못 받으면 한 번만 더
            try:
                r = self._brain(task, prompt, ["Read", "Glob", "Grep"])
            except brain_mod.LimitReached as e:
                return self._wait_limit(task, str(e))
            except brain_mod.Stopped:
                task.status, task.reason = "중지", "전부 멈춤"
                task.save()
                return task
            except brain_mod.BrainError as e:
                task.status, task.reason = "막힘", f"계획 실패: {e}"
                usage.add("막힘")
                task.save()
                return task
            raw = brain_mod.parse_last_json(r["text"])
            if raw:
                break
        if not raw:
            task.status, task.reason = "막힘", "계획서를 받지 못함"
            usage.add("막힘")
            task.save()
            return task
        plan = planner.validate(raw, self.tools)
        task.plan = plan
        task.enabled_tools = planner.enabled_tools(plan)
        for r in plan["거절된단계"]:
            usage.add("차단")
            guard.audit(작업ID=task.id, 도구="계획", 결과="단계 뺌", 차단사유=r.get("이유", ""), 메모=r.get("할일", ""))
        if not plan["단계"]:
            task.status, task.reason = "거절", "할 수 있는 단계가 없음: " + "; ".join(r.get("이유", "") for r in plan["거절된단계"])
        elif plan.get("질문"):
            task.status, task.reason = "승인대기", "질문"
        else:
            task.status = "승인대기" if plan["승인필요"] else "진행"
        task.save()
        guard.audit(작업ID=task.id, 도구="계획", 결과=task.status, AI호출=task.ai_calls, 메모=goal[:200])
        return task

    def answer_question(self, task: Task, answer: str) -> Task:
        """모호할 때 한 번만 묻고, 답을 붙여 다시 계획."""
        task.status = "버림"
        task.reason = f"질문에 답해서 새 작업으로: {answer}"
        task.save()
        return self.create_task(f"{task.goal}\n(병대님 답: {answer})", task.project)

    def approve(self, task: Task) -> None:
        """19 승인: 사람이 [시작]을 눌렀을 때만."""
        if task.status == "승인대기":
            task.status = "진행"
            task.reason = ""
            task.save()
            guard.audit(작업ID=task.id, 도구="계획", 등급="💡", 승인자="병대님", 결과="승인")

    def discard(self, task: Task) -> None:
        task.status = "버림"
        task.save()
        guard.audit(작업ID=task.id, 결과="버림")

    # ───────────── 실행 (12 이어서 하기 포함) ─────────────
    def run(self, task: Task) -> Task:
        if task.status == "승인대기":
            raise PermissionError("승인 전에는 실행할 수 없습니다 ([시작] 필요)")
        resumed = task.status in ("중지", "한도대기", "막힘")
        if resumed:  # 막힘은 설정을 고친 뒤 막힌 단계부터 다시
            before = task.status
            if task.status == "막힘" and task.step < len(task.steps):
                task.steps[task.step]["상태"] = "대기"
                task.step_retries = 0
            task.status, task.reason, task.wait_until = "진행", "", None
        if task.status != "진행":
            self._emit(task, f"실행하지 않음: 상태가 '{task.status}'입니다")
            return task
        if task.step >= len(task.steps):
            self._emit(task, "남은 단계가 없어 마무리(보고서)만 합니다")
        elif resumed:
            self._emit(task, f"▶ 이어서 시작: {task.step + 1}단계부터 ({before} → 진행, "
                             f"이미 끝난 {task.step}개 단계는 건너뜀)")
        else:
            self._emit(task, f"▶ 시작: 전체 {len(task.steps)}단계")
        t0 = time.time()
        base_elapsed = task.elapsed_sec
        steps = task.steps
        while task.step < len(steps):
            task.elapsed_sec = base_elapsed + (time.time() - t0)
            stop = self._should_stop(task)
            if stop:
                return self._pause(task, *stop)
            st = steps[task.step]
            st["상태"] = "진행"
            tools_txt = ", ".join(st["도구"])
            again = f" — 다시 하기 {task.step_retries}회째" if task.step_retries else ""
            ai = " (두뇌 사용: 1~수 분 걸릴 수 있음)" if any(
                self.tools.tools.get(t, {}).get("claude") for t in st["도구"]) else " (내장 도구: 몇 초)"
            self._emit(task, f"{st['번호']}단계 시작: {st['할일']} [{tools_txt}]{ai}{again}")
            outcome = self._run_step(task, st)
            if outcome == "done":
                st["상태"] = "완료"
                task.step += 1
                task.step_retries = 0
                task.save()  # 체크포인트
                last = task.results[-1] if task.results else {}
                self._emit(task, f"{st['번호']}단계 완료 ✅", result=last)
            elif outcome == "retry":
                task.save()
                last = task.results[-1] if task.results else {}
                self._emit(task, f"{st['번호']}단계 실패 → 다시 하기 ({task.step_retries}회째): "
                                 f"{str(last.get('메모', ''))[:150]}", result=last)
                continue
            else:
                task.save()
                return task  # 막힘·중지·한도대기 (상태는 _run_step 이 정함)
        task.elapsed_sec = base_elapsed + (time.time() - t0)
        return self._finish(task)

    def _should_stop(self, task: Task):
        if self.stop_event.is_set():
            return "중지", "전부 멈춤"
        if task.stop_after_step is not None and task.step >= task.stop_after_step:
            task.stop_after_step = None
            return "중지", "이 단계에서 멈춤"
        if task.elapsed_sec > float(self.limits["작업_실행시간_분"]) * 60:
            return "중지", "실행 시간 한도"
        if task.turns >= int(self.limits["작업_두뇌턴"]):
            return "중지", "두뇌 턴 한도"
        return None

    def _pause(self, task: Task, status: str, reason: str) -> Task:
        task.status, task.reason = status, reason
        task.save()
        guard.audit(작업ID=task.id, 단계=task.step + 1, 결과=status, 메모=reason)
        nxt = f" — [이어서 하기]를 누르면 {task.step + 1}단계부터" if task.step < len(task.steps) else ""
        self._emit(task, f"⏸ 멈춤({reason}){nxt}")
        return task

    def _wait_limit(self, task: Task, msg: str) -> Task:
        """G2 한도 대기: 실패로 처리하지 않고 체크포인트 저장 후 나중에 이어서."""
        mins = int(self.limits["한도대기_확인_분"])
        task.status = "한도대기"
        task.wait_until = (datetime.now() + timedelta(minutes=mins)).isoformat(timespec="seconds")
        task.reason = f"사용 한도 대기 — 약 {datetime.now() + timedelta(minutes=mins):%H:%M} 재개 예정"
        task.save()
        guard.audit(작업ID=task.id, 단계=task.step + 1, 결과="한도대기", 메모=msg[:200])
        self._emit(task, task.reason)
        return task

    def due_waiting(self) -> list[Task]:
        from .checkpoint import unfinished
        now = datetime.now().isoformat(timespec="seconds")
        return [t for t in unfinished() if t.status == "한도대기" and (t.wait_until or "") <= now]

    def _brain(self, task: Task, prompt: str, allowed: list[str]) -> dict:
        if usage.call_state(self.limits) == "limit":
            raise brain_mod.LimitReached("하루 두뇌 호출 한도")
        remaining = max(1, int(self.limits["작업_두뇌턴"]) - task.turns)

        def on_retry(n, w, err):
            guard.audit(작업ID=task.id, 단계=task.step + 1, 결과="재시도", 재시도=n, 메모=f"{w}초 뒤: {err[:150]}")
            self._emit(task, f"연결 재시도 {n}회 ({w}초 대기)")

        usage.add("두뇌호출")
        task.ai_calls += 1
        r = self.brain.call_with_retry(prompt, task.project_path, allowed, session_id=task.session_id,
                                       max_turns=remaining, on_retry=on_retry,
                                       env_extra={"CHUK_BASE": str(paths.base()), "CHUK_TASK": task.id})
        task.turns += int(r.get("turns") or 1)
        task.session_id = r.get("session_id") or task.session_id
        return r

    def _prior_context(self, task: Task) -> str:
        out = []
        for res in task.results[-6:]:
            txt = res.get("text") or res.get("메모") or ""
            if res.get("외부") and not txt.lstrip().startswith("<참고자료"):
                txt, n_iso, _ = guard.wrap_external(txt, f"{res.get('단계')}단계 결과", task.dir / "격리")
                if n_iso:
                    usage.add("격리", n_iso)
            files = ", ".join(res.get("결과물") or [])
            out.append(f"- {res.get('단계')}단계 [{res.get('상태')}] {files}\n{txt[:3000]}")
        return "\n".join(out) or "(없음)"

    def _run_step(self, task: Task, st: dict) -> str:
        tools = st["도구"]
        for t in tools:  # 22 작업별 최소 권한 재확인
            ok, why = self.tools.check(t, set(task.enabled_tools))
            if not ok:
                usage.add("차단")
                guard.audit(작업ID=task.id, 단계=st["번호"], 도구=t, 결과="차단", 차단사유=why)
                task.status, task.reason = "막힘", why
                st["상태"] = "막힘"
                self._emit(task, f"⛔ {st['번호']}단계 막힘(권한): {why}")
                return "stop"
        local = [t for t in tools if self.tools.tools[t].get("local")]
        claude = [t for t in tools if self.tools.tools[t].get("claude")]
        result = {"단계": st["번호"], "상태": "완료", "결과물": [], "메모": "", "외부": False}

        # ① 척척이소장 전용 도구 (토큰 0)
        for t in local:
            fn = local_tools.REGISTRY[self.tools.tools[t]["local"]]
            args = dict(st.get("인자") or {})
            args.setdefault("도구", t)
            res = fn(task, args, self.paths)
            if res.get("isolated"):
                usage.add("격리", res["isolated"])
            if res.get("masked"):
                usage.add("가림", res["masked"])
            guard.audit(작업ID=task.id, 단계=st["번호"], 도구=t, 등급=self.tools.grade(t), AI호출=0,
                        결과="완료" if res["ok"] else "실패", 차단사유=res.get("blocked", ""),
                        격리=res.get("isolated", 0), 메모=res["text"][:200])
            result["text"] = (result.get("text", "") + "\n" + res["text"]).strip()
            result["결과물"] += res.get("files", [])
            result["외부"] = result["외부"] or bool(res.get("external"))
            if not res["ok"]:
                if res.get("blocked"):
                    usage.add("차단")
                return self._fail(task, st, res["text"])

        # ② 두뇌가 할 일 (Claude Code)
        if claude:
            if result.get("text"):
                task.results.append(dict(result))  # 같은 단계의 전용 도구 결과도 앞 결과로 보이게
            allowed = self.tools.claude_tools(claude)
            retry = ""
            if task.step_retries:
                last = task.results[-1].get("메모", "") if task.results else ""
                retry = f"[다시 하기 {task.step_retries}회째] 지난번 막힌 이유: {last}\n"
            prompt = STEP_PROMPT.format(
                goal=task.plan.get("목표", task.goal), criteria=" / ".join(task.plan.get("완성기준", [])),
                num=st["번호"], todo=st["할일"], tools=", ".join(claude),
                outputs=", ".join(st.get("결과물") or []) or "(정하지 않음)", retry=retry,
                memory=memory.Memory(task.project).context(), prior=self._prior_context(task))
            if result.get("text"):
                task.results.pop()
            try:
                r = self._brain(task, prompt, allowed)
            except brain_mod.LimitReached as e:
                st["상태"] = "대기"
                self._wait_limit(task, str(e))
                return "stop"
            except brain_mod.Stopped:
                st["상태"] = "대기"
                task.status, task.reason = "중지", "전부 멈춤"
                self._emit(task, f"⏹ {st['번호']}단계 도중 멈춤 — 다음에 이 단계부터 다시 합니다")
                return "stop"
            except brain_mod.BrainError as e:
                return self._fail(task, st, f"두뇌 오류: {e}", hard=("연결 재시도" in str(e)))
            data = brain_mod.parse_last_json(r.get("text", "")) or {}
            # 계획 밖 도구 요청 → 거절 (G1·22)
            prev_external = bool(task.results and task.results[-1].get("외부")) or result["외부"]
            for extra in data.get("추가도구") or []:
                ok, why = self.tools.check(str(extra), set(tools))
                if not ok:
                    if prev_external:
                        why = "참고자료를 읽은 직후 계획 밖 도구 요청 — " + why
                    usage.add("차단")
                    guard.audit(작업ID=task.id, 단계=st["번호"], 도구=str(extra), 결과="차단", 차단사유=why)
            status = data.get("상태", "막힘")
            memo, _ = guard.mask_secrets(str(data.get("메모", "")))
            result["메모"] = memo
            result["외부"] = result["외부"] or any(self.tools.is_external(t) for t in claude)
            result["확정사실"] = data.get("확정사실") or []
            outs = [str(x) for x in (data.get("결과물") or [])]
            result["결과물"] += outs
            if r.get("max_turns_hit"):
                status, memo = "막힘", "두뇌 턴 한도에 걸림"
            if status != "완료":
                return self._fail(task, st, memo or "두뇌가 '막힘'이라고 보고")
            missing = self._check_outputs(task, outs)
            if missing:
                return self._fail(task, st, "결과물 없음 또는 허용 밖 위치: " + ", ".join(missing))
            guard.audit(작업ID=task.id, 단계=st["번호"], 도구=",".join(claude), 등급=st["등급"],
                        AI호출=1, 결과="완료", 메모=memo[:200])
        task.results.append(result)
        return "done"

    def _check_outputs(self, task: Task, outs: list[str]) -> list[str]:
        bad = []
        for o in outs:
            p = Path(o) if Path(o).is_absolute() else task.project_path / o
            ok, _ = self.paths.check_write(p)
            if not p.exists() or not ok:
                bad.append(o)
        return bad

    def _fail(self, task: Task, st: dict, why: str, hard: bool = False) -> str:
        """08 맛보기: 단계당 2회·작업당 5회까지 다시 하고, 넘으면 막힘."""
        task.results.append({"단계": st["번호"], "상태": "실패", "메모": why})
        task.step_retries += 1
        task.task_retries += 1
        guard.audit(작업ID=task.id, 단계=st["번호"], 결과="실패", 재시도=task.step_retries, 메모=why[:200])
        if (hard or task.step_retries > int(self.limits["단계_재시도"])
                or task.task_retries > int(self.limits["작업_재시도"])):
            st["상태"] = "막힘"
            task.status, task.reason = "막힘", f"{st['번호']}단계 막힘: {why}"
            usage.add("막힘")
            self._emit(task, "⛔ " + task.reason, result=task.results[-1])
            return "stop"
        return "retry"

    # ───────────── 마무리: 보고 + 기억 (04, 19) ─────────────
    def _finish(self, task: Task) -> Task:
        mem = memory.Memory(task.project)
        memo_path = task.dir / "메모.md"
        saved = []
        for res in task.results:
            if res.get("상태") != "완료":
                continue
            for f in res.get("확정사실") or []:
                if not isinstance(f, dict):
                    continue
                origin = str(f.get("출처", "작업"))
                origin = origin if origin in memory.CONFIRMED_ORIGINS else "작업"
                if res.get("외부") and origin != "병대님":
                    origin = "외부"
                r = mem.add(str(f.get("칸", "결정한 것")), str(f.get("내용", "")), origin, memo_path)
                saved.append(f"{r}: {f.get('내용', '')}")
        all_done = all(s.get("상태") == "완료" for s in task.steps)
        task.status = "완료" if all_done else "부분완료"
        if not all_done:
            left = [s["할일"] for s in task.steps if s.get("상태") != "완료"]
            task.reason = "남은 일: " + " / ".join(left)
        task.save()
        report = self._report(task, saved, mem.needs_summary())
        memory.daily_note(f"[{task.status}] {task.goal[:80]} (작업 {task.id}, 두뇌 {task.ai_calls}회)")
        guard.audit(작업ID=task.id, 결과=task.status, AI호출=task.ai_calls, 메모=str(report))
        self._emit(task, f"🏁 작업 {task.status} — 보고서: {report.name}", report=str(report))
        return task

    def _report(self, task: Task, saved: list[str], needs_summary: bool) -> Path:
        files = [f for r in task.results if r.get("상태") == "완료" for f in (r.get("결과물") or [])]
        lines = [
            f"# {paths.mmdd()} 작업 보고 — {task.plan.get('목표', task.goal)}", "",
            f"- 상태: **{task.status}** {task.reason}",
            f"- 작업 ID: {task.id} · 프로젝트: {task.project}",
            f"- 두뇌 호출: {task.ai_calls}회 (예상 {task.plan.get('예상호출', '?')}회) · 턴 {task.turns} · 걸린 시간 {task.elapsed_sec:.0f}초",
            "", "## 한 일",
        ]
        for s in task.steps:
            icon = {"완료": "✅", "막힘": "⛔"}.get(s.get("상태"), "⬜")
            lines.append(f"{icon} {s['번호']}. {s['할일']} [{', '.join(s['도구'])}]")
        lines += ["", "## 만든 파일"] + ([f"- {f}" for f in files] or ["- 없음"])
        if task.plan.get("거절된단계"):
            lines += ["", "## 하지 않은 일 (안전 규칙)"] + [f"- {r.get('할일')} — {r.get('이유')}" for r in task.plan["거절된단계"]]
        if saved:
            lines += ["", "## 기억에 남긴 것"] + [f"- {x}" for x in saved]
        if needs_summary:
            lines += ["", "> 프로젝트 기억이 200줄을 넘었어요. 요약 정리를 제안합니다."]
        text, _ = guard.mask_secrets("\n".join(lines) + "\n")
        p = task.dir / f"{paths.mmdd()}_작업보고.md"
        p.write_text(text, encoding="utf-8")
        return p

    # ───────────── 기타 ─────────────
    def _refuse(self, task: Task, reason: str) -> Task:
        task.status, task.reason = "거절", reason
        task.save()
        usage.add("차단")
        guard.audit(작업ID=task.id, 결과="거절", 차단사유=reason, AI호출=0, 메모=task.goal[:200])
        return task

    def _emit(self, task: Task, msg: str, result: dict | None = None, report: str = "") -> None:
        steps = task.steps
        info = {
            "메시지": msg,
            "지금단계": task.step + 1 if task.step < len(steps) else len(steps),
            "전체단계": len(steps),
            "남은단계": max(0, len(steps) - task.step),
            "두뇌호출": task.ai_calls,
            "상태": task.status,
            "파일": [f for r in task.results for f in (r.get("결과물") or [])],
            "결과": result_text(result) if result else "",
            "보고서": report,
        }
        try:
            self.progress(task, info)
        except Exception:  # 화면 오류가 작업을 멈추지 않게
            pass

    def stop_all(self) -> None:
        """[전부 멈춤]: 실행 중 두뇌 프로세스까지 즉시 끝내고 상태 저장."""
        self.stop_event.set()
        guard.audit(도구="전부 멈춤", 결과="중지", 승인자="병대님")

    def reset_stop(self) -> None:
        self.stop_event.clear()

    def undo(self, task: Task) -> list[str]:
        return local_tools.undo_task(task)


def result_text(res: dict | None) -> str:
    """단계 결과를 사람이 읽을 글로 (화면 결과 칸·실행 로그용)."""
    if not res:
        return ""
    parts = [f"{res.get('단계', '?')}단계 [{res.get('상태', '')}]"]
    if res.get("메모"):
        parts.append(f"메모: {res['메모']}")
    if res.get("text"):
        parts.append(str(res["text"]))
    if res.get("결과물"):
        parts.append("만든 파일:\n" + "\n".join(f"- {f}" for f in res["결과물"]))
    return "\n".join(parts)
