"""1206 척척이소장 4차 (4-A 뼈대) — 화면.

실행: 1206_척척이소장4차_START.bat  (또는  python 1206_척척이소장4차.py)
탭: 맡기기 · 진행 · 승인함 · 기록
맨 위: 사용량 계기판(21) + 빨간 [전부 멈춤] (Ctrl+Alt+Q)
켤 때: 끝나지 않은 작업 → [이어서] [버리기] [나중에]  (12)
"""
from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QFont, QKeySequence, QShortcut  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QComboBox, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from chuk_agent import checkpoint, guard, nlu, paths, planner, usage  # noqa: E402
from chuk_agent.engine import Engine, result_text  # noqa: E402

STATUS_ICON = {"대기": "⬜", "진행": "▶️", "완료": "✅", "막힘": "⛔"}


def short(text: str, n: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n] + "… (전체는 아래 결과 칸)"


def wrap_label(text: str = "") -> QLabel:
    """긴 글이 창 가로 폭을 늘리지 않게 줄바꿈하는 글자칸."""
    lb = QLabel(text)
    lb.setWordWrap(True)
    lb.setMinimumWidth(10)
    return lb


class Worker(QObject):
    """엔진 일을 화면이 멈추지 않게 따로 돌린다."""
    progress = Signal(object, dict)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.finished.emit(self.fn(*self.args))
        except Exception as e:  # 화면에 알리고 계속
            self.failed.emit(f"{type(e).__name__}: {e}")


