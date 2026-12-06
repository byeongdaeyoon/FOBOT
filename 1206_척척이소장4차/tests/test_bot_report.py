"""2차 봇 성적 (내장) 시험 — 지시서 2차 7장 방식, 4차 경로 규칙.

실제 1205 CSV 가 없으므로 같은 계산 규칙을 만족하는 가짜 CSV 로 확인한다.
"""
from __future__ import annotations

import csv
import json
import os
import time
import unittest
from datetime import datetime

from chuk_agent import bot_report, guard, paths
from tests.test_4a import Base, make_responder


def write_rr(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["청산시각", "트랙", "심볼", "방향", "ROI%", "사유", "진입시각", "최고ROI"])
        w.writerows(rows)


class T_봇성적(Base):
    def setUp(self):
        super().setUp()
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        d = self.botcsv / "업리치"
        d.mkdir()
        # H TPSL90: 4건 · 1승 3패 · RR 0.25 · 승률 25 · EV -55
        write_rr(d / "uprich_squeeze_rr.csv", [
            [now, "H TPSL90", "BTC", "롱", "20", "TP", f"{now}:01", "25"],
            [now, "H TPSL90", "ETH", "숏", "-80", "SL", f"{now}:02", "5"],
            [now, "H TPSL90", "SOL", "롱", "-80", "SL", f"{now}:03", "3"],
            [now, "H TPSL90", "XRP", "롱", "-80", "ST", f"{now}:04", "30"],
        ])
        # 통합6: S·K 가 같은 ETH 거래를 똑같이 찍음 → 합계에서는 1건
        write_rr(self.botcsv / "integrated_1205_rr.csv", [
            [now, "S 스퀴즈원본", "ETH", "롱", "46.44", "TP", f"{now}:10", "50"],
            [now, "K 스퀴즈손절60", "ETH", "롱", "46.44", "TP", f"{now}:10", "50"],
            [now, "S 스퀴즈원본", "BTC", "숏", "-10", "SL", f"{now}:11", "2"],
        ])
        (self.botcsv / "깨진_rr.csv").write_text("", encoding="utf-8")
        old = self.botcsv / "옛날백업_rr.csv"
        write_rr(old, [[now, "X", "BTC", "롱", "99", "TP", f"{now}:20", "99"]])
        t = time.time() - 30 * 86400
        os.utime(old, (t, t))  # 7일 지난 파일은 건너뜀
        (self.botcsv / "uprich_rr_open.json").write_text(json.dumps({"pos": [["H", "DOGE", "롱", 12.5], ["H", "ADA", "숏", -7]]}), encoding="utf-8")

    def test_핵심3_계산과_중복제거(self):
        before = {f: f.stat().st_mtime_ns for f in self.botcsv.rglob("*") if f.is_file()}
        r = bot_report.run("오늘", policy=guard.PathPolicy())
        self.assertTrue(r["ok"], r["text"])
        h = r["bots"]["uprich_squeeze"]
        self.assertEqual(h["청산"], 4)
        self.assertAlmostEqual(h["EV"], -55.0)
        self.assertAlmostEqual(h["RR"], 0.25)
        self.assertAlmostEqual(h["승률"], 25.0)
        self.assertEqual(r["bots"]["integrated_1205"]["청산"], 2)  # S·K 중복 1건
        self.assertIn("🟡 보류", r["text"])  # 30건 미만
        self.assertIn("읽기 실패: 깨진_rr.csv", r["text"])
        self.assertIn("DOGE", r["text"])
        self.assertIn("손절 폭을", r["text"])  # ③ 부적정이 1순위
        self.assertIn(f"[읽은 폴더] {self.botcsv}", r["text"])
        self.assertIn("rr.csv 4개", r["text"])  # 기본 1 + 업리치·통합·깨진 (옛날백업은 빠짐)
        self.assertIn("보유 1개", r["text"])
        self.assertIn("오래된 파일 1개 건너뜀", r["text"])
        self.assertIn("업리치 1개", r["text"])
        self.assertNotIn("옛날백업", r["text"])
        md = [f for f in r["files"] if f.endswith(".md")][0]
        self.assertTrue(md.startswith(str(paths.home() / "봇성적")))
        with open(md, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("K 스퀴즈손절60", text)  # 트랙별 상세에는 따로
        after = {f: f.stat().st_mtime_ns for f in self.botcsv.rglob("*") if f.is_file()}
        self.assertEqual(before, after)  # 선물봇 csv 는 읽기만

    def test_기간_나누기와_날짜_모양(self):
        old = "2025-01-02 10:00"
        write_rr(self.botcsv / "피보_rr.csv", [
            [datetime.now().strftime("%m-%d %H:%M"), "A", "BTC", "롱", "10", "TP", "e1", "12"],   # 오늘 (연도 없음)
            [str(int(time.time())), "A", "ETH", "롱", "-5", "SL", "e2", "1"],                       # 오늘 (유닉스 시각)
            [old, "A", "SOL", "롱", "30", "TP", "e3", "40"],                                        # 오래됨
            ["20:56:50", "A", "XRP", "숏", "7", "TP", "e4", "9"],                                   # 날짜 모름
        ])
        today = bot_report.run("오늘", policy=guard.PathPolicy(), save=False)
        week = bot_report.run("1주", policy=guard.PathPolicy(), save=False)
        allp = bot_report.run("전체", policy=guard.PathPolicy(), save=False)
        self.assertEqual(today["bots"]["피보"]["청산"], 2)
        self.assertEqual(week["bots"]["피보"]["청산"], 2)
        self.assertEqual(allp["bots"]["피보"]["청산"], 4)  # 전체는 날짜 상관없이 다
        self.assertIn("날짜를 못 읽어 '오늘'에서 뺀 거래: 피보 1건", today["text"])
        self.assertIn("20:56:50", today["text"])  # 못 읽은 값 예시를 보여 줌
        self.assertNotIn("날짜를 못 읽어", allp["text"])

    def test_rr_없으면_알림(self):
        for f in self.botcsv.rglob("*_rr.csv"):
            f.unlink()
        r = bot_report.run("오늘", policy=guard.PathPolicy(), save=False)
        self.assertIn("rr.csv 0개", r["text"])
        self.assertIn("하나도 못 찾았어요", r["text"])

    def test_빠른길과_계획속_도구(self):
        eng, fb = self.engine(make_responder([]))
        r = eng.submit("봇 성적 알려 줘")
        self.assertEqual(r["kind"], "fast")
        self.assertIn("uprich_squeeze", r["text"])
        self.assertEqual(len(fb.calls), 0)

    def test_막힌_작업_이어서(self):
        steps = [{"할일": "봇 성적", "도구": ["봇성적"], "인자": {"기간": "오늘"}},
                 {"할일": "표", "도구": ["파일쓰기"], "결과물": ["표.md"]}]
        eng, _ = self.engine(make_responder(steps))
        t = eng.create_task("모든 봇 EV RR 승률 표로 정리해 줘")
        t.steps[0]["인자"] = {"기간": "오늘"}
        # 일부러 csv 폴더를 막아 막힘을 만든 뒤, 고치고 이어서
        real = self.botcsv
        (self.botcsv).rename(self.tmp / "임시")
        eng.run(t)
        self.assertEqual(t.status, "막힘")
        (self.tmp / "임시").rename(real)
        eng.run(t)
        self.assertEqual(t.status, "완료", t.reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)
