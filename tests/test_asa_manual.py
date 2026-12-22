"""A tabela de apoio dos manuais guia a asa; os graus vêm dos setups do jogo e as voltas do piloto afinam."""

from types import SimpleNamespace

import pytest

from driverdna.setup import biblioteca
from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import asa_manual, com_manual, gerar, perfil
from driverdna.setup.table import SetupTable

CAR, SPA, HUNGARO, FUJI = "Chevrolet Corvette Z06 GT3.R", "Circuit de Spa-Francorchamps - Grand Prix Pits", "Hungaroring", "Fuji International Speedway - Grand Prix"


def _setup(wing="7.5°"):
    alt = {"RideHeight": "51.0 mm"}
    return read_setup({"Chassis": {"Rear": {"RearWingAngle": wing}, "LeftFront": alt, "RightFront": alt, "LeftRear": alt, "RightRear": alt}})


@pytest.fixture
def table(tmp_path):
    t = SetupTable(tmp_path, CAR)
    for nome, w in (("high_downforce_sprint.sto", "9.5°"), ("medium_downforce_sprint.sto", "6.5°"), ("high_downforce_wet.sto", "9.0°")):
        biblioteca.guarda(tmp_path, t.spec["id"], "Lime Rock Park", {"nome": nome, "modificado": 0}, _setup(w))  # carregados noutra pista
    return t


def _diag(graus=0.0):
    return SimpleNamespace(symptoms=[], balance={("meio", "rapida"): graus}, speed={})


def _stint(wing, tempo, diag=None):
    laps = [SimpleNamespace(lap_time=tempo + x, meta={"valid": True}) for x in (0.0, 0.1, 0.05, 0.1)]
    return SimpleNamespace(params=_setup(wing), laps=laps, cond={"track_c": 30, "wet": False}, diag=diag)


def _asa(f):
    return next(it for it in f["folha"] if it["nome"] == "Asa traseira")


def test_pista_de_apoio_medio_leva_a_asa_para_a_do_setup_medio_do_jogo(table):
    a = _asa(gerar(CAR, SPA, {"track_c": 25}, _setup("8.5°"), table, []))
    assert a["muda"] and a["proposto"].startswith("6.5") and "médio" in a["porque"]


def test_pista_de_muito_apoio_sobe_a_asa_mas_no_maximo_2_graus_de_cada_vez(table):
    a = _asa(gerar(CAR, HUNGARO, {"track_c": 25}, _setup("5.5°"), table, []))
    assert a["proposto"].startswith("7.5")


def test_alto_medio_aceita_tudo_o_que_esteja_entre_os_dois(table):
    assert asa_manual(_setup("7.5°"), table, FUJI)["delta"] == 0
    assert asa_manual(_setup("5.5°"), table, FUJI)["delta"] == 1.0


def test_sem_setup_do_jogo_nao_inventa_graus_e_diz_o_que_falta(tmp_path):
    t = SetupTable(tmp_path, CAR)
    f = gerar(CAR, SPA, {"track_c": 25}, _setup("9.5°"), t, [])
    assert not _asa(f)["muda"]
    assert any("apoio médio" in x and "iRacing Setups" in x for x in f["nao_sei"])


def test_as_voltas_do_piloto_mandam_mais_do_que_a_tabela(table):
    solta = _diag(-1.0)
    assert asa_manual(_setup("8.5°"), table, SPA, solta)["delta"] == 0  # traseira leve: não se tira asa
    pior = [_stint("6.5°", 140.6), _stint("8.5°", 140.0)]
    assert asa_manual(_setup("8.5°"), table, SPA, _diag(), pior)["delta"] == 0  # já testou e foi pior
    assert asa_manual(_setup("8.5°"), table, SPA, _diag(), pior[1:])["delta"] == -2.0


def test_medida_nas_voltas_so_da_lugar_ao_manual_quando_nao_pede_nada(table):
    m = asa_manual(_setup("8.5°"), table, SPA, _diag())
    fica = {"estado": "fica", "titulo": "Asa e alturas ficam", "porque": "x", "viu": [], "asa": 0.0, "frente": 0.0, "tras": 0.0}
    assert com_manual(fica, m)["asa"] == -2.0 and com_manual(fica, m)["estado"] == "muda"
    toca = {**fica, "estado": "muda", "frente": 1.5}
    assert com_manual(toca, m) == toca
    assert com_manual(fica, asa_manual(_setup("5.5°"), table, HUNGARO), perde=True) == fica  # já perde na reta: não sobe asa


def test_chuva_e_pista_fora_da_tabela_ficam_de_fora(table):
    assert not _asa(gerar(CAR, "Pista Inventada", {"track_c": 25}, _setup("8.5°"), table, []))["muda"]
    assert not _asa(gerar(CAR, SPA, {"track_c": 15, "wet": True}, _setup("8.5°"), table, []))["muda"]


def test_monza_e_apoio_medio_como_no_manual():
    assert perfil("Autodromo Nazionale Monza")["apoio"] == "médio"
