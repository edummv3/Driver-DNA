"""Amortecedores medidos pela telemetria: num carro virtual com amortecimento conhecido, a app tem de o encontrar."""

import json
import re
from functools import lru_cache
from types import SimpleNamespace

import numpy as np
import pytest

from driverdna.setup import alturas as alt
from driverdna.setup import amortecedores as am
from driverdna.setup import demo, report
from driverdna.setup.arranque import plano
from driverdna.setup.params import read_setup, to_raw_dict
from driverdna.setup.setup_completo import afinacao, gerar
from driverdna.setup.table import SetupTable

CAR, NOVO, TRACK = "Chevrolet Corvette Z06 GT3.R", "Carro Novo GT3", "Autodromo Nazionale Monza"
NORMAL = {"comp_lenta": 0.5, "ext_lenta": 0.7, "comp_rapida": 0.25, "ext_rapida": 0.35}


@lru_cache(maxsize=None)
def _pista(frente=(), tras=(), corretores=True, sinal=1, segundos=60):
    """Meio carro (frente e trás) em pista ondulada, com corretores e travagens. Devolve os canais do .ibt a 60 Hz."""
    rng = np.random.default_rng(4)
    dt, n, d = 1 / 960, segundos * 960, 74  # 74 passos: o tempo que a traseira demora a chegar ao mesmo sítio
    M, mu, kt = 1250.0, 95.0, 620e3
    eixo = {}
    for nome, k, m, muda in (("f", 240e3, 590.0, dict(frente)), ("t", 280e3, 660.0, dict(tras))):
        eixo[nome] = (k, *[{**NORMAL, **muda}[x] * 2 * np.sqrt(k * m) for x in NORMAL])
    tt = np.arange(n + d) * dt
    estrada = np.zeros(n + d)
    r, w = 0.0, rng.normal(size=n + d) * 0.0008 * np.sqrt(35 * dt)
    for i in range(n + d):
        r = r * (1 - 1.5 * dt) + w[i]
        estrada[i] = r
    if corretores:
        for t0 in np.arange(1, segundos - 2, 2.5):
            x, larg = (tt - t0 - rng.uniform(0, 0.5)) * 38, rng.uniform(3, 12)
            estrada += rng.uniform(0.01, 0.03) * np.clip(x / 1.2, 0, 1) * np.clip((larg - x) / 1.2, 0, 1)
    trava = ((tt % 5 > 2.3) & (tt % 5 < 3.5)).astype(float)
    lf, lt, I = 1.43, 1.27, M * 1.43 * 1.27 * 0.9

    def forca(e, x, v):
        k, cl, el, cr, er = eixo[e]
        lenta, rap = min(abs(v), am.RAPIDA_MS), max(abs(v) - am.RAPIDA_MS, 0)
        return k * x + (cl * lenta + cr * rap if v > 0 else -(el * lenta + er * rap))

    b = z = vz = p = q = zf = vf = zr = vr = 0.0
    out = []
    for i in range(n):
        b += dt * 12 * (trava[i] - b)
        v1, v2 = vf - (vz - lf * q), vr - (vz + lt * q)
        F1, F2 = forca("f", zf - (z - lf * p), v1), forca("t", zr - (z + lt * p), v2)
        a, al = (F1 + F2) / M, (-lf * F1 + lt * F2 + b * M * 13 * 0.45) / I
        g1, g2 = max(kt * (estrada[i + d] - zf), -6700.0), max(kt * (estrada[i] - zr), -7400.0)
        vz, q, vf, vr = vz + dt * a, q + dt * al, vf + dt * (g1 - F1) / mu, vr + dt * (g2 - F2) / mu
        z, p, zf, zr = z + dt * vz, p + dt * q, zf + dt * vf, zr + dt * vr
        if i % 16 == 0:
            out.append((v1, v2, a + 9.81, q, -13 * b))
    s = np.array(out)
    um = np.ones(len(s))
    return {"LFshockVel": sinal * s[:, 0], "RFshockVel": sinal * s[:, 0], "LRshockVel": sinal * s[:, 1], "RRshockVel": sinal * s[:, 1],
            "VertAccel": s[:, 2], "PitchRate": s[:, 3], "LongAccel": s[:, 4], "Speed": 45 * um, "IsOnTrack": um.astype(bool),
            "PlayerTrackSurface": (3 * um).astype(int)}


