"""Antes de sair para a pista: referência + condições -> mudanças com valores válidos."""

from pathlib import Path

from driverdna.setup.arranque import plano, referencia, tempo_esperado
from driverdna.setup.params import read_setup
from driverdna.setup.table import SetupTable

CAR = "Chevrolet Corvette Z06 GT3.R"
REF = [{"carro": "corvette z06 gt3", "pista": "monza", "data": "2026-12-20", "fonte": "teste",
        "condicoes": {"track_c": 22, "wet": False}, "volta_qualificacao_s": 105.735, "vmax_kmh": 268, "apoio": "baixo"}]


def _setup(wing="9.5°", camber_f="-4.0°", temps_f=("89C, 99C, 105C", "105C, 99C, 89C")):
    return read_setup({"TiresAero": {"LeftFront": {"StartingPressure": "159 kPa", "LastHotPressure": "186 kPa", "LastTempsOMI": temps_f[0]},
                                     "RightFront": {"StartingPressure": "159 kPa", "LastHotPressure": "180 kPa", "LastTempsIMO": temps_f[1]}},
                       "Chassis": {"LeftFront": {"Camber": camber_f}, "RightFront": {"Camber": camber_f},
                                   "Rear": {"WingAngle": wing}}})


def test_referencia_por_carro_e_pista():
    assert referencia(CAR, "Autodromo Nazionale Monza", REF)["vmax_kmh"] == 268
    assert referencia(CAR, "Spa-Francorchamps", REF) is None
    assert referencia("BMW M4 GT3", "Autodromo Nazionale Monza", REF) is None


def test_tempo_corrigido_pela_temperatura():
    t = tempo_esperado(REF[0], {"track_c": 50, "wet": False})
    assert 105.735 + 0.5 < t["lo"] < t["hi"] < 105.735 + 1.0
    assert tempo_esperado(REF[0], {"track_c": 50, "wet": True})["dif_c"] is None  # molhado: não se compara


def test_asa_alta_em_pista_de_pouco_apoio(tmp_path):
    params = _setup()
    pl = plano(CAR, "Autodromo Nazionale Monza", {"track_c": 48, "air_c": 27}, params, SetupTable(tmp_path, CAR), REF)
    ids = [m["id"] for m in pl["mudancas"]]
    assert "asa" in ids
    asa = next(m for m in pl["mudancas"] if m["id"] == "asa")
    assert asa["de"] == "9.5°" and "7.5" in asa["para"]  # salto ainda não conhecido: diz quanto, sem inventar o valor
    assert any(i.startswith("camber") for i in ids)  # interior 16 °C mais quente


def test_asa_baixa_nao_mexe(tmp_path):
    pl = plano(CAR, "Autodromo Nazionale Monza", {"track_c": 30}, _setup(wing="3.0°", temps_f=("95C, 97C, 99C", "99C, 97C, 95C")),
               SetupTable(tmp_path, CAR), REF)
    assert pl["mudancas"] == []


def test_com_chuva_nao_mexe_na_asa_e_avisa(tmp_path):
    pl = plano(CAR, "Autodromo Nazionale Monza", {"track_c": 18, "wetness": 4}, _setup(), SetupTable(tmp_path, CAR), REF)
    assert not any(m["id"] == "asa" for m in pl["mudancas"])
