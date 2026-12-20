"""Setup completo: todos os parâmetros de uma vez, valores válidos e confiança em cada linha."""

from types import SimpleNamespace

from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import gerar, melhor_stint
from driverdna.setup.table import SetupTable

CAR = "Chevrolet Corvette Z06 GT3.R"
TRACK = "Autodromo Nazionale Monza"


def _setup(wing="5.5°", arb_f="5", arb_r="1", spring_r="350 N/mm", camber_f="-3.8°"):
    return read_setup({
        "TiresAero": {"LeftFront": {"StartingPressure": "159 kPa", "LastHotPressure": "183 kPa", "LastTempsOMI": "84C, 92C, 98C"},
                      "RightFront": {"StartingPressure": "159 kPa", "LastHotPressure": "178 kPa", "LastTempsIMO": "98C, 92C, 84C"},
                      "LeftRear": {"StartingPressure": "159 kPa", "LastHotPressure": "180 kPa", "LastTempsOMI": "88C, 89C, 90C"},
                      "RightRear": {"StartingPressure": "159 kPa", "LastHotPressure": "175 kPa", "LastTempsIMO": "90C, 89C, 88C"}},
        "Chassis": {"Front": {"ArbBlades": arb_f}, "Rear": {"ArbBlades": arb_r, "WingAngle": wing},
                    "LeftFront": {"Camber": camber_f, "SpringRate": "120 N/mm"}, "RightFront": {"Camber": camber_f, "SpringRate": "120 N/mm"},
                    "LeftRear": {"Camber": "-3.1°", "SpringRate": spring_r}, "RightRear": {"Camber": "-3.1°", "SpringRate": spring_r}}})


def _stint(params, tempos):
    laps = [SimpleNamespace(lap_time=t, meta={"valid": True, "fuel_used": 3.6}) for t in tempos]
    return SimpleNamespace(params=params, laps=laps, cond={"track_c": 49, "wet": False}, diag=None)


def test_melhor_stint_pela_media_das_rapidas():
    a = _stint(_setup(), [110.0, 110.2, 110.4])
    b = _stint(_setup(), [109.1, 109.0, 109.2, 111.0])
    assert melhor_stint([a, b])[0] is b
    assert melhor_stint([_stint(_setup(), [109.0])])[0] is None  # menos de 3 voltas não chega


def test_folha_completa_monza(tmp_path):
    table = SetupTable(tmp_path, CAR)
    melhor = _setup(wing="9.5°", arb_f="6", arb_r="0", spring_r="325 N/mm")
    table.registar(melhor)
    atual = _setup()
    table.registar(atual)
    f = gerar(CAR, TRACK, {"track_c": 49, "wet": False}, atual, table, [_stint(melhor, [109.05, 109.07, 109.05])])
    linhas = {it["nome"]: it for it in f["folha"]}
    assert linhas["Asa traseira"]["proposto"] == "7.5°"  # entre o que soltou a traseira (5,5) e o máximo (9,5)
    assert linhas["Barra estabilizadora (frente)"]["proposto"] == "6"  # o melhor stint
    assert linhas["Barra estabilizadora (trás)"]["proposto"] == "1"  # menos asa: 1 clique mais macia que no melhor stint
    assert linhas["Molas (trás)"]["proposto"] == "325 N/mm"  # valor já visto no jogo
    assert linhas["Cambagem dianteira"]["proposto"] == "-3.5°"  # 14 °C de diferença -> 3 cliques menos negativa
    assert not linhas["Cambagem traseira"]["muda"]  # 2 °C: está bem
    assert all(it["confianca"] in ("alta", "média", "baixa") for it in f["folha"])
    assert f["afinacao"] and all(g["faz"] for g in f["afinacao"])


def test_sem_voltas_nao_inventa(tmp_path):
    table = SetupTable(tmp_path, CAR)
    atual = _setup(wing="9.5°")
    f = gerar(CAR, "Spa-Francorchamps", {}, atual, table, [])
    asa = next(it for it in f["folha"] if it["nome"] == "Asa traseira")
    assert not asa["muda"] and asa["confianca"] == "baixa"
