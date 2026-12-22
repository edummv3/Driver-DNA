"""Antes de mudar o setup, conta o que o piloto sente (Watkins Glen, 22/12/2026).

Caso real: Temerario com a barra traseira em 5. Os números davam um pouco de traseira solta e a app pedia
para a mudar; o Eduardo estava confortável com o carro assim."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import numpy as np
import pytest

from driverdna.app import App
from driverdna.live import Ligacao
from driverdna.setup import conforto, demo, objetivo, report
from driverdna.setup.advisor import REMEDIES
from driverdna.setup.engine import run
from driverdna.setup.params import read_setup
from driverdna.storage import load_laps

T0 = datetime(2026, 12, 20, 21)
CAR, TRACK = "Chevrolet Corvette Z06 GT3.R", "Pista virtual (teste)"
S1 = demo.BASE_SETUP_IMPERIAL
S2 = demo.set_value(S1, "Chassis.FrontBrakes.ArbBlades", "5")


@pytest.fixture(scope="module")
def voltas(tmp_path_factory):
    """Dois stints, com a barra dianteira de 4 para 5. As voltas lêem-se uma vez; cada teste tem a sua pasta de respostas."""
    root = tmp_path_factory.mktemp("voltas")
    for i, s in enumerate((S1, S2)):
        demo.run_stint(root, s, T0 + timedelta(minutes=30 * i), 6, 11 + i, session_t0=1800.0 * i, rivals=False)
    return load_laps(root)


def _res(voltas, root, stints=1, **sente):
    """sente: s1='bem', s2='traseira'"""
    for k, v in sente.items():
        conforto.guardar(root, CAR, TRACK, "", conforto.impressao(read_setup({"s1": S1, "s2": S2}[k])), v)
    dia = sorted({l.meta["recorded_at"] for l in voltas})[:stints]
    r, = run([l for l in voltas if l.meta["recorded_at"] in dia], root, [])
    return r


def _bases(itens):
    return {report._partes(p)[0] for m in itens for p in m["pids"]}


def test_confortavel_a_app_nao_pede_para_mexer_no_equilibrio(voltas, tmp_path):
    antes = report.agora(_res(voltas, tmp_path))
    assert _bases(antes["itens"]) - set(report.NAO_SE_SENTE)  # sem resposta, os números pedem uma mudança
    r = _res(voltas, tmp_path, s1="bem")
    ag = report.agora(r)
    assert not _bases(ag["itens"]) - set(report.NAO_SE_SENTE)
    assert _bases(ag["guardadas"]) == _bases(antes["itens"]) - set(report.NAO_SE_SENTE)  # nada se esconde
    h = report._pg_agora(r, ag)
    assert "O que os números sugeriam" in h and "aria-pressed='true'>Estou confortável" in h


@pytest.mark.parametrize("sente, sinal", [("traseira", 1), ("frente", -1)])
def test_o_que_lhe_da_trabalho_escolhe_o_sentido_da_mudanca(voltas, tmp_path, sente, sinal):
    r = _res(voltas, tmp_path, s1=sente)
    main = r["advice"]["main"]
    assert main is not None and sum(REMEDIES[main.remedy.key].eff.values()) * sinal > 0
    ag = report.agora(r)
    assert main.remedy.base in _bases(ag["itens"])
    if sente == "traseira":  # os números diziam o contrário: diz-se que foi o piloto
        assert "Disseste que a traseira te dá trabalho" in report._pg_agora(r, ag)


def test_a_resposta_e_so_daquele_setup(voltas, tmp_path):
    r = _res(voltas, tmp_path, stints=2, s1="bem")
    assert r["sente"] == "" and r["pergunta"]
    assert "Antes de mudares" in report._pg_agora(r, report.agora(r))
    # o combustível não é outro setup
    menos = demo.set_value(S1, "Chassis.Rear.FuelLevel", "5.0 gal")
    assert conforto.impressao(read_setup(menos)) == conforto.impressao(read_setup(S1)) != conforto.impressao(read_setup(S2))


def test_setup_mudado_na_garagem_ainda_nao_tem_resposta(voltas, tmp_path):
    from driverdna.setup.params import to_path_dict, to_raw_dict

    pasta = _res(voltas, tmp_path, s1="bem")["table"].path.parent
    pasta.mkdir(parents=True, exist_ok=True)
    p = read_setup(S2)
    (pasta / "ultimo_setup.json").write_text(json.dumps({"setup": to_raw_dict(p), "paths": to_path_dict(p)}))
    r = _res(voltas, tmp_path)
    assert r["sente"] == "" and r["pergunta"] == "" and report._pergunta(r) == ""


def test_confortavel_nao_manda_voltar_atras_por_ser_mais_lento():
    ev = {"verdict": "piorou", "revert": [("arb_r", "3")], "delta": 0.3, "changes": [("arb_r", "3", "4")]}
    conforto.no_teste(ev, "traseira", "bem")
    assert "revert" not in ev and report._resultado(ev) == ("", "Mais lento, mas confortável")
    ev = {"verdict": "melhorou", "delta": -0.3, "changes": []}
    conforto.no_teste(ev, "bem", "traseira")
    assert report._resultado(ev)[1] == "Mais rápido, mas dá trabalho"


def test_nao_volta_a_um_setup_rapido_que_deu_trabalho(voltas, tmp_path):
    arb = lambda r: next(it for it in r["completo"]["folha"] if it["pids"] == ["arb_f"])["proposto"]
    normal = _res(voltas, tmp_path, stints=2)
    a, b = normal["stints"]
    for l, t in [(l, 90.0) for l in a.laps] + [(l, 91.0) for l in b.laps]:
        l.meta["lap_time_antes"], l.meta["lap_time"] = l.meta["lap_time"], t
    try:
        assert arb(_res(voltas, tmp_path, stints=2)) == "4"  # o mais rápido
        assert arb(_res(voltas, tmp_path, stints=2, s1="traseira")) == "5"
    finally:
        for l in a.laps + b.laps:
            l.meta["lap_time"] = l.meta.pop("lap_time_antes")


def _volta(correcoes, n=5):
    """Uma curva de 6 s com o volante a 60 graus e tantas correções de 8 graus."""
    t = np.arange(0, 10, 1 / 60)
    curva = (t > 2) & (t < 8)
    graus = np.where(curva, 60 * np.sin(np.pi * (t - 2) / 6), 0.0)
    graus += np.where((t > 4) & (t < 6), 8 * np.sin(2 * np.pi * correcoes * (t - 4) / 2), 0.0) if correcoes else 0
    return SimpleNamespace(meta={"steer_max": 7.85, "valid": True, "volta_stint": n}, data={
        "t": t, "steer": np.radians(graus) / 7.85, "speed": np.full(len(t), 40.0), "yaw_rate": np.where(curva, 0.25, 0.0)})


def test_correcoes_ao_volante():
    assert conforto.correcoes(_volta(0)) == 0  # virar e endireitar não é uma correção
    assert conforto.correcoes(_volta(4)) >= 4
    assert np.isnan(conforto.correcoes(SimpleNamespace(meta={}, data={})))
    st = lambda *cs: SimpleNamespace(laps=[_volta(c) for c in cs], cond={})
    assert conforto.trabalho([st(0, 0, 0), st(4, 4, 4)])["antes"] == 0
    assert conforto.trabalho([st(4, 4, 4), st(4, 4, 4)])["antes"] is None  # sem diferença certa não se compara
    assert conforto.trabalho([st(4)]) is None


def test_so_fala_do_esforco_quando_mudou(voltas, tmp_path):
    r = _res(voltas, tmp_path)
    assert "volante" not in report._pergunta({**r, "esforco": {"agora": 30, "antes": None}})
    assert "corriges mais o volante" in report._pergunta({**r, "esforco": {"agora": 30, "antes": 21}})


def test_a_app_guarda_a_resposta_e_refaz_o_relatorio(tmp_path):
    app = App(tmp_path, tmp_path / "rel", Ligacao(tmp_path, SimpleNamespace(on_setup=None)))
    p = {"carro": "C", "pista": "P", "tipo": "corrida", "setup": "abc", "sente": "bem"}
    antes = app._dados_de()
    assert app.referencia("conforto", json.dumps(p).encode()) == {}
    assert conforto.ler(tmp_path, "C", "P", "corrida") == {"abc": "bem"} and not conforto.ler(tmp_path, "C", "P", "qualificacao")
    assert app._dados_de() >= max(antes, conforto.ficheiro(tmp_path).stat().st_mtime)
    assert app.referencia("conforto", json.dumps({**p, "sente": "talvez"}).encode())["erro"]


def test_com_trabalho_a_app_responde_mesmo_com_um_teste_por_decidir(voltas, tmp_path):
    """A mudança anterior ainda não tem veredicto, mas o piloto já disse que o carro lhe dá trabalho: conta o que ele diz."""
    r = _res(voltas, tmp_path, stints=2, s2="traseira")
    for it in r["completo"]["folha"]:
        if it["pids"] == ["arb_f"]:
            it.update(muda=False, por_testar={"de": "4", "para": "5"})
    r["completo"]["mudancas"] = []
    assert report.agora({**r, "sente": ""})["titulo"] == "Agora conduz"
    # no Corvette a barra da frente de 4 para 5 é mais macia: o carro roda mais, que é o que dá trabalho à traseira.
    # Com o teste a ir nesse sentido, primeiro desfaz-se só esse (22/12/2026); a sugestão normal fica para depois.
    ag = report.agora(r)
    assert [(i["pids"], i["de"], i["para"]) for i in ag["itens"]] == [(["arb_f"], "5", "4")]
