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
        self.assertIn("설정 필요", w.answer.toPlainText())
        self.assertEqual(len(fb.calls), 0)
        w.goal.setPlainText("보고서 써 줘")
        w.submit()
        self.assertTrue(wait_until(lambda: w.current is not None and w.current.status == "완료"))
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
