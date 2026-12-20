"""Testes do protótipo. Correr com: python -m unittest discover tests"""

import ctypes
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from driverdna.analysis import _count_lifts, analyse
from driverdna.demo import generate
from driverdna.recorder import LapAssembler
from driverdna.report import render
from driverdna.sources import lmu
from driverdna.storage import load_laps


class IRacingParsers(unittest.TestCase):
    def test_parsers(self):
        from driverdna.sources import iracing
        self.assertAlmostEqual(iracing._km("5.51 km"), 5510.0)
        self.assertAlmostEqual(iracing._km("2.20 mi"), 3540.5568)
        self.assertEqual(iracing._rpm("7250.000"), 7250.0)


class StructSizes(unittest.TestCase):
    """Os tamanhos têm de bater com o rF2State.h do plugin (Windows 64 bits)."""

    def test_sizes(self):
        self.assertEqual(ctypes.sizeof(lmu.rF2Wheel), 260)
        self.assertEqual(ctypes.sizeof(lmu.rF2VehicleTelemetry), 1888)
        self.assertEqual(ctypes.sizeof(lmu.rF2VehicleScoring), 584)
        self.assertEqual(ctypes.sizeof(lmu.rF2ScoringInfo), 548)


def _frame(t, lap, dist, ok=True):
    return {"t": t, "lap": lap, "dist": dist, "speed": 50.0, "throttle": 1.0, "brake": 0.0, "steer": 0.0,
            "gear": 5, "rpm": 7000.0, "fuel": 50.0 - t * 0.05, "ok": ok}


class Assembler(unittest.TestCase):
    META = {"sim": "iRacing", "car": "Carro", "car_class": "GT3", "track": "Pista", "track_length": 1000.0}

    def _drive(self, frames):
        out = []
        a = LapAssembler(lambda meta, s: out.append((meta, s)))
        for f in frames:
            a.push(f, self.META)
        return out

    def test_discards_partial_first_lap(self):
        frames = [_frame(i * 0.1, 1, 500 + i * 5) for i in range(100)]
        frames += [_frame(10 + i * 0.1, 2, i * 5) for i in range(201)]
        frames += [_frame(30.1, 3, 0.0)]
        laps = self._drive(frames)
        self.assertEqual(len(laps), 1)
        meta, _ = laps[0]
        self.assertEqual(meta["lap_number"], 2)
        self.assertAlmostEqual(meta["lap_time"], 20.1, places=2)
        self.assertAlmostEqual(meta["fuel_used"], 1.0, places=2)
        self.assertTrue(meta["valid"])

    def test_marks_offtrack_lap_invalid(self):
        frames = [_frame(0, 1, 0)]
        frames += [_frame(1 + i * 0.1, 2, i * 5, ok=(i != 50)) for i in range(201)]
        frames += [_frame(30, 3, 0)]
        self.assertFalse(self._drive(frames)[0][0]["valid"])


class Lifts(unittest.TestCase):
    def test_one_long_lift_counts_once(self):
        up, down = np.linspace(0, 1, 30), np.linspace(1, 0, 30)
        self.assertEqual(_count_lifts(up), 0)
        self.assertEqual(_count_lifts(np.concatenate([up, down, up])), 1)
        self.assertEqual(_count_lifts(np.concatenate([up, down, up, down, up])), 2)


