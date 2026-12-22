"""O piloto diz o que lhe dá trabalho e há uma mudança em teste nesse sentido: primeiro desfaz-se essa, e só essa.

Caso real (Temerario, Watkins Glen, 22/12/2026): barra traseira 3 -> 4 fez o carro rodar mais (medido), depois
4 -> 5 com a cambagem da frente -4,0 -> -3,7, ainda sem veredicto. A barra não tem manual neste carro: o lado
vem do teste 3 -> 4. A cambagem menos negativa tira frente (sabe-se pela peça)."""

from types import SimpleNamespace

import numpy as np

from driverdna.setup import report
from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import gerar
from driverdna.setup.table import SetupTable

CAR = "Lamborghini Temerario GT3"
TRACK = "Watkins Glen - Boot"
COND = {"track_c": 24, "wet": False}
ZONAS = [(f, c) for f in ("entrada", "meio", "saida") for c in ("lenta", "media", "rapida")]


def _setup(arb_r="3", camber="-4.0 deg", preload="110 Nm"):
    return read_setup({"Chassis": {"Front": {"ArbBlades": "4"}, "Rear": {"ArbBlades": arb_r, "DiffPreload": preload},
                                   "LeftFront": {"Camber": camber}, "RightFront": {"Camber": camber}}})


def _diag(us, ruido, semente):
    rng, cls = np.random.default_rng(semente), ("lenta", "media", "rapida")
    passes = [SimpleNamespace(corner=i + 1, resid={f: us + ruido * rng.normal() for f in ("entrada", "meio", "saida")}) for i in range(3) for _ in range(5)]
    return SimpleNamespace(balance={z: us for z in ZONAS}, symptoms=[], passes=passes, corners=[{"n": i + 1, "cls": c, "apex_m": 500.0 * i} for i, c in enumerate(cls)])


def _stint(params, tempos, us, ruido=0.0, semente=0):
    laps = [SimpleNamespace(lap_time=t, meta={"valid": True, "motivo": ""}) for t in tempos]
    return SimpleNamespace(params=params, laps=laps, cond=COND, diag=_diag(us, ruido, semente), sente="")


def _res(tmp_path, stints, sente):
    table = SetupTable(tmp_path, CAR)
    garagem = stints[-1].params
    f = gerar(CAR, TRACK, COND, garagem, table, stints)
    return {"completo": f, "sente": sente, "stints": stints, "table": table, "params": garagem, "advice": None, "last": stints[-1],
            "arranque": {"mudancas": []}}


B3 = (105.0, 104.87, 105.02, 104.62, 104.88, 105.07, 104.48)
B4 = (104.39, 104.41, 105.05, 103.98, 104.21)
PERTO = (104.60, 104.17, 103.97)


def _caso(tmp_path, sente, us_teste=0.45):
    st = [_stint(_setup("3"), B3, 0.45), _stint(_setup("4"), B4, 0.25), _stint(_setup("5", "-3.7 deg"), PERTO, us_teste)]
    return report.agora(_res(tmp_path, st, sente))


def test_traseira_desfaz_so_a_barra(tmp_path):
    ag = _caso(tmp_path, "traseira", us_teste=0.05)  # com o teste o carro passou a rodar mais
    assert [(i["pids"], i["de"], i["para"]) for i in ag["itens"]] == [(["arb_r"], "5", "4")]
    assert "no teste de 3 para 4 o carro passou a rodar mais" in ag["itens"][0]["porque"]
    assert "cambagem" in ag["frase"].lower() and "-3.7" in ag["frase"]  # a cambagem fica


def test_frente_desfaz_so_a_cambagem(tmp_path):
    ag = _caso(tmp_path, "frente", us_teste=0.6)  # com o teste saiu mais de frente
    assert [(i["pids"], i["de"], i["para"]) for i in ag["itens"]] == [(["camber_lf", "camber_rf"], "-3.7 deg", "-4.0 deg")]
    assert "barra" in ag["frase"].lower()


def test_sem_teste_conduzido_segue_a_sugestao_normal(tmp_path):
    st = [_stint(_setup("3"), B3, 0.45), _stint(_setup("4"), B4, 0.25)]
    r = _res(tmp_path, st, "traseira")
    r["completo"] = gerar(CAR, TRACK, COND, _setup("5"), r["table"], st)  # mudou na garagem, ainda sem voltas
    r["params"] = _setup("5")
    from driverdna.setup.conforto import desfaz

    testes = [it for it in r["completo"]["folha"] if it.get("por_testar")]
    assert testes and desfaz("traseira", testes, st, r["table"].spec) == ([], None)


def test_teste_que_nao_explica_nao_se_desfaz(tmp_path):
    from driverdna.setup.conforto import desfaz

    # só o diferencial em teste, com mais pré-carga (prende a traseira) e o carro igual: não explica a traseira
    st = [_stint(_setup("4"), B4, 0.25), _stint(_setup("4", preload="140 Nm"), PERTO, 0.25)]
    r = _res(tmp_path, st, "traseira")
    testes = [it for it in r["completo"]["folha"] if it.get("por_testar")]
    assert testes and desfaz("traseira", testes, st, r["table"].spec)[0] == []


def test_sem_saber_se_ha_mais_um_passo_diz_o_que_fazer(tmp_path):
    from driverdna.setup.params import parse_value

    table = SetupTable(tmp_path, CAR)
    for v in ("2", "3", "4", "5"):
        table.registar(read_setup({"Chassis": {"Rear": {"ArbBlades": v}}}))
    p = read_setup({"Chassis": {"Rear": {"ArbBlades": "5"}}})["arb_r"]
    txt = report._sem_passo(p, parse_value("6"), table)
    assert "acima de 5" in txt and "de 2 a 5" in txt and "fica em 5" in txt
    assert report._sem_passo(p, None, table)  # sem saber o lado, no extremo do que se viu
    assert report._sem_passo(p, parse_value("4"), table) == ""  # dentro do que o jogo já mostrou
