"""Testes dos erros encontrados na revisão de 20/12/2026 (ver REVISAO.md)."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from driverdna.recorder import LapAssembler
from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import _cliques, _combustivel, afinacao
from driverdna.setup.table import SetupTable

META = {"sim": "iRacing", "car": "Carro", "track": "Pista", "track_length": 1000.0}


def _volta(lap, t0, motivo=None, parado_s=0.0):
    """Uma volta de 200 amostras a 0,1 s; com parado_s, fica esse tempo parado nas boxes a meio."""
    out, t = [], t0
    for i in range(200):
        out.append({"t": t, "lap": lap, "dist": i * 5.0, "speed": 50.0, "fuel": 50.0, "ok": motivo is None, "motivo": motivo})
        t += 0.1
        if i == 100 and parado_s:
            for _ in range(int(parado_s * 60)):
                out.append({"t": t, "lap": lap, "dist": 500.0, "speed": 0.0, "fuel": 50.0, "ok": False, "motivo": "boxes"})
                t += 1 / 60
    return out, t


class Gravacao(unittest.TestCase):
    def _grava(self, voltas):
        feitas = []
        m = LapAssembler(lambda meta, s: feitas.append((meta, s)))
        t = 0.0
        for lap, (motivo, parado) in enumerate(voltas):
            frames, t = _volta(lap, t, motivo, parado)
            for f in frames:
                m.push(f, META)
        return feitas

    def test_parado_nas_boxes_nao_enche_a_memoria(self):
        # uma hora parado na garagem a meio de uma volta: antes guardava 216 000 amostras
        feitas = self._grava([(None, 0), ("boxes", 3600), (None, 0)])
        meta, amostras = feitas[0]
        self.assertFalse(meta["valid"])
        self.assertEqual(meta["motivo"], "boxes")
        self.assertLess(len(amostras), 300)

    def test_aquecimento_conta_desde_as_boxes(self):
        voltas = [(None, 0), ("boxes", 0)] + [(None, 0)] * 4 + [("boxes", 0)] + [(None, 0)] * 3 + [(None, 0)]
        feitas = self._grava(voltas)
        self.assertEqual([m["volta_stint"] for m, _ in feitas], [1, 2, 3, 4, 5, 1, 2, 3, 4])
        self.assertEqual([m["lap_index"] for m, _ in feitas], list(range(1, 10)))  # o nome dos ficheiros não muda
        self.assertTrue(all("feita_em" in m for m, _ in feitas))

    def test_diagnostico_tira_as_voltas_frias_de_cada_stint(self):
        from driverdna.setup.diagnose import voltas_usadas

        laps = [SimpleNamespace(meta={"valid": True, "recorded_at": "x", "lap_index": 10 + i, "volta_stint": 1 + i}) for i in range(6)]
        self.assertEqual([l.meta["volta_stint"] for l in voltas_usadas(laps)], [3, 4, 5, 6])
        antigas = [SimpleNamespace(meta={"valid": True, "recorded_at": "x", "lap_index": 1 + i}) for i in range(6)]
        self.assertEqual(len(voltas_usadas(antigas)), 4)  # voltas antigas continuam a funcionar


class Rivais(unittest.TestCase):
    def test_amostras_antigas_saem(self):
        from driverdna.sources.iracing import RIVAIS_MAX_S, IRacingSource

        src = IRacingSource()

        class IR:
            is_connected = True
            session_info_update = 1
            var_headers_names = []

            def __init__(self):
                self.tick, self.t = 0, 0.0

            def freeze_var_buffer_latest(self):
                pass

            def unfreeze_var_buffer_latest(self):
                pass

            def __getitem__(self, k):
                return {"SessionTick": self.tick, "SessionTime": self.t, "CarIdxLapDistPct": [0.5, 0.5],
                        "CarIdxTrackSurface": [3, 3], "IsOnTrack": False, "PlayerTrackSurface": -1}.get(k, 0)

        ir = src.ir = IR()
        src._meta, src._info_update = {"track_length": 1000.0}, 1
        src._rival_ids = {1: {"car": "C", "class": "GT3"}}
        for i in range(60 * 60 * 20):  # 20 minutos na garagem a 60 Hz
            ir.tick, ir.t = i, i / 60
            src.read()
        rows, _ = src.drain_rivals()
        self.assertTrue(rows)
        self.assertGreaterEqual(min(r[0] for r in rows), ir.t - RIVAIS_MAX_S - 10)


class Tabela(unittest.TestCase):
    def test_analise_nao_escreve_cliques_entre_stints(self):
        import tempfile

        from driverdna.setup.engine import run

        with tempfile.TemporaryDirectory() as d:
            from driverdna.setup import demo

            demo.generate(Path(d))
            from driverdna.storage import load_laps

            def tabelas():
                return {str(f): f.read_bytes() for f in Path(d).rglob("tabela.json")}

            antes = tabelas()
            run([l for l in load_laps(Path(d)) if l.meta.get("setup")], Path(d))
            self.assertEqual(antes, tabelas())


class SentidoDosCliques(unittest.TestCase):
    def test_corvette_e_carro_sem_manual(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            vette = SetupTable(Path(d), "Chevrolet Corvette Z06 GT3.R")
            self.assertEqual(_cliques(vette, "arb_r", "softer"), +1)  # 6 é a mais macia
            self.assertEqual(_cliques(vette, "arb_r", "stiffer"), -1)
            self.assertEqual(_cliques(vette, "hsc_f", "undamping"), +1)  # 0 cliques = máximo amortecimento
            outro = SetupTable(Path(d), "Carro Sem Manual GT3")
            self.assertIsNone(_cliques(outro, "arb_r", "softer"))
            params = read_setup({"Chassis": {"Rear": {"ArbBlades": "3", "WingAngle": "7.5°"},
                                             "Front": {"HighSpeedCompressionDamping": "5 clicks"}}})
            outro.registar(params)
            for g in afinacao(params, [], outro, {"corretores": "altos"}):
                for x in g["faz"]:  # sem saber o sentido diz-se o efeito, nunca um valor
                    if "Barra traseira" in x["nome"] or "Compressão" in x["nome"]:
                        self.assertIn(x["para"], ("mais rígida", "mais macia", "menos amortecimento"))


class Combustivel(unittest.TestCase):
    def test_so_voltas_limpas(self):
        params = read_setup({"Chassis": {"Rear": {"FuelLevel": "52.0 L"}}})
        laps = [SimpleNamespace(meta={"valid": True, "fuel_used": 3.4}) for _ in range(3)]
        laps += [SimpleNamespace(meta={"valid": False, "motivo": "boxes", "fuel_used": -40.0}) for _ in range(3)]
        out = []
        _combustivel(params, [SimpleNamespace(laps=laps)], out)
        self.assertIn("3,40 L por volta", out[0]["porque"])


if __name__ == "__main__":
    unittest.main()


class Ligacoes(unittest.TestCase):
    """Revisão de 22/12/2026: ligações entre partes da app."""

    def test_conta_da_aero_nao_se_repete_a_cada_20_s(self):
        import tempfile

        from driverdna.live import Ligacao

        with tempfile.TemporaryDirectory() as d:
            lig = Ligacao(Path(d), fonte=SimpleNamespace(on_setup=None))
            chamadas = []
            lig._decide = lambda params: chamadas.append(1) or ({"x": 1}, {"falta": []})
            lig._stints = (("C", "P", 3, 0), [], None)
            params = read_setup({"Chassis": {"Rear": {"WingAngle": "7.5°"}}})
            for _ in range(5):
                self.assertEqual(lig._aero(params)[1], {"falta": []})
            self.assertEqual(len(chamadas), 1)
            lig._stints = (("C", "P", 4, 0), [], None)  # volta nova: refaz
            lig._aero(params)
            self.assertEqual(len(chamadas), 2)
            outro = read_setup({"Chassis": {"Rear": {"WingAngle": "8.5°"}}})
            lig._aero(outro)  # setup novo: refaz
            self.assertEqual(len(chamadas), 3)

    def test_nomes_antigos_dos_ecras(self):
        raiz = Path(__file__).resolve().parent.parent / "driverdna"
        for f, txt in ((raiz / "janela.html", 'setup: "folha"'), (raiz / "ui" / "relatorio.js", "setup: 'folha'")):
            self.assertIn(txt, f.read_text(encoding="utf-8"), f.name)
