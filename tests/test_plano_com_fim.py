"""O plano da barra no Temerario: aparece no Agora, conta as voltas e acaba sozinho quando há voltas que cheguem."""

import json
from types import SimpleNamespace

from driverdna.setup import objetivo
from driverdna.setup.params import read_setup
from driverdna.setup.report import agora
from driverdna.setup.setup_completo import gerar
from driverdna.setup.table import SetupTable

CAR = "Lamborghini Temerario GT3"
TRACK = "Watkins Glen - Boot"
PLANO = {"pista": "Watkins Glen", "titulo": "Teste da barra traseira", "valores": {"arb_r": "4", "camber_lf": "-4.0 deg", "camber_rf": "-4.0 deg"},
         "porque": {"arb_r": "A frente não vira."}, "aviso": {"arb_r": "Sentido provável, não confirmado."},
         "voltas": 5, "aquecimento": 2, "depois": "Se a frente virar menos, experimenta 2."}


def _setup(arb_r="3", camber="-4.0 deg"):
    return read_setup({"Chassis": {"Rear": {"ArbBlades": arb_r}, "LeftFront": {"Camber": camber}, "RightFront": {"Camber": camber}}})


def _stint(params, n):
    laps = [SimpleNamespace(lap_time=104.8, meta={"valid": True, "motivo": "", "volta_stint": i + 1}) for i in range(n)]
    return SimpleNamespace(params=params, laps=laps, cond={"track_c": 24, "wet": False}, diag=None)


def _plano(tmp_path):
    table = SetupTable(tmp_path, CAR)
    from pathlib import Path
    (Path(table.path).parent).mkdir(parents=True, exist_ok=True)
    (Path(table.path).parent / "alvo.json").write_text(json.dumps(PLANO), encoding="utf-8")
    return table


def test_plano_pede_a_barra_e_a_cambagem(tmp_path):
    table = _plano(tmp_path)
    atual = _setup(camber="-3.7 deg")
    f = gerar(CAR, TRACK, {"track_c": 24, "wet": False}, atual, table, [_stint(_setup(), 10)])
    pids = {p for m in f["mudancas"] for p in m["pids"]}
    assert "arb_r" in pids and "camber_lf" in pids
    ag = agora({"completo": f, "advice": None, "last": None, "params": atual, "table": table})
    barra = next(i for i in ag["itens"] if "arb_r" in i["pids"])
    assert barra["para"] == "4" and "provável" in barra["aviso"]


def test_plano_aplicado_conta_as_voltas_que_faltam(tmp_path):
    table = _plano(tmp_path)
    antes = _stint(_setup(), 10)
    f = gerar(CAR, TRACK, {"track_c": 24, "wet": False}, _setup(arb_r="4"), table, [antes, _stint(_setup(arb_r="4"), 4)])
    ag = agora({"completo": f, "advice": None, "last": None})
    assert ag["titulo"] == "Agora conduz" and "Já tens 2 voltas" in ag["frase"] and "Conduz à vontade" in ag["frase"]  # 4 voltas, 2 de aquecimento


def test_plano_acaba_quando_ha_voltas_que_cheguem(tmp_path):
    table = _plano(tmp_path)
    lento = _stint(_setup(arb_r="4"), 7)
    for l in lento.laps:
        l.lap_time = 106.5  # bem mais lento do que antes: há resposta
    f = gerar(CAR, TRACK, {"track_c": 24, "wet": False}, _setup(arb_r="4"), table, [_stint(_setup(), 10), lento])
    assert f["alvo"] is None  # agora mandam as voltas, não o plano


def test_plano_so_aparece_no_setup_do_seu_tipo(tmp_path):
    table = _plano(tmp_path)  # sem tipo: é de corrida
    ver = lambda tipo: (gerar(CAR, TRACK, {"track_c": 24, "wet": False}, _setup(), table, [_stint(_setup(), 10)], tipo=tipo)["alvo"] or {}).get("titulo")
    assert [ver(t) for t in ("", "corrida", "qualificacao", "endurance")] == [PLANO["titulo"], PLANO["titulo"], None, None]
    objetivo.escolher(tmp_path, CAR, TRACK, "qualificacao")
    assert ver(None) is None  # sem dizer o tipo, vale o setup aberto na app
    quali = dict(PLANO, tipo="qualificacao", titulo="Plano da qualificação")
    (table.path.parent / "alvo.json").write_text(json.dumps([PLANO, quali]), encoding="utf-8")
    assert [ver(t) for t in ("corrida", "qualificacao", "endurance")] == [PLANO["titulo"], quali["titulo"], None]