class DemoPipeline(unittest.TestCase):
    """O piloto virtual tem fraquezas conhecidas; a análise tem de as encontrar."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        generate(root / "dados")
        cls.sessions = analyse(load_laps(root / "dados"))
        cls.by_car = {s.car_class: s for s in cls.sessions}
        cls.report = render(cls.sessions, root / "relatorio")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _tips(self, s, number):
        c = next(c for c in s.corners if c.number == number)
        return " ".join(t["texto"] for t in c.tips)

    def test_one_session_per_car(self):
        self.assertEqual(set(self.by_car), {"GTP", "GT3", "MX-5 Cup"})
        for s in self.sessions:
            self.assertGreaterEqual(len(s.corners), 5)
            self.assertLessEqual(s.theoretical, s.best_lap)

    def test_most_recent_session_first(self):
        self.assertEqual(self.sessions[0].car_class, "MX-5 Cup")

    def test_finds_habits(self):
        habits = {h["metrica"] for h in self.by_car["GTP"].habits}
        self.assertIn("coast", habits)
        self.assertIn("trail", habits)
        self.assertIn("shift_rpm", habits)

    def test_finds_corner_weaknesses(self):
        # Sem velocidade das rodas (iRacing): bloqueio pela desaceleração, patinagem pelas rotações.
        gtp = self.by_car["GTP"]
        self.assertIn("Bloqueias rodas", self._tips(gtp, 4))  # bloqueio programado na curva 4
        tips6 = self._tips(gtp, 6)  # patinagem programada na curva 6; o GTP tem TC, que corta potência
        self.assertTrue("Patinas" in tips6 or "controlo de tração" in tips6, tips6)
        mx5 = self.by_car["MX-5 Cup"]
        self.assertIn("Patinas", self._tips(mx5, 4))  # sem controlo de tração, na curva 4 da pista Spa
        gt3 = self.by_car["GT3"]
        self.assertTrue(gt3.aids.get("abs"))  # o ABS do GT3 é detetado
        self.assertFalse(gtp.aids.get("abs"))
        abs_c6 = next(c for c in gt3.corners if c.number == 6)
        self.assertGreater(abs_c6.typical.get("abs", 0) + abs_c6.best.get("abs", 0), 0)

    def test_pass_without_steering(self):
        # Uma volta real pode ter uma passagem quase sem volante: a análise não pode rebentar.
        laps = [l for l in load_laps(Path(self.tmp.name) / "dados") if l.meta["car_class"] == "GT3"]
        slow = max((l for l in laps if l.meta["valid"]), key=lambda l: l.lap_time)
        slow.data["steer"] = slow.data["steer"] * 0.0
        s = analyse(laps)[0]
        self.assertTrue(any(r["rotation"] != r["rotation"] for c in s.corners for r in c.rows))  # há NaN
        self.assertGreaterEqual(len(s.corners), 5)

    def test_each_lap_counts_once_per_corner(self):
        for s in self.sessions:
            for c in s.corners:
                idx = [r["lap_index"] for r in c.rows]
                self.assertEqual(len(idx), len(set(idx)))

    def test_light_brake_touch_does_not_split_corner(self):
        # Toques leves no travão a meio da curva não podem criar curvas nem passagens a mais.
        laps = [l for l in load_laps(Path(self.tmp.name) / "dados") if l.meta["car_class"] == "GT3"]
        before = analyse(laps)[0]
        for l in laps:
            coasting = (l.data["brake"] < 0.02) & (l.data["throttle"] < 0.05)
            l.data["brake"] = np.where(coasting, 0.12, l.data["brake"])
        after = analyse(laps)[0]
        self.assertEqual(len(before.corners), len(after.corners))

    def test_abs_car_is_scored_on_abs_not_lockups(self):
        gt3, gtp = self.by_car["GT3"].scores, self.by_car["GTP"].scores
        self.assertNotEqual(gt3["bloqueios"], gt3["bloqueios"])  # NaN: com ABS esta nota não faz sentido
        self.assertEqual(gt3["abs"], gt3["abs"])
        self.assertEqual(gtp["bloqueios"], gtp["bloqueios"])

    def test_more_than_seven_competencies(self):
        scored = [v for v in self.by_car["GT3"].scores.values() if v == v]
        self.assertGreaterEqual(len(scored), 10)

    def test_report_files(self):
        text = self.report.read_text(encoding="utf-8")
        self.assertIn("Onde ganhar tempo", text)
        data = json.loads((self.report.parent / "dna.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["sessoes"]), 3)


if __name__ == "__main__":
    unittest.main()