# -- medir -------------------------------------------------------------------------
@pytest.mark.parametrize("sinal", [1, -1])
def test_mede_o_amortecimento_do_carro_sem_saber_o_sinal_do_canal(sinal):
    m = am.medir(_pista(sinal=sinal))
    for eixo in ("frente", "tras"):
        for k, certo in NORMAL.items():
            assert m[eixo][k] == pytest.approx(certo, abs=0.12), (eixo, k)


def test_distingue_a_compressao_da_extensao_e_a_frente_de_tras():
    m = am.medir(_pista(frente=(("comp_rapida", 0.9),)))
    assert m["frente"]["comp_rapida"] > 0.7
    assert m["frente"]["ext_rapida"] < 0.5 and m["tras"]["comp_rapida"] < 0.4


def test_sem_corretores_nao_mede_a_parte_rapida():
    m = am.medir(_pista(corretores=False))
    assert m["frente"]["comp_rapida"] is None and m["frente"]["comp_lenta"] is not None


def test_sinal_sem_sentido_ou_poucas_voltas_nao_da_medida():
    d = dict(_pista())
    assert am.medir({k: v[:600] for k, v in d.items()}) is None
    assert am.medir({k: v for k, v in d.items() if k != "VertAccel"}) is None
    d["VertAccel"] = np.random.default_rng(1).normal(9.81, 3, len(d["Speed"]))
    assert am.medir(d) is None


# -- decidir -----------------------------------------------------------------------
def _med(**muda):
    m = {"frente": dict(NORMAL), "tras": dict(NORMAL)}
    for k, v in muda.items():
        e, x = k.split("__")
        m[e][x] = v
    return m


def _diag(corretores=0.0, travagem=0.0, toques=20):
    return SimpleNamespace(kerbs={"available": True, "hits": toques, "upset_rate": corretores}, braking={"entry_os_rate": travagem}, symptoms=[])


def _decide(tmp_path, med, diag, car=CAR):
    return am.decide(med, diag, read_setup(demo.BASE_SETUP_IMPERIAL), SetupTable(tmp_path, car))


def test_duro_com_o_carro_a_perder_se_nos_corretores_da_cliques_no_sentido_do_carro(tmp_path):
    r = _decide(tmp_path, _med(frente__comp_rapida=0.9), _diag(corretores=0.5))
    assert r["estado"] == "muda"
    (m,) = r["mudar"]
    assert (m["pid"], m["de"], m["para"]) == ("hsc_f", "0 clicks", "2 clicks")  # no Corvette 0 = máximo


def test_duro_sem_sintoma_nao_mexe(tmp_path):
    r = _decide(tmp_path, _med(frente__comp_rapida=0.9), _diag())
    assert r["estado"] == "fica" and not r["mudar"]
    assert any(x["estado"] == "duro" for x in r["linhas"])


def test_sintoma_com_amortecedores_normais_nao_mexe(tmp_path):
    assert not _decide(tmp_path, _med(), _diag(corretores=0.6, travagem=0.6))["mudar"]


def test_travagem_olha_para_a_extensao_de_tras(tmp_path):
    r = _decide(tmp_path, _med(tras__ext_lenta=0.2), _diag(travagem=0.5))
    (m,) = r["mudar"]
    assert (m["pid"], m["de"], m["para"]) == ("lsr_r", "5 clicks", "3 clicks")


def test_carro_sem_manual_diz_o_efeito_e_nao_inventa_cliques(tmp_path):
    (m,) = _decide(tmp_path, _med(frente__comp_rapida=0.9), _diag(corretores=0.5), NOVO)["mudar"]
    assert m["para"] == "menos amortecimento"


def test_no_limite_do_jogo_nao_sugere(tmp_path):
    r = _decide(tmp_path, _med(frente__comp_rapida=0.05), _diag(corretores=0.5))  # já está em 0 = máximo
    assert not r["mudar"] and "limite" in r["porque"]


def test_poucos_corretores_nao_provam_nada(tmp_path):
    assert not _decide(tmp_path, _med(frente__comp_rapida=0.9), _diag(corretores=1.0, toques=3))["mudar"]


def test_sem_medida_diz_que_nao_sabe(tmp_path):
    r = _decide(tmp_path, None, _diag(corretores=0.9))
    assert r["estado"] == "nao_sei" and not r["mudar"]


# -- ligação à app -------------------------------------------------------------------
def _guarda(table, params, med, quando=1, pista=TRACK):
    table.path.parent.mkdir(parents=True, exist_ok=True)
    f = table.path.parent / alt.FICHEIRO
    d = json.loads(f.read_text()) if f.exists() else {"versao": alt.VERSAO, "sessoes": {}}
    d["sessoes"][f"{quando}.ibt"] = {"tag": [1, 1], "quando": quando, "pista": pista, "setup": to_raw_dict(params), "resumo": None, "amort": med}
    f.write_text(json.dumps(d))


