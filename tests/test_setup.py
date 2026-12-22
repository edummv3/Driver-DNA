"""Testes do módulo de setup. Correr com: python -m unittest discover tests"""

import datetime
import tempfile
import unittest
from pathlib import Path

from driverdna.setup import demo
from driverdna.setup.engine import run
from driverdna.setup.params import garage_location, parse_value, read_setup
from driverdna.setup.table import SetupTable
from driverdna.storage import load_laps

CAR = "Chevrolet Corvette Z06 GT3.R"


class Parsing(unittest.TestCase):
    def test_values(self):
        v = parse_value("599 lbs/in")
        self.assertEqual((v.num, v.unit), (599.0, "lbs/in"))
        self.assertAlmostEqual(v.base()[0], 104.9, places=1)
        self.assertEqual(parse_value("54.0%").decimals, 1)
        self.assertEqual(parse_value("3 (ABS)").num, 3.0)
        self.assertEqual(parse_value("FIA").text, "FIA")
        self.assertEqual(parse_value("112F, 113F, 114F").nums, [112.0, 113.0, 114.0])
        self.assertEqual(parse_value('1.693"').unit, '"')

    def test_identify_corvette(self):
        p = read_setup(demo.BASE_SETUP_IMPERIAL)
        for pid in ("arb_f", "arb_r", "bias", "abs", "tc", "spring_lf", "camber_rr", "toe_lr", "toe_front_f",
                    "wing", "diff_preload", "diff_faces", "gear_stack", "lsc_f", "hsr_r", "pressure_lf", "temps_rf"):
            self.assertIn(pid, p, pid)
        self.assertTrue(p["wing"].path.startswith("Chassis"))  # não a da calculadora aerodinâmica
        self.assertFalse(p["cross_weight"].adjustable)
        self.assertEqual(garage_location(p["arb_f"].path), "Chassis › Front Brakes › ARB Blades")


