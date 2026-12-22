"""Testes da app com um iRacing a fingir. Correr com: python -m unittest tests.test_app"""

import tempfile
import time
import unittest
from pathlib import Path

from driverdna.live import Ligacao, resumo
from driverdna.setup import demo
from driverdna.setup.params import read_setup, setup_hash, to_path_dict, to_raw_dict

CAR = "Chevrolet Corvette Z06 GT3.R"
BIAS = "Chassis.InCarAdjustments.BrakePressureBias"


class IRacingFalso:
    sim = "iRacing"

    def __init__(self):
        self.aberto, self.frames, self.setup, self._visto = True, [], demo.BASE_SETUP_IMPERIAL, None
        self.on_setup = None
        self.t = 0.0

    def connect(self):
        return self.aberto

    def close(self):
        self._visto = None

    def read(self):
        if not self.aberto:
            return None
        if self._visto is not self.setup:
            self._visto = self.setup
            self.on_setup(CAR, read_setup(self.setup))
        self.t += 0.1
        base = {"t": self.t, "speed": 50.0, "throttle": 1.0, "brake": 0.0, "fuel": 50.0, "ok": True}
        return dict(base, **self.frames.pop(0)) if self.frames else dict(base, lap=0, dist=0.0)

    def meta(self):
        p = read_setup(self.setup)
        return {"sim": "iRacing", "car": CAR, "car_class": "GT3", "track": "Pista", "track_length": 1000.0,
                "setup": to_raw_dict(p), "setup_hash": setup_hash(p), "setup_paths": to_path_dict(p)}

    def drain_rivals(self):
        return [], {}

    def wait(self):
        time.sleep(0.0005)


class LigacaoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ir = IRacingFalso()
        self.lig = Ligacao(self.root, self.ir)
        self.lig.gravar = False

    def tearDown(self):
        self.lig.terminar()
        self.tmp.cleanup()

    def espera(self, cond, s=10):
        fim = time.monotonic() + s
        while not cond():
            self.assertLess(time.monotonic(), fim, "demorou demais")
            time.sleep(0.01)

    def test_calibra_sem_gravar(self):
        self.lig.start()
        self.espera(lambda: self.lig.setup_lido)
        self.assertEqual(self.lig.estado, "ligado")
        self.assertFalse(dict(self.lig.parametros)["Repartição de travagem"])
        self.assertNotIn("ABS", dict(self.lig.parametros))  # o manual já diz o passo
        self.ir.setup = demo.set_value(self.ir.setup, BIAS, "54.5%")
        self.espera(lambda: self.lig.eventos)
        self.assertEqual(self.lig.eventos[0][1], "aprendido")
        self.assertIn("54.5%", self.lig.eventos[0][2])
        self.assertEqual([n for n, ok in self.lig.parametros if ok], ["Repartição de travagem"])
        self.assertEqual(resumo(self.root)["total"], 0)  # sem carregar em gravar não guarda voltas

    def test_diz_o_que_mudar_antes_de_sair(self):
        meta = self.ir.meta
        self.ir.meta = lambda: dict(meta(), track="Autodromo Nazionale Monza", cond={"track_c": 40.0, "air_c": 25.0})
        self.lig.start()
        self.espera(lambda: self.lig.arranque)
        self.assertEqual(self.lig.arranque["pista"], "Autodromo Nazionale Monza")
        self.assertIn("1:45,735", self.lig.arranque["tempo"])

    def test_grava_voltas_e_conta_as_do_mesmo_setup(self):
        self.lig.gravar = True
        # volta 1 apanhada a meio (não conta), depois 3 completas, a última com saída de pista
        self.ir.frames = [dict(lap=1, dist=500.0)] + [
            dict(lap=v, dist=i * 5.0, ok=not (v == 4 and i == 50)) for v in (2, 3, 4) for i in range(200)] + [dict(lap=5, dist=0.0)]
        self.lig.start()
        self.espera(lambda: self.lig.voltas_guardadas == 3)
        r = resumo(self.root)
        self.assertEqual((r["total"], r["com_setup"], r["seguidas"]), (3, 3, 2))
        self.assertAlmostEqual(r["ultimas"][0]["lap_time"], 20.0, places=1)

    def test_clique_que_arrasta_alturas_conta_e_dois_parametros_nao(self):
        # No jogo, mexer na mola muda também a altura e a folga do batente no mesmo Apply.
        self.lig.start()
        self.espera(lambda: self.lig.setup_lido)
        s = demo.set_value(self.ir.setup, "Chassis.LeftFront.SpringRate", "628 lbs/in")
        s = demo.set_value(s, "Chassis.RightFront.SpringRate", "628 lbs/in")
        s = demo.set_value(s, "Chassis.LeftFront.RideHeight", "2.222 in")
        self.ir.setup = s
        self.espera(lambda: self.lig.eventos)
        self.assertIn("Mola", self.lig.eventos[0][2])
        self.assertTrue(dict(self.lig.parametros)["Mola (frente)"])
        self.ir.setup = demo.set_value(demo.set_value(s, BIAS, "54.5%"), "Chassis.LeftFront.Camber", "-3.0 deg")
        self.espera(lambda: len(self.lig.eventos) == 2)
        self.assertEqual(self.lig.eventos[0][1], "varios")
        self.assertFalse(dict(self.lig.parametros)["Repartição de travagem"])

    def test_deteta_jogo_fechado(self):
        self.lig.start()
        self.espera(lambda: self.lig.estado == "ligado")
        self.ir.aberto = False
        self.espera(lambda: self.lig.estado == "fechado")