def test_medida_com_outros_cliques_nao_conta_para_o_setup_de_agora(tmp_path):
    t, agora = SetupTable(tmp_path, CAR), read_setup(demo.BASE_SETUP_IMPERIAL)
    outro = read_setup(demo.set_value(demo.BASE_SETUP_IMPERIAL, "Dampers.FrontDampers.HighSpeedCompressionDamping", "6 clicks"))
    _guarda(t, outro, _med(frente__comp_rapida=0.9))
    r = am.estado(t, TRACK, agora, _diag(corretores=0.5))
    assert r["estado"] == "por_medir" and not r["mudar"]
    _guarda(t, agora, _med(frente__comp_rapida=0.9), quando=2)
    r = am.estado(t, TRACK, agora, _diag(corretores=0.5))
    assert r["estado"] == "muda"
    assert am.estado(t, "Suzuka", agora, _diag(corretores=0.5))["estado"] == "nao_sei"


def _ecra(tmp_path, med, **sint):
    t, p = SetupTable(tmp_path, CAR), read_setup(demo.BASE_SETUP_IMPERIAL)
    if med:
        _guarda(t, p, med)
    pl = plano(CAR, TRACK, {}, p, t)
    fc = gerar(CAR, TRACK, {}, p, t)
    if med:
        fc["amortecedores"] = am.estado(t, TRACK, p, _diag(**sint))
        fc["afinacao"] = afinacao(p, fc["folha"], t, fc["perfil"], fc["amortecedores"])
    return re.sub(r"<(style|script).*?</\1>|<[^>]+>", " ", report.documento([report.sem_voltas(CAR, TRACK, {}, p, t, pl, fc)]), flags=re.S), fc


def test_o_ecra_do_carro_mostra_os_amortecedores(tmp_path):
    t, _ = _ecra(tmp_path, None)
    assert "Ainda não medi os amortecedores" in t
    t, _ = _ecra(tmp_path, _med(frente__comp_rapida=0.9), corretores=0.5)
    assert "dura demais" in t


def test_afinar_usa_a_medida_em_vez_da_mudanca_as_cegas(tmp_path):
    _, fc = _ecra(tmp_path, _med(tras__ext_rapida=1.3), corretores=0.5)
    (g,) = [g for g in fc["afinacao"] if "corretores" in g["se"]]
    assert [x["pid"] for x in g["faz"]] == ["hsr_r"] and g["medido"]
    _, fc = _ecra(tmp_path, _med(), corretores=0.5)  # medidos e normais: não é por aí
    assert not [g for g in fc["afinacao"] if "corretores" in g["se"]]


def test_o_ibt_guarda_a_medida_mesmo_sem_alturas(tmp_path):
    from test_alturas import _ibt
    _ibt(tmp_path / "a.ibt", alturas=False, extra=_pista())
    t = SetupTable(tmp_path / "dados", CAR)
    alt.atualiza(t, CAR, [tmp_path])
    (s,) = alt._guardado(t).values()
    assert s["resumo"] is None and s["amort"]["frente"]["comp_rapida"] == pytest.approx(0.25, abs=0.12)


def test_com_amortecedores_medidos_o_afinar_nao_pede_outra_coisa():
    """Medidos e bem: nenhuma sugestão de amortecedores. Medidos e a pedir uma mudança: só essa."""
    from driverdna.setup.advisor import _amort_medidos

    S = SimpleNamespace
    p = lambda pid: S(pid=pid)  # noqa: E731
    v = lambda raw: S(raw=raw)  # noqa: E731
    sug = [S(remedy=S(base="arb"), changes=[(p("arb_f"), v("5"), 1, "")]),
           S(remedy=S(base="hsc"), changes=[(p("hsc_f"), v("8 clicks"), 3, ""), (p("hsc_r"), v("9 clicks"), 3, "")]),
           S(remedy=S(base="lsr"), changes=[(p("lsr_r"), v("4 clicks"), -1, "")])]
    assert _amort_medidos(sug, None) == sug  # por medir: fica tudo
    bem = {"linhas": [{"estado": "bem"}], "mudar": []}
    assert [s.remedy.base for s in _amort_medidos(sug, bem)] == ["arb"]
    pede = {"linhas": [{"estado": "duro"}], "mudar": [{"pid": "hsc_f", "para": "8 clicks"}]}
    assert [s.remedy.base for s in _amort_medidos(sug, pede)] == ["arb", "hsc"]
