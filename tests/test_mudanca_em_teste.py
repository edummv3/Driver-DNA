"""Depois de aplicares uma mudança, a app espera pelas voltas (Watkins Glen, 21/12/2026).

Caso real: Lamborghini Temerario, 10 voltas com a barra traseira em 3. A app pediu a barra mais rígida;
ele mudou para 4 (e para 2) e a folha mandava voltar a 3, porque era o valor do melhor stint."""

import json
import os
import time
from types import SimpleNamespace

from driverdna.setup import biblioteca
from driverdna.setup.params import read_setup
from driverdna.setup.report import agora
from driverdna.setup.setup_completo import gerar
from driverdna.setup.table import SetupTable

CAR = "Lamborghini Temerario GT3"
TRACK = "Watkins Glen - Boot"


def _setup(arb_r="3", arb_f="4", camber="-4.0 deg", preload="110 Nm", tc="4 (TC)"):
    return read_setup({"Chassis": {"Front": {"ArbBlades": arb_f}, "Rear": {"ArbBlades": arb_r, "DiffPreload": preload},
                                   "LeftFront": {"Camber": camber}, "RightFront": {"Camber": camber},
                                   "InCarAdjustments": {"TractionControlSetting": tc}}})


def _stint(params, tempos=(104.6, 104.9, 105.0, 104.5, 104.9)):
    laps = [SimpleNamespace(lap_time=t, meta={"valid": True, "motivo": ""}) for t in tempos]
    return SimpleNamespace(params=params, laps=laps, cond={"track_c": 24, "wet": False}, diag=None)


def _barra(f):
    return next(it for it in f["folha"] if "arb_r" in it["pids"])


def test_mudanca_aplicada_fica_e_espera_pelas_voltas(tmp_path):
    table = SetupTable(tmp_path, CAR)
    voltas = _stint(_setup(arb_r="3"))
    for novo in ("4", "2"):
        f = gerar(CAR, TRACK, {"track_c": 24, "wet": False}, _setup(arb_r=novo), table, [voltas])
        b = _barra(f)
        assert not b["muda"] and b["proposto"] == novo  # não manda voltar a 3
        assert b["por_testar"] == {"de": "3", "para": novo}
        assert not any("arb_r" in m["pids"] for m in f["mudancas"])
        ag = agora({"completo": f, "advice": None, "last": None})
        assert ag["titulo"] == "Agora conduz" and not ag["itens"] and "Conduz à vontade" in ag["frase"] and f"de 3 para {novo}" in ag["frase"]


def test_so_volta_atras_com_voltas_que_o_provem(tmp_path):
    table = SetupTable(tmp_path, CAR)
    antes = _stint(_setup(arb_r="3"), (104.5, 104.6, 104.7, 104.6))
    depois = _stint(_setup(arb_r="4"), (105.4, 105.5, 105.6, 105.5))  # com a barra em 4 ficou mais lento
    f = gerar(CAR, TRACK, {"track_c": 24, "wet": False}, _setup(arb_r="4"), table, [antes, depois])
    b = _barra(f)
    assert b["muda"] and b["proposto"] == "3" and not b.get("por_testar")


def test_outro_setup_inteiro_volta_ao_melhor(tmp_path):
    table = SetupTable(tmp_path, CAR)
    voltas = _stint(_setup())
    outro = _setup(arb_r="1", arb_f="2", preload="80 Nm", tc="6 (TC)")  # 4 coisas diferentes: não é um teste
    f = gerar(CAR, TRACK, {"track_c": 24, "wet": False}, outro, table, [voltas])
    assert _barra(f)["proposto"] == "3" and not _barra(f).get("por_testar")


def test_biblioteca_ignora_invalid_loadtype_e_mudancas_tuas(tmp_path):
    base = _setup()
    assert biblioteca.guarda(tmp_path, "c", TRACK, {"nome": "INVALID_LOADTYPE", "modificado": 0}, base) is None
    p1 = biblioteca.guarda(tmp_path, "c", TRACK, {"nome": "baseline.sto", "modificado": 0}, base)
    assert p1
    # o jogo deixou DriverSetupIsModified a 0 depois de ele mexer na barra: não é um exemplo oficial
    assert biblioteca.guarda(tmp_path, "c", TRACK, {"nome": "baseline.sto", "modificado": 0}, _setup(arb_r="4")) is None
    assert biblioteca.guarda(tmp_path, "c", TRACK, {"nome": "baseline.sto", "modificado": 0}, base) == p1  # a mesma leitura não repete
    ex = biblioteca.carrega(tmp_path, "c", TRACK)
    assert [e["nome"] for e in ex] == ["baseline.sto"]


def test_biblioteca_antiga_so_conta_a_primeira_leitura(tmp_path):
    """Leituras gravadas antes desta correção (sem 'lido_em'): conta a primeira de cada ficheiro."""
    pasta = tmp_path / "setup" / "c" / "biblioteca"
    pasta.mkdir(parents=True)
    from driverdna.setup.params import to_raw_dict
    agora_s = time.time()
    for i, (nome, arb) in enumerate((("INVALID_LOADTYPE", "3"), ("baseline.sto", "3"), ("baseline.sto", "2"), ("baseline.sto", "4"))):
        f = pasta / f"x{i}.json"
        f.write_text(json.dumps({"nome": nome, "origem": "?", "pista": TRACK, "setup": to_raw_dict(_setup(arb_r=arb))}), encoding="utf-8")
        os.utime(f, (agora_s + i * 20, agora_s + i * 20))
    ex = biblioteca.carrega(tmp_path, "c", TRACK)
    assert len(ex) == 1 and ex[0]["params"]["arb_r"].value.raw == "3"
