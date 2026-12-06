"""1206 척척이소장 4차 (4-A 뼈대) — 화면.

실행: 1206_척척이소장4차_START.bat  (또는  python 1206_척척이소장4차.py)
탭: 맡기기 · 진행 · 승인함 · 기록
맨 위: 사용량 계기판(21) + 빨간 [전부 멈춤] (Ctrl+Alt+Q)
켤 때: 끝나지 않은 작업 → [이어서] [버리기] [나중에]  (12)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QObject, QThread, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QFont, QKeySequence, QShortcut  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QComboBox, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
    QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from chuk_agent import checkpoint, guard, nlu, paths, planner, usage  # noqa: E402
from chuk_agent.engine import Engine  # noqa: E402

STATUS_ICON = {"대기": "⬜", "진행": "▶️", "완료": "✅", "막힘": "⛔"}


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
        self.resize(1100, 760)
        self.engine = engine or Engine(progress=lambda t, i: self.progress_sig.emit(t, i))
        if engine is not None:
            self.engine.progress = lambda t, i: self.progress_sig.emit(t, i)
        self.progress_sig.connect(self.on_progress)
        self.current: checkpoint.Task | None = None
        self.threads: list[QThread] = []
        self._build()
        self.refresh_all()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(60_000)  # 1분마다 계기판·한도대기 확인

    # ─────────────── 화면 만들기 ───────────────
    def _build(self):
        root = QWidget()
        v = QVBoxLayout(root)
        top = QHBoxLayout()
        self.gauge = QLabel()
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
        v.addWidget(QLabel("목적만 말해 주세요. 예) \"다음 주 당구 레슨 쇼츠 홍보 준비해 줘\" · \"봇 성적 알려 줘\""))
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
        self.prog_title = QLabel("진행 중인 작업 없음")
        self.prog_title.setFont(QFont("맑은 고딕", 11, QFont.Bold))
        v.addWidget(self.prog_title)
        self.prog_info = QLabel("")
        v.addWidget(self.prog_info)
        self.step_list = QListWidget()
        v.addWidget(self.step_list, 1)
        row = QHBoxLayout()
        b1 = QPushButton("선택한 단계까지만 하고 멈춤")
        b1.clicked.connect(self.stop_after_selected)
        b2 = QPushButton("이어서 하기")
        b2.clicked.connect(lambda: self.current and self.start_run(self.current))
        b3 = QPushButton("보고서 열기")
        b3.clicked.connect(self.open_report)
        for b in (b1, b2, b3):
            row.addWidget(b)
        v.addLayout(row)
        return w

    def _tab_approve(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("💡 사람 확인이 필요한 작업입니다. 무엇을·어디에·되돌릴 수 있는지 읽고 누르세요."))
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

    def start_run(self, task):
        if task.status not in ("진행", "중지", "한도대기", "막힘"):
            self.say(f"실행할 수 없는 상태: {task.status}")
            return
        self.current = task
        self.engine.reset_stop()
        self.set_mode("⚡ 행동 — 작업 실행 중")
        self.tabs.setCurrentIndex(1)
        self.show_task(task)
        self.run_bg(self.engine.run, (task,), self.after_run)

    def after_run(self, task):
        self.show_task(task)
        self.refresh_all()
        self.set_mode("🤝 대기 중")
        self.say(f"작업 {task.status}: {task.goal[:60]}  {task.reason}")

    def run_bg(self, fn, args, done):
        th = QThread(self)
        wk = Worker(fn, *args)
        wk.moveToThread(th)
        th.started.connect(wk.run)
        wk.finished.connect(done)
        wk.failed.connect(lambda m: (self.say(f"오류: {m}"), self.set_mode("🤝 대기 중")))
        wk.finished.connect(th.quit)
        wk.failed.connect(th.quit)
        th.finished.connect(lambda: self.threads.remove(th) if th in self.threads else None)
        th._worker = wk  # 참조 유지
        self.threads.append(th)
        th.start()

    def on_progress(self, task, info):
        self.show_task(task, info)
        self.refresh_gauge()

    def show_task(self, task, info=None):
        info = info or {}
        self.prog_title.setText(f"[{task.status}] {task.plan.get('목표') or task.goal}")
        self.prog_info.setText(
            f"지금 {min(task.step + 1, len(task.steps))}/{len(task.steps)}단계 · 남은 {max(0, len(task.steps) - task.step)}단계 · "
            f"두뇌 호출 {task.ai_calls}회 · {info.get('메시지', task.reason)}")
        self.step_list.clear()
        for s in task.steps:
            icon = STATUS_ICON.get(s.get("상태"), "⬜")
            it = QListWidgetItem(f"{icon} {s['번호']}. {s['등급']} {s['할일']}  [{', '.join(s['도구'])}]  → {', '.join(s.get('결과물') or [])}")
            self.step_list.addItem(it)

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
        if self.current:
            reps = sorted(self.current.dir.glob("*_작업보고.md"))
            if reps:
                self.say(reps[-1].read_text(encoding="utf-8"))
                self.tabs.setCurrentIndex(0)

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