class MainWindow(QMainWindow):
    progress_sig = Signal(object, dict)

    def __init__(self, engine: Engine | None = None):
        super().__init__()
        self.setWindowTitle(f"{paths.mmdd()} 척척이소장 4차 — 목적만 말하면 스스로 끝내는 비서")
        self.setMinimumSize(640, 480)  # 긴 글이 있어도 창을 이만큼까지 줄일 수 있음
        self.resize(1100, 760)
        self.engine = engine or Engine(progress=lambda t, i: self.progress_sig.emit(t, i))
        if engine is not None:
            self.engine.progress = lambda t, i: self.progress_sig.emit(t, i)
        self.progress_sig.connect(self.on_progress)
        self.current: checkpoint.Task | None = None
        self.threads: list[QThread] = []
        self.run_thread: QThread | None = None  # engine.run 이 도는 중인지 (두 번 실행 막기)
        self.run_started = 0.0
        self._build()
        self.refresh_all()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(60_000)  # 1분마다 계기판·한도대기 확인
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.update_clock)
        self.clock.start(1000)  # 실행 중 경과 시간

    # ─────────────── 화면 만들기 ───────────────
    def _build(self):
        root = QWidget()
        v = QVBoxLayout(root)
        top = QHBoxLayout()
        self.gauge = QLabel()
        self.gauge.setWordWrap(True)
        self.gauge.setFont(QFont("맑은 고딕", 10))
        self.mode = QLabel("🤝 대기 중")
        self.mode.setFont(QFont("맑은 고딕", 10, QFont.Bold))
        self.stop_btn = QPushButton("⏹ 전부 멈춤 (Ctrl+Alt+Q)")
        self.stop_btn.setStyleSheet("background:#c62828;color:white;font-weight:bold;padding:8px 14px;")
        self.stop_btn.clicked.connect(self.stop_all)
        QShortcut(QKeySequence("Ctrl+Alt+Q"), self, activated=self.stop_all)
        top.addWidget(self.mode)
        top.addWidget(self.gauge, 1)
        top.addWidget(self.stop_btn)
        v.addLayout(top)

        self.tabs = QTabWidget()
        v.addWidget(self.tabs, 1)
        self.tabs.addTab(self._tab_ask(), "① 맡기기")
        self.tabs.addTab(self._tab_progress(), "② 진행")
        self.tabs.addTab(self._tab_approve(), "③ 승인함")
        self.tabs.addTab(self._tab_log(), "④ 기록")
        self.setCentralWidget(root)

    def _tab_ask(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(wrap_label("목적만 말해 주세요. 예) \"다음 주 당구 레슨 쇼츠 홍보 준비해 줘\" · \"봇 성적 알려 줘\""))
        row = QHBoxLayout()
        row.addWidget(QLabel("프로젝트:"))
        self.project = QComboBox()
        self.project.setEditable(True)
        row.addWidget(self.project, 1)
        v.addLayout(row)
        self.goal = QTextEdit()
        self.goal.setPlaceholderText("여기에 목적을 적고 [맡기기]")
        self.goal.setFixedHeight(110)
        v.addWidget(self.goal)
        btn = QPushButton("맡기기 ▶")
        btn.setStyleSheet("font-weight:bold;padding:8px;")
        btn.clicked.connect(self.submit)
        v.addWidget(btn)
        self.answer = QPlainTextEdit()
        self.answer.setReadOnly(True)
        v.addWidget(self.answer, 1)
        return w

    def _tab_progress(self):
        w = QWidget()
        v = QVBoxLayout(w)
        self.prog_title = wrap_label("진행 중인 작업 없음")
        self.prog_title.setFont(QFont("맑은 고딕", 11, QFont.Bold))
        v.addWidget(self.prog_title)
        self.prog_info = QLabel("")
        self.prog_info.setWordWrap(True)
        v.addWidget(self.prog_info)
        self.run_state = wrap_label("⚪ 멈춰 있음")
        self.run_state.setFont(QFont("맑은 고딕", 10, QFont.Bold))
        v.addWidget(self.run_state)
        split = QSplitter(Qt.Vertical)
        self.step_list = QListWidget()
        self.step_list.setWordWrap(True)  # 긴 할 일도 옆으로 밀리지 않고 줄바꿈
        self.step_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.step_list.currentRowChanged.connect(self.show_step_result)
        split.addWidget(self.step_list)
        low = QSplitter(Qt.Horizontal)
        box1 = QWidget()
        b1v = QVBoxLayout(box1)
        b1v.setContentsMargins(0, 0, 0, 0)
        b1v.addWidget(QLabel("📄 단계 결과 (단계를 누르면 그 결과가 보여요)"))
        self.result_view = QPlainTextEdit()
        self.result_view.setReadOnly(True)
        b1v.addWidget(self.result_view)
        box2 = QWidget()
        b2v = QVBoxLayout(box2)
        b2v.setContentsMargins(0, 0, 0, 0)
        b2v.addWidget(QLabel("🕒 실행 로그 (지금 무엇을 하는지)"))
        self.run_log = QPlainTextEdit()
        self.run_log.setReadOnly(True)
        b2v.addWidget(self.run_log)
        low.addWidget(box1)
        low.addWidget(box2)
        split.addWidget(low)
        split.setSizes([260, 320])
        v.addWidget(split, 1)
        row = QHBoxLayout()
        b1 = QPushButton("선택한 단계까지만 하고 멈춤")
        b1.clicked.connect(self.stop_after_selected)
        self.resume_btn = QPushButton("▶ 이어서 하기")
        self.resume_btn.clicked.connect(self.resume_current)
        b3 = QPushButton("보고서 열기")
        b3.clicked.connect(self.open_report)
        for b in (b1, self.resume_btn, b3):
            row.addWidget(b)
        v.addLayout(row)
        return w

    def _tab_approve(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(wrap_label("💡 사람 확인이 필요한 작업입니다. 무엇을·어디에·되돌릴 수 있는지 읽고 누르세요."))
        self.approve_list = QListWidget()
        self.approve_list.currentRowChanged.connect(self.show_preview)
        v.addWidget(self.approve_list, 1)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        v.addWidget(self.preview, 2)
        row = QHBoxLayout()
        self.start_btn = QPushButton("✅ 시작")
        self.start_btn.clicked.connect(self.approve_selected)
        self.confirm_btn = QPushButton("⚠️ 정말 시작 (되돌릴 수 없음)")
        self.confirm_btn.setVisible(False)
        self.confirm_btn.clicked.connect(self.confirm_irreversible)
        self.answer_btn = QPushButton("❓ 질문에 답하기")
        self.answer_btn.clicked.connect(self.answer_question)
        drop = QPushButton("🗑 버리기")
        drop.clicked.connect(self.discard_selected)
        for b in (self.start_btn, self.confirm_btn, self.answer_btn, drop):
            row.addWidget(b)
        v.addLayout(row)
        return w

    def _tab_log(self):
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        r = QPushButton("새로 고침")
        r.clicked.connect(self.refresh_log)
        u = QPushButton("↩ 선택한 작업 되돌리기")
        u.clicked.connect(self.undo_selected)
        row.addWidget(r)
        row.addWidget(u)
        row.addStretch(1)
        v.addLayout(row)
        self.log = QTableWidget(0, len(guard.AUDIT_FIELDS))
        self.log.setHorizontalHeaderLabels(guard.AUDIT_FIELDS)
        v.addWidget(self.log, 1)
        return w

    # ─────────────── 동작 ───────────────
    def submit(self):
        text = self.goal.toPlainText().strip()
        if not text:
            return
        project = self.project.currentText().strip() or "기본"
        kind, val = nlu.route(text)
        if kind == "fast":
            self.set_mode("🤝 보조 — 빠른 길 (두뇌 0회)")
            r = self.engine.run_fast(val, original=text)
            if r["kind"] == "confirm":
                if not self.confirm_dialog(r["text"], r.get("irreversible")):
                    self.say("취소했어요.")
                    return
                r = self.engine.run_fast(val, confirmed=True, original=text)
            self.say(f"[{val}] {r.get('text', '')}")
            self.refresh_all()
            return
        self.set_mode("💡 계획 세우는 중…")
        self.say(f"계획을 세우는 중: {text}")
        self.engine.reset_stop()
        self.run_bg(self.engine.create_task, (text, project), self.after_plan)

    def after_plan(self, task):
        self.current = task
        self.refresh_all()
        if task.status == "거절":
            self.say(f"⛔ 하지 않을게요: {task.reason}")
        elif task.status == "막힘":
            self.say(f"⛔ 막힘: {task.reason}")
        elif task.status == "승인대기":
            self.say("💡 확인이 필요한 단계가 있어요. [③ 승인함]에서 계획을 보고 [시작]을 눌러 주세요.\n\n"
                     + planner.preview(task.plan))
            self.tabs.setCurrentIndex(2)
        elif task.status == "진행":
            self.say("⚡ 모두 자동 단계라 바로 시작합니다.\n\n" + planner.preview(task.plan))
            self.start_run(task)
        else:
            self.say(f"상태: {task.status} {task.reason}")
        self.set_mode("🤝 대기 중")

    def is_running(self) -> bool:
        return self.run_thread is not None and self.run_thread.isRunning()

    def resume_current(self):
        """[이어서 하기]: 누르면 무슨 일이 일어나는지 반드시 로그에 남긴다."""
        self.tabs.setCurrentIndex(1)
        if not self.current:
            self.log_line("이어서 할 작업이 없어요. [① 맡기기]에서 새로 맡겨 주세요.")
            return
        if self.is_running():
            self.log_line(f"⚠️ 이미 실행 중입니다 ({self.current.step + 1}단계). 두 번 돌리지 않아요. 끝날 때까지 기다려 주세요.")
            return
        st = self.current.status
        if st in ("완료", "부분완료"):
            self.log_line(f"이 작업은 이미 '{st}'이라 이어서 할 단계가 없어요. [보고서 열기]로 결과를 보세요.")
            return
        if st == "승인대기":
            self.log_line("아직 승인 전이에요. [③ 승인함]에서 [시작]을 눌러 주세요.")
            return
        self.start_run(self.current)

    def start_run(self, task):
        if task.status not in ("진행", "중지", "한도대기", "막힘"):
            self.say(f"실행할 수 없는 상태: {task.status}")
            self.log_line(f"실행할 수 없는 상태: {task.status}")
            return
        if self.is_running():
            self.log_line("⚠️ 다른 작업이 실행 중이라 지금은 시작하지 않아요.")
            return
        if self.current is None or self.current.id != task.id or not self.run_log.toPlainText():
            self.run_log.clear()
            self.result_view.clear()
        self.current = task
        self.engine.reset_stop()
        self.set_mode("⚡ 행동 — 작업 실행 중")
        self.tabs.setCurrentIndex(1)
        self.log_line(f"실행 요청 → {min(task.step + 1, len(task.steps))}/{len(task.steps)}단계부터 (지금 상태: {task.status})")
        self.show_task(task)
        self.run_started = time.time()
        self.run_thread = self.run_bg(self.engine.run, (task,), self.after_run)
        self.resume_btn.setEnabled(False)
        self.resume_btn.setText("⏳ 실행 중…")
        self.update_clock()

    def after_run(self, task):
        self.resume_btn.setEnabled(True)
        self.resume_btn.setText("▶ 이어서 하기")
        self.show_task(task)
        self.refresh_all()
        self.set_mode("🤝 대기 중")
        took = time.time() - self.run_started if self.run_started else 0
        self.run_started = 0.0
        self.log_line(f"■ 실행 끝: [{task.status}] {task.reason}  (이번 실행 {took:.0f}초, 두뇌 호출 누적 {task.ai_calls}회)")
        self.update_clock()
        self.say(f"작업 {task.status}: {task.goal[:60]}  {task.reason}")
        if task.status in ("완료", "부분완료"):
            self.open_report()
        else:
            self.show_reason(task)

    def show_reason(self, task):
        """막힘·중지 이유 전체를 결과 칸에 줄바꿈해서 보여 준다 (위 한 줄에는 줄여서)."""
        if task.status in ("막힘", "중지", "한도대기") and task.reason:
            icon = {"막힘": "⛔", "중지": "⏸", "한도대기": "⏳"}[task.status]
            self.result_view.setPlainText(f"{icon} {task.status} 이유\n" + "─" * 30 + "\n"
                                          + task.reason.replace(", ", ",\n").replace(". ", ".\n"))

    def update_clock(self):
        if self.is_running() and self.run_started:
            sec = int(time.time() - self.run_started)
            step = f" · {self.current.step + 1}/{len(self.current.steps)}단계 작업 중" if self.current else ""
            self.run_state.setText(f"🟢 실행 중 {sec // 60}:{sec % 60:02d} 경과{step} — 멈추려면 [전부 멈춤]")
        elif self.current:
            st = self.current.status
            hint = {"중지": "⏸ 멈춤 — [이어서 하기]를 누르면 다음 단계부터",
                    "막힘": "⛔ 막힘 — 설정을 고친 뒤 [이어서 하기]",
                    "한도대기": "⏳ 한도 대기 — 시간이 되면 자동으로 이어서",
                    "완료": "✅ 완료 — 아래에 보고서",
                    "부분완료": "🟡 부분 완료 — 아래에 보고서"}.get(st, f"⚪ {st}")
            self.run_state.setText(hint)
        else:
            self.run_state.setText("⚪ 멈춰 있음")

    def log_line(self, text):
        self.run_log.appendPlainText(f"{datetime.now():%H:%M:%S}  {text}")

    def run_bg(self, fn, args, done):
        th = QThread(self)
        wk = Worker(fn, *args)
        wk.moveToThread(th)
        th.started.connect(wk.run)
        wk.finished.connect(done)
        wk.failed.connect(lambda m: (self.say(f"오류: {m}"), self.log_line(f"❌ 오류: {m}"),
                                     self.set_mode("🤝 대기 중"), self.resume_btn.setEnabled(True),
                                     self.resume_btn.setText("▶ 이어서 하기")))
        wk.finished.connect(th.quit)
        wk.failed.connect(th.quit)
        th.finished.connect(lambda: self.threads.remove(th) if th in self.threads else None)
        th._worker = wk  # 참조 유지
        self.threads.append(th)
        th.start()
        return th

    def on_progress(self, task, info):
        self.show_task(task, info)
        self.refresh_gauge()
        self.log_line(info.get("메시지", ""))
        if info.get("결과"):
            self.result_view.setPlainText(info["결과"])
        if info.get("보고서"):
            self.show_report_file(Path(info["보고서"]))
        self.update_clock()

    def show_task(self, task, info=None):
        info = info or {}
        self.prog_title.setText(f"[{task.status}] {task.plan.get('목표') or task.goal}")
        self.prog_info.setText(
            f"지금 {min(task.step + 1, len(task.steps))}/{len(task.steps)}단계 · 남은 {max(0, len(task.steps) - task.step)}단계 · "
            f"두뇌 호출 {task.ai_calls}회 · {short(info.get('메시지', task.reason))}")
        row = self.step_list.currentRow()
        self.step_list.blockSignals(True)
        self.step_list.clear()
        for s in task.steps:
            icon = STATUS_ICON.get(s.get("상태"), "⬜")
            outs = f"\n      → {', '.join(s.get('결과물'))}" if s.get("결과물") else ""
            it = QListWidgetItem(f"{icon} {s['번호']}. {s['등급']} {s['할일']}\n      도구: {', '.join(s['도구'])}{outs}")
            self.step_list.addItem(it)
        if 0 <= row < self.step_list.count():
            self.step_list.setCurrentRow(row)
        self.step_list.blockSignals(False)
        if self.current is task:
            self.update_clock()

    def show_step_result(self, row):
        t = self.current
        if not t or not (0 <= row < len(t.steps)):
            return
        s = t.steps[row]
        res = [r for r in t.results if r.get("단계") == s["번호"]]
        head = f"{s['번호']}단계: {s['할일']}  (상태: {s.get('상태', '대기')})\n" + "─" * 30 + "\n"
        if res:
            body = "\n\n".join(result_text(r) for r in res)
        elif s.get("상태") == "진행":
            body = "지금 실행 중이에요. 끝나면 여기에 결과가 나옵니다."
        else:
            body = "아직 실행하지 않은 단계예요."
        self.result_view.setPlainText(head + body)

    def stop_after_selected(self):
        if not self.current:
            return
        row = self.step_list.currentRow()
        if row < 0:
            self.say("멈출 단계를 먼저 고르세요.")
            return
        self.current.stop_after_step = row + 1
        self.current.save()
        self.say(f"{row + 1}단계까지만 하고 멈춥니다.")

    def open_report(self):
        if not self.current:
            self.log_line("보고서를 볼 작업이 없어요.")
            return
        reps = sorted(self.current.dir.glob("*_작업보고.md"))
        if not reps:
            self.log_line("아직 보고서가 없어요. 작업이 끝나면 자동으로 만들어집니다.")
            return
        self.show_report_file(reps[-1])

    def show_report_file(self, p: Path):
        try:
            self.result_view.setPlainText(f"📋 보고서: {p}\n\n" + p.read_text(encoding="utf-8"))
            self.tabs.setCurrentIndex(1)
        except OSError as e:
            self.log_line(f"보고서 읽기 실패: {e}")

    # 승인함
    def waiting(self):
        return [t for t in checkpoint.unfinished() if t.status == "승인대기"]

    def refresh_approve(self):
        self.approve_tasks = self.waiting()
        self.approve_list.clear()
        for t in self.approve_tasks:
            q = " ❓질문" if t.plan.get("질문") else ""
            warn = " ⚠️되돌릴 수 없음" if t.plan.get("되돌릴수없음") else ""
            self.approve_list.addItem(f"{t.id} · {t.goal[:50]}{q}{warn}")
        self.preview.clear()
        self.confirm_btn.setVisible(False)

    def selected_approve(self):
        i = self.approve_list.currentRow()
        return self.approve_tasks[i] if 0 <= i < len(self.approve_tasks) else None

    def show_preview(self, *_):
        t = self.selected_approve()
        self.confirm_btn.setVisible(False)
        if not t:
            return
        text = planner.preview(t.plan)
        if t.plan.get("질문"):
            q = t.plan["질문"]
            text = f"❓ {q.get('내용', q) if isinstance(q, dict) else q}\n보기: {q.get('보기', '') if isinstance(q, dict) else ''}\n\n" + text
        self.preview.setPlainText(text)

    def approve_selected(self):
        t = self.selected_approve()
        if not t:
            return
        if t.plan.get("질문"):
            self.say("먼저 질문에 답해 주세요.")
            return
        if t.plan.get("되돌릴수없음"):
            # 19: 습관처럼 누르지 않게 두 번째 버튼은 3초 뒤에 켜진다
            self.confirm_btn.setVisible(True)
            self.confirm_btn.setEnabled(False)
            QTimer.singleShot(3000, lambda: self.confirm_btn.setEnabled(True))
            self.preview.appendPlainText("\n⚠️ 되돌릴 수 없는 단계가 있어요. 3초 뒤 [정말 시작]을 한 번 더 눌러 주세요.")
            return
        self._go(t)

    def confirm_irreversible(self):
        t = self.selected_approve()
        if t:
            self.confirm_btn.setVisible(False)
            self._go(t)

    def _go(self, t):
        self.engine.approve(t)
        self.refresh_approve()
        self.start_run(t)

    def answer_question(self):
        t = self.selected_approve()
        if not t or not t.plan.get("질문"):
            return
        q = t.plan["질문"]
        opts = q.get("보기", []) if isinstance(q, dict) else []
        if opts:
            ans, ok = QInputDialog.getItem(self, "질문", str(q.get("내용", "")), [str(o) for o in opts], 0, True)
        else:
            ans, ok = QInputDialog.getText(self, "질문", str(q))
        if ok and ans:
            self.run_bg(self.engine.answer_question, (t, ans), self.after_plan)

    def discard_selected(self):
        t = self.selected_approve()
        if t:
            self.engine.discard(t)
            self.refresh_approve()

    # 기록
    def refresh_log(self):
        rows = guard.read_audit()
        self.log.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, k in enumerate(guard.AUDIT_FIELDS):
                self.log.setItem(r, c, QTableWidgetItem(row.get(k, "")))
        self.log.scrollToBottom()

    def undo_selected(self):
        r = self.log.currentRow()
        tid = self.log.item(r, 1).text() if r >= 0 and self.log.item(r, 1) else ""
        task = next((t for t in checkpoint.all_tasks() if t.id == tid), None)
        if not task:
            self.say("되돌릴 작업 줄(작업ID가 있는 줄)을 고르세요.")
            return
        if self.confirm_dialog(f"작업 {tid}의 파일 이동·이름 변경을 되돌릴까요?", False):
            self.say("\n".join(self.engine.undo(task)))
            self.refresh_log()

    # 공통
    def stop_all(self):
        self.engine.stop_all()
        if self.is_running():
            self.log_line("⏹ [전부 멈춤] 눌림 → 지금 단계를 끊고 상태를 저장하는 중…")
        self.set_mode("⏹ 전부 멈춤 — 상태 저장됨")
        self.say("⏹ 전부 멈췄어요. 상태를 저장했습니다. [② 진행]에서 [이어서 하기]로 다시 시작할 수 있어요.")

    def confirm_dialog(self, text, irreversible) -> bool:
        msg = text + ("\n\n⚠️ 되돌릴 수 없는 일입니다." if irreversible else "")
        return QMessageBox.question(self, "확인", msg) == QMessageBox.Yes

    def say(self, text):
        self.answer.appendPlainText(text + "\n")

    def set_mode(self, text):
        self.mode.setText(text)

    def refresh_gauge(self):
        self.gauge.setText(usage.summary(self.engine.limits))

    def refresh_projects(self):
        cur = self.project.currentText() or "기본"
        names = sorted({p.name for p in paths.projects_dir().glob("*") if p.is_dir()} | {"기본"})
        self.project.clear()
        self.project.addItems(names)
        self.project.setCurrentText(cur)

    def refresh_all(self):
        self.refresh_gauge()
        self.refresh_projects()
        self.refresh_approve()
        self.refresh_log()

    def tick(self):
        self.refresh_gauge()
        if any(th.isRunning() for th in self.threads):
            return
        due = self.engine.due_waiting()
        if due:
            self.say(f"한도 대기가 끝난 작업을 이어서 합니다: {due[0].goal[:50]}")
            self.start_run(due[0])

    def ask_unfinished(self):
        """12: 켤 때 끝나지 않은 작업 묻기."""
        for t in checkpoint.unfinished():
            if t.status == "승인대기":
                continue
            box = QMessageBox(self)
            box.setWindowTitle("끝나지 않은 작업")
            box.setText(f"[{t.status}] {t.goal[:80]}\n{t.step}/{len(t.steps)}단계까지 끝남. {t.reason}")
            go = box.addButton("이어서", QMessageBox.AcceptRole)
            drop = box.addButton("버리기", QMessageBox.DestructiveRole)
            box.addButton("나중에", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() is go:
                if t.status == "진행":
                    t.status = "중지"
                self.start_run(t)
                break
            if box.clickedButton() is drop:
                self.engine.discard(t)
        if self.current is None:  # [나중에] 를 눌러도 [② 진행]에 보이게 해 두면 [이어서 하기]로 바로 시작 가능
            left = [t for t in checkpoint.unfinished() if t.status != "승인대기"]
            if left:
                self.current = left[0]
                self.show_task(left[0])
                self.show_reason(left[0])
                self.log_line(f"끝나지 않은 작업이 있어요: [{left[0].status}] {left[0].goal[:50]} — "
                              f"[이어서 하기]를 누르면 {left[0].step + 1}단계부터 합니다.")
                self.update_clock()
        self.refresh_all()


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("맑은 고딕", 10))
    w = MainWindow()
    w.show()
    QTimer.singleShot(300, w.ask_unfinished)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