class Table(unittest.TestCase):
    def test_manual_and_learned_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = SetupTable(Path(tmp), CAR)
            s0 = demo.BASE_SETUP_IMPERIAL
            for s in (s0, demo.set_value(s0, "Chassis.InCarAdjustments.BrakePressureBias", "54.5%"),
                      demo.set_value(s0, "Chassis.InCarAdjustments.BrakePressureBias", "55.0%")):
                t.observe(read_setup(s))
            p = read_setup(s0)
            # manual: barra 0-6, 6 = mais macia
            self.assertEqual(t.target(p["arb_f"], 1)[0].raw, "5")
            p6 = read_setup(demo.set_value(s0, "Chassis.FrontBrakes.ArbBlades", "6"))
            self.assertEqual(t.target(p6["arb_f"], 1)[1], "limite")
            # aprendido na garagem: 0,5%
            self.assertEqual(t.target(p["bias"], -1)[0].raw, "53.5%")
            # ainda não visto: nunca inventa um valor
            self.assertIsNone(t.target(p["diff_preload"], 1)[0])
            # lista do manual
            self.assertEqual(t.target(p["gear_stack"], 1)[0].text, "Daytona")
            self.assertEqual(t.target(p["abs"], 1)[0].raw, "4 (ABS)")

    def test_irregular_values_use_neighbours(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = SetupTable(Path(tmp), CAR)
            s0 = demo.BASE_SETUP_IMPERIAL
            for v in ("599 lbs/in", "628 lbs/in", "599 lbs/in", "571 lbs/in"):
                t.observe(read_setup(demo.set_value(s0, "Chassis.LeftFront.SpringRate", v)))
            p = read_setup(s0)
            self.assertEqual(t.target(p["spring_rf"], 1)[0].raw, "628 lbs/in")  # lado direito usa o que se viu no esquerdo
            self.assertEqual(t.target(p["spring_lf"], -1)[0].raw, "571 lbs/in")
            self.assertIsNone(t.target(p["spring_lf"], 2)[0])  # 2 cliques acima ainda não visto


class Historico(unittest.TestCase):
    def test_sessoes_antigas_dao_passo_provavel_e_nunca_um_clique(self):
        import os

        from driverdna.setup.historico import learn

        def cs(bias, camber):
            s = demo.set_value(demo.BASE_SETUP_IMPERIAL, "Chassis.InCarAdjustments.BrakePressureBias", f"{bias:.1f}%")
            return demo.set_value(s, "Chassis.LeftFront.Camber", camber)

        seq = [cs(54.0, "-3.5 deg"), cs(56.5, "-3.5 deg"), cs(56.5, "-3.2°"), cs(56.5, "-3.0 degrees"), cs(56.5, "-3.8 deg")]
        with tempfile.TemporaryDirectory() as tmp:
            root, files = Path(tmp), {}
            for i, c in enumerate(seq):
                f = root / f"s{i}.ibt"
                f.write_text("x")
                os.utime(f, (1e9 + i, 1e9 + i))
                files[f] = c
            st = learn(root / "dados", list(files), reader=lambda f: (CAR, files[f]))
            self.assertEqual(st["read"], 5)
            t, p = SetupTable(root / "dados", CAR), read_setup(seq[-1])
            self.assertEqual(t.info(p["bias"]).source, "por confirmar")  # 54.0 -> 56.5 podem ser 5 cliques
            self.assertEqual((t.info(p["camber_lf"]).source, t.info(p["camber_lf"]).step), ("provável", 0.1))
            self.assertFalse((t.path.parent / "ultimo_setup.json").exists())  # não mexe no último setup do jogo


class EndToEnd(unittest.TestCase):
    def test_virtual_corvette(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            demo.EXTRA_BALANCE.clear()
            demo.generate(root)
            r = run(load_laps(root), root)[0]
            first = r["stints"][0].diag
            keys = {s.key: s for s in first.symptoms}
            # carro: subviragem a meio das lentas; condução: sobreviragem a sair (só nas voltas agressivas)
            self.assertIn("US_meio_lenta", keys)
            self.assertLess(keys["US_meio_lenta"].driver_share, 0.3)
            self.assertIn("OS_saida_lenta", keys)
            self.assertGreaterEqual(keys["OS_saida_lenta"].driver_share, 0.5)
            self.assertAlmostEqual(first.steer.gradient_deg_per_g, 0.9, delta=0.15)
            # teste antes/depois: barra dianteira 4 -> 5 melhorou
            ev = r["history"][0]
            self.assertEqual(ev["changes"], [("arb_f", "4", "5")])
            self.assertEqual(ev["verdict"], "melhorou")


class Comparacao(unittest.TestCase):
    def test_mesmo_setup_nao_parece_outro_carro(self):
        """Duas metades do mesmo stint, com a referência comum, não podem dar 'melhor' nem 'pior'."""
        from driverdna.setup.advisor import evaluate
        from driverdna.setup.diagnose import analyse_stint, fit_steer
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            demo.EXTRA_BALANCE.clear()
            demo.generate(root)
            st = run(load_laps(root), root)[0]["stints"]
            laps = [l for l in st[0].laps if l.meta["valid"]]
            sm = fit_steer(laps, 2.718, 13.6)
            self.assertAlmostEqual(sm.a, 13.6 / demo.STEER_MAX, places=6)
            a, b = laps[::2], laps[1::2]
            self.assertGreaterEqual(min(len(a), len(b)), 3)
            ev = evaluate({"params": st[0].params, "laps": a, "diag": analyse_stint(a, L=2.718, steer=sm)},
                          {"params": st[1].params, "laps": b, "diag": analyse_stint(b, L=2.718, steer=sm)})
            self.assertFalse([x for x in ev["behaviour"] if x["worse"]])
            self.assertNotIn("revert", ev)


class Incongruencias(unittest.TestCase):
    """Erros vistos nas voltas reais de 20/12/2026."""

    def test_chicane_nao_e_a_traseira_a_fugir(self):
        import numpy as np
        from types import SimpleNamespace as NS
        from driverdna.setup.diagnose import SteerModel, analyse_stint
        from driverdna.storage import Lap

        def volta(avanco, n):
            t = np.arange(0, 40, 1 / 60)
            yaw = np.where((t > 10) & (t < 12), 0.5, 0.0) + np.where((t >= 12) & (t < 14), -0.5, 0.0)
            yaw = np.convolve(yaw, np.ones(30) / 30, mode="same")
            v = np.full_like(t, 25.0)
            st = np.interp(t + avanco, t, 2.718 * yaw / v)  # o volante vai à frente do carro
            z = np.zeros_like(t)
            return Lap(meta={"valid": True, "lap_index": n, "lap_time": 40.0, "track": "X", "track_length": 1000}, data={
                "t": t, "dist": t * 25, "speed": v, "yaw_rate": yaw, "steer": st, "brake": z, "throttle": z + 0.6, "vlat": z, "vlong": v,
                "gear": z + 3, "rpm": z + 6000})

        d = analyse_stint([volta(0.15, n) for n in range(3, 9)], L=2.718, steer=SteerModel(1.0, 0.0, 0.0, 1.0, 999))
        self.assertEqual(d.os_rate[("saida", "lenta")], 0.0)

    def test_pneus_frios_ficam_sempre_de_fora(self):
        from types import SimpleNamespace as NS
        from driverdna.setup.advisor import _lap_stats
        laps = [NS(meta={"valid": i != 4, "lap_index": i}, lap_time=t) for i, t in enumerate([112, 111, 100.0, 120, 100.2, 100.1], 1)]
        st = _lap_stats(laps)
        self.assertEqual(st["n"], 3)
        self.assertAlmostEqual(st["med"], 100.1)

    def test_para_de_insistir_sem_efeito(self):
        from driverdna.setup.advisor import insistencia
        with tempfile.TemporaryDirectory() as tmp:
            t = SetupTable(Path(tmp), CAR)
            a = {"changes": [("arb_f", "5", "6")], "verdict": "inconclusivo"}
            b = {"changes": [("arb_r", "2", "1")], "verdict": "inconclusivo"}
            self.assertEqual(insistencia([a, b], t), (2, -1))
            self.assertEqual(insistencia([a, dict(b, verdict="melhorou")], t)[0], 0)
            self.assertEqual(insistencia([a, {"changes": [("arb_r", "1", "2")], "verdict": "inconclusivo"}], t), (1, 1))

    def test_arranque_e_equilibrio_nao_se_contradizem(self):
        from types import SimpleNamespace as NS
        from driverdna.setup.advisor import R as REM
        from driverdna.setup.arranque import sem_choque
        todas = [NS(remedy=r) for r in REM]
        fica = {s.remedy.key for s in sem_choque(todas, [{"id": "asa"}, {"id": "camber_f"}])}
        self.assertNotIn("camber_f_more", fica)
        self.assertFalse(any(s.remedy.base == "wing" for s in sem_choque(todas, [{"id": "asa"}])))
        self.assertIn("camber_f_more", {s.remedy.key for s in sem_choque(todas, [{"id": "camber_r"}])})
        self.assertEqual(len(sem_choque(todas, [])), len(todas))

    def test_asa_nao_desce_outra_vez_nem_pede_a_mesma_cambagem(self):
        from driverdna.setup.arranque import plano
        from driverdna.setup.params import read_setup
        REF = [{"carro": "corvette", "pista": "monza", "data": "2026-12-20", "apoio": "baixo", "vmax_kmh": 268}]

        def setup(asa, camber):
            roda = {"Camber": camber, "StartingPressure": "159 kPa", "LastHotPressure": "186 kPa"}
            return read_setup({"TiresAero": {"LeftFront": {"LastTempsOMI": "89C, 99C, 105C"}, "RightFront": {"LastTempsIMO": "105C, 99C, 89C"}},
                               "Chassis": {"LeftFront": roda, "RightFront": roda, "Rear": {"WingAngle": asa}}})

        with tempfile.TemporaryDirectory() as tmp:
            t = SetupTable(Path(tmp), CAR)
            ids = lambda asa, c: [m["id"] for m in plano(CAR, "Monza", {"track_c": 40}, setup(asa, c), t, REF)["mudancas"]]
            self.assertEqual(ids("9.5°", "-4.0°"), ["asa", "camber_f"])
            self.assertEqual(ids("5.5°", "-3.6°"), [])  # visto em pista: pedia 1,5 graus e ainda menos cambagem

    def test_traseira_que_foge_manda_no_conselho(self):
        import numpy as np
        from types import SimpleNamespace as NS
        from driverdna.setup.diagnose import despistes, junta_despistes
        t = np.arange(0, 20, 1 / 60)
        v = np.full_like(t, 40.0)
        foge = np.where((t > 8) & (t < 9), 20.0, 0.0)
        d = {"t": t, "dist": t * 40, "speed": v, "brake": t * 0, "throttle": t * 0 + 1, "vlong": v, "vlat": foge}
        fs = despistes([NS(data=d), NS(data=d), NS(data=dict(d, vlat=t * 0))])
        self.assertEqual([(f["fase"], f["cls"]) for f in fs], [("saida", "media")] * 2)
        diag = NS(symptoms=[NS(cls="media", kind="US"), NS(cls="lenta", kind="US")], corners=[{"n": 3, "apex_m": 320.0}], balance={}, warnings=[], fugas=[])
        junta_despistes(diag, fs, 3)
        self.assertEqual([(s.kind, s.cls) for s in diag.symptoms], [("OS", "media"), ("US", "lenta")])
        um = NS(symptoms=[], corners=[], balance={}, warnings=[], fugas=[])
        junta_despistes(um, fs[:1], 3)  # um só pode ser erro de condução
        self.assertEqual(um.symptoms, [])

    def test_varios_cliques_de_uma_vez_nao_sao_um_passo(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = SetupTable(Path(tmp), CAR)
            s = lambda asa, c: read_setup({"Chassis": {"LeftFront": {"Camber": c}, "Rear": {"WingAngle": asa}}})
            for asa, c in (("9.5°", "-4.0°"), ("9.5°", "-3.9°"), ("9.5°", "-3.7°"), ("5.5°", "-3.7°")):
                t.observe(s(asa, c))
            p = s("5.5°", "-3.7°")
            self.assertIsNone(t.info(p["wing"]).step)  # 4 graus não é um clique
            self.assertAlmostEqual(t.info(p["camber_lf"]).step, 0.1)

    def test_os_dois_relatorios_dao_o_mesmo_nome(self):
        from driverdna.pistas import nome
        self.assertEqual(nome("Autodromo Nazionale Monza", 5750.8, 2154), "Roggia")
        self.assertEqual(nome("Autodromo Nazionale Monza", 5750.8, 2849), nome("Autodromo Nazionale Monza", 5750.8, 2853))
        self.assertEqual(nome("Outra", 5750.8, 2154), "")


class Conditions(unittest.TestCase):
    def test_test_not_trusted_when_track_temp_changes(self):
        from driverdna.setup.engine import _conditions_check
        ev = {"verdict": "piorou", "revert": [("arb_f", "4")]}
        _conditions_check(ev, {"track_c": 28.0, "wet": False}, {"track_c": 41.0, "wet": False})
        self.assertIn("condições diferentes", ev["verdict"])
        self.assertNotIn("revert", ev)

    def test_wet_advice(self):
        from driverdna.setup.engine import conditions_advice
        with tempfile.TemporaryDirectory() as tmp:
            t = SetupTable(Path(tmp), CAR)
            adv = conditions_advice({"track_c": 18.0, "wet": True}, read_setup(demo.BASE_SETUP_IMPERIAL), t)
            txt = " ".join(a["txt"] for a in adv)
            self.assertIn("Wet", txt)
            self.assertIn("entre 7 e 11", txt)


class TestJuntas(unittest.TestCase):
    def _diag(self, *sint, **balance):
        from types import SimpleNamespace as NS
        sy = [NS(kind=k, phase=p, cls=c, key=f"{k}_{p}_{c}", severity=sev, consistency=0.8, driver_share=0.0, label=k) for k, p, c, sev in sint]
        bal = {(p, c): 0.0 for p in ("entrada", "meio", "saida") for c in ("lenta", "media", "rapida")}
        bal.update({(s.phase, s.cls): s.severity * (1 if s.kind == "US" else -1) for s in sy})
        return NS(symptoms=sy, balance=bal, traction={}, braking={}, kerbs={}, style={}, speed={})

    def _junta(self, diag):
        from driverdna.setup.advisor import combine, rank_remedies
        with tempfile.TemporaryDirectory() as tmp:
            t = SetupTable(Path(tmp), CAR)
            return combine(diag, rank_remedies(diag, read_setup(demo.BASE_SETUP_IMPERIAL), t))

    def test_um_so_problema_uma_so_mudanca(self):
        self.assertEqual(len(self._junta(self._diag(("US", "meio", "lenta", 1.5)))), 1)

    def test_problemas_opostos_dao_mudancas_juntas(self):
        j = self._junta(self._diag(("US", "meio", "lenta", 1.5), ("OS", "saida", "media", 1.5)))
        self.assertGreater(len(j), 1)
        self.assertEqual(len({s.remedy.base for s in j}), len(j))
        self.assertLess(sum(s.remedy.eff["meio"] for s in j), 0)  # continua a resolver a frente a meio
        self.assertTrue(all(s.junto for s in j[1:]))

    def test_amortecedores_so_depois_de_asa_alturas_molas_e_barras(self):
        """Ordem pedida pelo Eduardo: os amortecedores são o último passo, nunca à frente nem junto dos outros."""
        from driverdna.setup.advisor import rank_remedies
        amort, vistos = ("lsc", "lsr", "hsc", "hsr"), 0
        with tempfile.TemporaryDirectory() as tmp:
            t = SetupTable(Path(tmp), CAR)
            for kind in ("US", "OS"):
                for fase in ("entrada", "meio", "saida"):
                    for cls in ("lenta", "media", "rapida"):
                        d = self._diag((kind, fase, cls, 1.5))
                        e = [x.remedy.base in amort for x in rank_remedies(d, read_setup(demo.BASE_SETUP_IMPERIAL), t)]
                        vistos += any(e)
                        self.assertEqual(e, sorted(e), (kind, fase, cls))
                        self.assertFalse(any(x.remedy.base in amort for x in self._junta(d)[1:]))
        self.assertTrue(vistos)


class TestEfeitos(unittest.TestCase):
    def test_cada_mudanca_diz_o_que_faz(self):
        from types import SimpleNamespace as NS
        from driverdna.setup.advisor import REMEDIES
        from driverdna.setup.report import efeitos
        for r in REMEDIES.values():
            self.assertTrue(any(efeitos(r)), r.key)
        bom, troca = efeitos(REMEDIES["wing_up"], [NS(kind="OS")])
        self.assertIn("traseira fica mais presa", bom[0])
        self.assertIn("Menos velocidade de ponta nas retas.", troca)
        bom, troca = efeitos(REMEDIES["preload_up"], [NS(kind="OS")])
        self.assertIn("a entrar e no meio", bom[0])
        self.assertIn("A traseira fica mais solta a sair.", troca)


if __name__ == "__main__":
    unittest.main()
