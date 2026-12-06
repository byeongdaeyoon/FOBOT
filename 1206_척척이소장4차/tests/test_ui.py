"""화면 시험 (시험 4·5·19·29): 창이 열리고, 빠른 길·계획·승인·3초 버튼·실행이 화면에서 동작하는지.

실행: QT_QPA_PLATFORM=offscreen python -m unittest tests.test_ui -v
"""
from __future__ import annotations

import importlib.util
import os
import sys
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from chuk_agent import brain as B  # noqa: E402
from chuk_agent import config  # noqa: E402
from chuk_agent.engine import Engine  # noqa: E402
from tests.test_4a import Base, make_responder  # noqa: E402

spec = importlib.util.spec_from_file_location("app", ROOT / "1206_척척이소장4차.py")
app_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app_mod)
APP = QApplication.instance() or QApplication(sys.argv)


def wait_until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        APP.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


class UITest(Base):
    def window(self, steps):
        fb = B.FakeBrain(config.load("한도.json"), make_responder(steps))
        w = app_mod.MainWindow(Engine(brain=fb))
        w.show()
        return w, fb

    def test_빠른길과_자동작업(self):
        w, fb = self.window([{"할일": "보고서", "도구": ["파일쓰기"], "결과물": ["a.md"]}])
        w.goal.setPlainText("봇 성적 알려 줘")
        w.submit()
        self.assertIn("봇 성적", w.answer.toPlainText())
        self.assertEqual(len(fb.calls), 0)
        w.goal.setPlainText("보고서 써 줘")
        w.submit()
        self.assertTrue(wait_until(lambda: w.current is not None and w.current.status == "완료"))
        self.assertTrue(wait_until(lambda: not w.is_running() and "실행 끝" in w.run_log.toPlainText()))
        self.assertIn("✅", w.step_list.item(0).text())
        self.assertIn("두뇌 호출", w.gauge.text())
        w.grab().save(str(self.tmp / "ui_run.png"))
        w.close()

    def test_되돌릴수없는_승인은_3초뒤(self):
        steps = [{"할일": "선물봇 켜기", "도구": ["선물봇켜기"]}]
        w, fb = self.window(steps)
        w.goal.setPlainText("가상 선물봇 실행해 둬")
        w.submit()
        self.assertTrue(wait_until(lambda: w.approve_list.count() == 1))
        self.assertEqual(w.tabs.currentIndex(), 2)
        w.approve_list.setCurrentRow(0)
        self.assertIn("되돌릴 수 없음", w.preview.toPlainText())
        w.start_btn.click()
        self.assertTrue(w.confirm_btn.isVisible())
        self.assertFalse(w.confirm_btn.isEnabled())
        self.assertFalse(wait_until(lambda: w.confirm_btn.isEnabled(), timeout=2.5))
        self.assertTrue(wait_until(lambda: w.confirm_btn.isEnabled(), timeout=1.5))
        w.grab().save(str(self.tmp / "ui_approve.png"))
        os.environ["CHUK_UI_SHOT"] = str(self.tmp / "ui_approve.png")
        w.confirm_btn.click()
        # 선물봇 bat 경로가 없으므로 '설정 필요'로 막힘 (추측 실행 안 함)
        self.assertTrue(wait_until(lambda: w.current and w.current.status in ("막힘", "완료")))
        self.assertEqual(w.current.status, "막힘")
        self.assertIn("설정 필요", w.current.reason)
        w.close()

    def test_이어서하기_로그와_두번실행_막기(self):
        def slow(num, prompt, brain, cwd):
            time.sleep(0.6)
            return None
        steps = [{"할일": "첫째 정리", "도구": ["파일쓰기"], "결과물": ["a.md"]},
                 {"할일": "둘째 정리", "도구": ["파일쓰기"], "결과물": ["b.md"]}]
        fb = B.FakeBrain(config.load("한도.json"), make_responder(steps, on_step=slow))
        w = app_mod.MainWindow(Engine(brain=fb))
        w.show()
        w.goal.setPlainText("보고서 두 개 써 줘")
        w.submit()
        self.assertTrue(wait_until(lambda: w.is_running()))
        self.assertIn("실행 중", w.run_state.text())
        w.resume_current()  # 실행 중에 또 누름 → 두 번 돌지 않음
        self.assertIn("이미 실행 중", w.run_log.toPlainText())
        self.assertTrue(wait_until(lambda: w.current.status == "완료", timeout=8))
        self.assertTrue(wait_until(lambda: not w.is_running() and "실행 끝" in w.run_log.toPlainText()))
        log = w.run_log.toPlainText()
        for want in ("1단계 시작: 첫째 정리", "1단계 완료", "2단계 시작: 둘째 정리", "작업 완료", "실행 끝"):
            self.assertIn(want, log)
        self.assertEqual(log.count("1단계 시작"), 1)
        self.assertIn("작업 보고", w.result_view.toPlainText())  # 끝나면 보고서 자동 표시
        w.step_list.setCurrentRow(0)
        self.assertIn("a.md", w.result_view.toPlainText())
        w.resume_current()
        self.assertIn("이어서 할 단계가 없어요", w.run_log.toPlainText())
        w.grab().save(str(self.tmp / "ui_progress.png"))
        os.environ["CHUK_UI_PROGRESS"] = str(self.tmp / "ui_progress.png")
        w.close()

    def test_멈춘_작업_이어서_로그(self):
        steps = [{"할일": "첫째", "도구": ["파일쓰기"], "결과물": ["a.md"]},
                 {"할일": "둘째", "도구": ["파일쓰기"], "결과물": ["b.md"]}]
        w, fb = self.window(steps)
        t = w.engine.create_task("두 개 써 줘")
        t.stop_after_step = 1
        t.save()
        w.start_run(t)
        self.assertTrue(wait_until(lambda: t.status == "중지" and not w.is_running()))
        self.assertIn("멈춤", w.run_log.toPlainText())
        w.resume_current()
        self.assertTrue(wait_until(lambda: "이어서 시작: 2단계부터" in w.run_log.toPlainText()))
        self.assertTrue(wait_until(lambda: t.status == "완료"))
        w.close()

    def test_긴_글이어도_창을_좁힐_수_있음(self):
        steps = [{"할일": "아주 긴 할 일 " * 40, "도구": ["파일쓰기"], "결과물": ["a.md"]}]
        w, fb = self.window(steps)
        t = w.engine.create_task("긴 목표 " * 60)
        t.status, t.reason = "막힘", "아주 긴 막힘 이유, " * 80
        w.current = t
        w.show_task(t, {"메시지": t.reason})
        w.show_reason(t)
        APP.processEvents()
        self.assertLessEqual(w.minimumSizeHint().width(), 800)
        w.resize(700, 600)
        APP.processEvents()
        self.assertLessEqual(w.width(), 800)
        self.assertIn("막힘 이유", w.result_view.toPlainText())
        self.assertLessEqual(len(w.prog_info.text()), 260)
        w.tabs.setCurrentIndex(1)
        APP.processEvents()
        w.grab().save(str(self.tmp / "ui_narrow.png"))
        os.environ["CHUK_UI_NARROW"] = str(self.tmp / "ui_narrow.png")
        w.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