class JanelaTest(unittest.TestCase):
    def test_servidor_da_janela(self):
        import json
        import urllib.error
        import urllib.request

        from driverdna.app import App, servidor

        with tempfile.TemporaryDirectory() as tmp:
            app = App(Path(tmp) / "dados", Path(tmp) / "rel", Ligacao(Path(tmp) / "dados", IRacingFalso()))
            s, url = servidor(app)
            try:
                self.assertIn(b"Driver DNA", urllib.request.urlopen(url).read())
                e = json.load(urllib.request.urlopen(url + "estado"))
                self.assertEqual((e["total"], e["gravar"], e["relatorios"]["setup"]), (0, True, {"existe": False}))  # grava sem botão
                with self.assertRaises(urllib.error.HTTPError):
                    urllib.request.urlopen(urllib.request.Request(url + "gravar", method="POST"))
                self.assertFalse(app.parar.is_set())
                urllib.request.urlopen(urllib.request.Request(url + "sair", method="POST")).read()
                self.assertTrue(app.parar.is_set())
                for mau in (url.rsplit("/", 2)[0] + "/outra-chave/estado", url + "r/../../dados"):  # só com a chave, só os relatórios
                    with self.assertRaises(urllib.error.HTTPError):
                        urllib.request.urlopen(mau)
            finally:
                s.shutdown()
                s.server_close()

    def test_carro_novo_sem_voltas_tem_ecra_e_nao_pede_relatorio(self):
        import json
        import urllib.request

        from driverdna.app import App, servidor

        with tempfile.TemporaryDirectory() as tmp:
            ir = IRacingFalso()
            lig = Ligacao(Path(tmp) / "dados", ir)
            lig.gravar = False
            app = App(Path(tmp) / "dados", Path(tmp) / "rel", lig)
            pedidos = []
            app.pedir = pedidos.append
            lig.start()
            s, url = servidor(app)
            try:
                fim = time.monotonic() + 10
                while not (e := json.load(urllib.request.urlopen(url + "estado")))["novo"]:
                    self.assertLess(time.monotonic(), fim)
                    time.sleep(0.05)
                self.assertEqual(e["vivo"], f"{CAR}|Pista")
                h = urllib.request.urlopen(url + "r/novo").read().decode()
                self.assertIn("data-ecra='folha'", h)
                self.assertEqual(pedidos, [])
            finally:
                s.shutdown()
                s.server_close()
                lig.terminar()

    def test_relatorio_atualiza_se_sozinho_uma_vez_por_novidade(self):
        import os

        from driverdna.app import App

        with tempfile.TemporaryDirectory() as tmp:
            dados = Path(tmp) / "dados"
            app = App(dados, Path(tmp) / "rel", Ligacao(dados, IRacingFalso()))
            pedidos = []
            app.pedir = pedidos.append
            app.estado()
            self.assertEqual(pedidos, [])  # sem voltas não há relatório a fazer
            app._res = {"com_setup": 3}
            app._atualiza_sozinho()
            app._atualiza_sozinho()  # falhou ou ainda não acabou: com os mesmos dados não insiste
            self.assertEqual(pedidos, ["relatorio/setup"])
            f = app.ficheiros["setup"]
            f.parent.mkdir()
            f.write_text("x")
            app._atualiza_sozinho()
            self.assertEqual(len(pedidos), 1)
            g = dados / "setup" / "carro" / "ultimo_setup.json"
            g.parent.mkdir(parents=True)
            g.write_text("{}")
            os.utime(g, (time.time() + 60,) * 2)  # o setup mudou na garagem depois do relatório
            app._atualiza_sozinho()
            self.assertEqual(len(pedidos), 2)


class TestVoltasLimpas(unittest.TestCase):
    def test_saida_curta_sem_incidente_conta(self):
        from driverdna.recorder import LapAssembler
        feitas = []
        m = LapAssembler(lambda meta, s: feitas.append((meta["valid"], meta.get("motivo"))))
        # volta: (motivo, segundos)
        for lap, (motivo, dur) in enumerate([(None, 0), (None, 0), ("fora", 0.7), ("fora", 1.5), ("incidente", 0.1), ("boxes", 1), (None, 0), (None, 0)]):
            for i in range(200):
                mau = motivo if 5 <= i * 0.1 < 5 + dur else None
                m.push({"t": lap * 20 + i * 0.1, "lap": lap, "dist": i * 5.0, "ok": mau is None, "motivo": mau}, {"track_length": 1000.0})
        self.assertEqual(feitas, [(True, None), (True, None), (False, "fora"), (False, "incidente"), (False, "boxes"), (True, None)])

    def test_correcoes_ficam_a_parte(self):
        import tempfile
        from driverdna.live import resumo
        from driverdna.storage import CORRECOES, load_laps, save_lap
        with tempfile.TemporaryDirectory() as d:
            meta = {"sim": "iRacing", "car": "C", "track": "P", "recorded_at": "2026-01-01T10:00:00", "lap_index": 1,
                    "lap_time": 100.0, "valid": False, "setup": {"a": "1"}, "setup_hash": "x"}
            f = save_lap(Path(d), meta, [{"t": 0.0, "lap": 1, "ok": True, "motivo": None, "speed": 1.0}])
            antes = f.read_bytes()
            self.assertEqual(resumo(Path(d))["seguidas"], 0)
            (Path(d) / CORRECOES).write_text('{"%s": {"valid": true}}' % f.stem, encoding="utf-8")
            self.assertEqual(resumo(Path(d))["seguidas"], 1)
            self.assertTrue(load_laps(Path(d))[0].meta["valid"])
            self.assertEqual(f.read_bytes(), antes)


if __name__ == "__main__":
    unittest.main()
