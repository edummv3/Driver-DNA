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
    f = gerar(CAR, TRACK, {"track_c": 49, "wet": False}, atual, table, [_stint(melhor, [109.05, 109.07, 109.05, 109.2, 109.3, 109.1])])
    linhas = {it["nome"]: it for it in f["folha"]}
    assert linhas["Asa traseira"]["proposto"] == "7.5°"  # entre o que soltou a traseira (5,5) e o máximo (9,5)
    assert linhas["Barra estabilizadora (frente)"]["proposto"] == "6"  # o melhor stint
    # menos asa, mas sem prova na telemetria de que a traseira foge: a barra fica como no melhor stint
    assert linhas["Barra estabilizadora (trás)"]["proposto"] == "0"
    assert linhas["Molas (trás)"]["proposto"] == "325 N/mm"  # valor já visto no jogo
    assert linhas["Cambagem dianteira"]["proposto"] == "-3.5°"  # 14 °C de diferença -> 3 cliques menos negativa
    assert not linhas["Cambagem traseira"]["muda"]  # 2 °C: está bem
    assert all(it["confianca"] in ("alta", "média", "baixa") for it in f["folha"])
    assert f["afinacao"] and all(g["faz"] for g in f["afinacao"])


def test_plano_escolhido_manda_na_folha(tmp_path):
    import json

    table = SetupTable(tmp_path, CAR)
    atual = _setup(wing="5.5°", arb_r="1", spring_r="350 N/mm", camber_f="-3.8°")
    table.registar(atual)
    table.path.parent.mkdir(parents=True, exist_ok=True)
    (table.path.parent / "alvo.json").write_text(json.dumps({
        "pista": "Monza", "titulo": "Plano", "nota": "teste",
        "valores": {"wing": "7.5°", "arb_r": "2", "spring_lr": "325 N/mm", "spring_rr": "325 N/mm",
                    "camber_lf": "-3.5°", "camber_rf": "-3.5°", "arb_f": "5"}}), encoding="utf-8")
    f = gerar(CAR, TRACK, {"track_c": 49}, atual, table, [])
    m = {it["nome"]: (it["atual"], it["proposto"]) for it in f["mudancas"]}
    assert m == {"Asa traseira": ("5.5°", "7.5°"), "Barra estabilizadora (trás)": ("1", "2"),
                 "Molas (trás)": ("350 N/mm", "325 N/mm"), "Cambagem dianteira": ("-3.8°", "-3.5°")}
    assert f["alvo"]["titulo"] == "Plano"
    assert all(it["serve"] for it in f["mudancas"])  # cada mudança diz para que serve
    assert gerar(CAR, "Spa-Francorchamps", {}, atual, table, [])["alvo"] is None  # o plano é só desta pista


def test_pressao_nao_desce_do_minimo(tmp_path):
    table = SetupTable(tmp_path, CAR)
    atual = _setup()
    table.registar(atual)
    ref = {"pressoes_quente_kpa": {"lf": 176, "rf": 172, "lr": 175, "rr": 170}}  # pede ~6 kPa a menos
    from driverdna.setup import setup_completo as sc
    out = []
    sc._pressoes(atual, table, ref, {}, out)
    assert out[0]["proposto"] == "159 kPa" and not out[0]["muda"] and "mínimo" in out[0]["porque"]


def test_cambagem_nao_muda_com_temperaturas_de_poucas_voltas(tmp_path):
    table = SetupTable(tmp_path, CAR)
    atual = _setup()
    table.registar(atual)
    curto = _stint(atual, [109.5, 109.6])  # só 2 voltas: o interior a 14 °C não conta ainda
    f = gerar(CAR, TRACK, {"track_c": 47}, atual, table, [curto])
    cam = next(it for it in f["folha"] if it["nome"] == "Cambagem dianteira")
    assert not cam["muda"] and "estabilizado" in cam["porque"]


def test_sem_voltas_nao_inventa(tmp_path):
    table = SetupTable(tmp_path, CAR)
    atual = _setup(wing="9.5°")
    f = gerar(CAR, "Spa-Francorchamps", {}, atual, table, [])
    asa = next(it for it in f["folha"] if it["nome"] == "Asa traseira")
    assert not asa["muda"] and asa["confianca"] == "baixa"
