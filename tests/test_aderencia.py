"""Aderência usada por curva, com um carro virtual de limite conhecido."""

import math
import re
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pytest

from driverdna.setup import demo, report
from driverdna.setup.aderencia import por_curva
from driverdna.setup.engine import run
from driverdna.storage import Lap, load_laps

G, MU, APOIO = 9.81, 1.5, 0.0025  # limite = MU x (carga + APOIO x v²)
KMH = [70, 90, 110, 140, 170, 200]


def _voltas(usa, kmh=KMH, inclina=None, voltas=5, fundo=(), sem_carga=False, molha=0.004):
    """Uma volta por cada passagem; cada curva dura 2 s a velocidade constante, com a fração do limite pedida."""
    rng, laps, inclina = np.random.default_rng(3), [], inclina or {}
    for _ in range(voltas):
        col = {k: [] for k in ("speed", "lat_acc", "long_acc", "vert_acc", "throttle")}
        for i, k in enumerate(kmh):
            v, fi = k / 3.6, math.radians(inclina.get(i, 0))
            carga = G / math.cos(fi) if not fi else None
            if carga is None:  # a pista empurra: carga = g cos + a sen, com a força do pneu no limite pedido
                a = 0.0
                for _ in range(50):
                    carga = G * math.cos(fi) + a * math.sin(fi)
                    a = usa[i] * MU * (carga + APOIO * v * v) * math.cos(fi) + G * math.sin(fi)
            f = usa[i] * MU * (carga + APOIO * v * v) * (1 + rng.normal(0, molha))
            for nome, x in (("speed", v), ("lat_acc", f), ("long_acc", 0.0), ("vert_acc", carga), ("throttle", 1.0 if i in fundo else 0.3)):
                col[nome] += [x] * 120 + [{"speed": v, "vert_acc": G, "throttle": 1.0}.get(nome, 0.0)] * 120
        d = {k: np.array(x) for k, x in col.items()}
        d["t"] = np.arange(len(d["speed"])) / 60
        d["dist"] = np.concatenate([[0], np.cumsum(d["speed"][1:] / 60)])
        if sem_carga:
            del d["vert_acc"]
        laps.append(Lap({"valid": True}, d))
    return laps


def _diag(laps, kmh=KMH, sint=(), ok=True, **linhas):
    d = laps[0].data
    apex = [float(d["dist"][240 * i + 60]) for i in range(len(kmh))]
    cs = [{"n": i + 1, "apex_kmh": k, "apex_m": apex[i], "entrada": 0.0, "meio": 0.0, "saida": 0.0, **linhas.get(f"c{i + 1}", {})} for i, k in enumerate(kmh)]
    ps = [SimpleNamespace(corner=i + 1, lap=li, apex_dist=apex[i]) for li in range(len(laps)) for i in range(len(kmh))]
    return SimpleNamespace(passes=ps, corners=cs, symptoms=list(sint), steer=SimpleNamespace(ok=ok), nomes={})


def _sint(kind, corners, share=0.0, phase="meio"):
    return SimpleNamespace(kind=kind, corners=corners, driver_share=share, phase=phase, driver_cause="entras depressa demais" if share else "")


def _tipos(r):
    return [c["tipo"] for c in r["curvas"]]


def test_margem_com_carro_equilibrado_e_conducao():
    laps = _voltas([1, 1, 0.8, 1, 1, 1])
    r = por_curva(laps, _diag(laps))
    assert _tipos(r) == ["limite", "limite", "conducao", "limite", "limite", "limite"]
    assert r["curvas"][2]["usa"] == pytest.approx(0.8, abs=0.02)


def test_margem_com_o_carro_a_fugir_nao_culpa_o_piloto():
    laps = _voltas([1, 1, 0.8, 1, 0.8, 1])
    r = por_curva(laps, _diag(laps, sint=[_sint("US", [3]), _sint("OS", [5], 0.8, "entrada")]))
    assert (r["curvas"][2]["tipo"], r["curvas"][2]["eq"]) == ("setup", "frente")
    assert (r["curvas"][4]["tipo"], r["curvas"][4]["causa"]) == ("conducao", "entras depressa demais")


def test_desequilibrio_so_nesta_curva_tambem_conta():
    laps = _voltas([1, 1, 0.8, 0.8, 0.8, 1, 1, 1], kmh=[70, 90, 100, 110, 120, 140, 170, 200])
    r = por_curva(laps, _diag(laps, kmh=[70, 90, 100, 110, 120, 140, 170, 200], c3={"meio": 0.9}, c4={"saida": 0.9}, c5={"meio": math.nan}))
    assert _tipos(r)[2:5] == ["setup", "nao_sei", "nao_sei"]


def test_curva_inclinada_nao_parece_margem_nem_esconde_a_dos_outros():
    laps = _voltas([1] * 6, inclina={3: 15})
    r = por_curva(laps, _diag(laps))
    assert all(c["usa"] > 0.96 for c in r["curvas"])


def test_uma_curva_que_sai_fora_nao_poe_margem_em_todas():
    laps = _voltas([1, 1, 1.12, 1, 1, 1])
    assert set(_tipos(por_curva(laps, _diag(laps)))) == {"limite"}


def test_a_fundo_nao_e_margem():
    laps = _voltas([1, 1, 1, 1, 1, 0.5], fundo=(5,))
    r = por_curva(laps, _diag(laps))
    assert _tipos(r) == ["limite"] * 5 + ["fundo"]


def test_onde_os_dados_nao_chegam_diz_que_nao_sabe():
    kmh = [60, 70, 80, 90, 230]
    laps = _voltas([1] * 5, kmh=kmh)
    r = por_curva(laps, _diag(laps, kmh=kmh))
    assert r["curvas"][4]["tipo"] == "nao_sei" and r["curvas"][4]["usa"] is None
    laps = _voltas([1] * 3, kmh=KMH[:3])
    assert por_curva(laps, _diag(laps, kmh=KMH[:3]))["falta"]
    laps = _voltas([1] * 6)
    assert por_curva(laps, _diag(laps), molhado=True)["falta"]
    laps = _voltas([1] * 6, sem_carga=True)
    assert "versão nova" in por_curva(laps, _diag(laps))["falta"]


def test_ecra_do_carro_mostra_a_aderencia(tmp_path):
    demo.run_stint(tmp_path, demo.BASE_SETUP_IMPERIAL, datetime(2026, 12, 20, 21), 6, 11, rivals=False)
    res = run([l for l in load_laps(tmp_path) if l.meta.get("setup")], tmp_path, [])[0]
    assert res["aderencia"]["curvas"]
    h = report.documento([res])
    assert "class='ader'" in h and "nan" not in re.sub(r"<(style|script).*?</\1>", "", h, flags=re.S)
