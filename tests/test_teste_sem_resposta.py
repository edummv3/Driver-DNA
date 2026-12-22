"""Uma mudança já conduzida, mas cujas voltas ainda não decidem, fica (Watkins Glen, 22/12/2026).

Caso real: Lamborghini Temerario. Barra traseira 3 -> 4 melhorou; depois 4 -> 5 com a cambagem da frente
-4.0 -> -3.7, 3 voltas, veredicto inconclusivo. A folha mandava voltar a 4 (valor do melhor stint) e o motor
pedia a barra ainda mais rígida. Vale para qualquer peça e para duas mudanças juntas."""

from types import SimpleNamespace

from driverdna.setup.params import read_setup
from driverdna.setup.report import agora
from driverdna.setup.setup_completo import _em_teste, gerar
from driverdna.setup.table import SetupTable

CAR = "Lamborghini Temerario GT3"
TRACK = "Watkins Glen - Boot"
COND = {"track_c": 24, "wet": False}


def _setup(arb_r="3", arb_f="4", camber="-4.0 deg", preload="110 Nm", tc="4 (TC)"):
    return read_setup({"Chassis": {"Front": {"ArbBlades": arb_f}, "Rear": {"ArbBlades": arb_r, "DiffPreload": preload},
                                   "LeftFront": {"Camber": camber}, "RightFront": {"Camber": camber},
                                   "InCarAdjustments": {"TractionControlSetting": tc}}})


def _stint(params, tempos):
    laps = [SimpleNamespace(lap_time=t, meta={"valid": True, "motivo": ""}) for t in tempos]
    return SimpleNamespace(params=params, laps=laps, cond=COND, diag=None)


def _item(f, pid):
    return next(it for it in f["folha"] if pid in it["pids"])


B3 = (105.0, 104.87, 105.02, 104.62, 104.88, 105.07, 104.48)
B4 = (104.39, 104.41, 105.05, 103.98, 104.21)
PERTO = (104.60, 104.17, 103.97)  # 3 voltas ao nível das de antes: ainda não decide


def test_caso_real_barra_5_e_cambagem_ficam(tmp_path):
    table = SetupTable(tmp_path, CAR)
    garagem = _setup(arb_r="5", camber="-3.7 deg")
    stints = [_stint(_setup(arb_r="3"), B3), _stint(_setup(arb_r="4"), B4), _stint(garagem, PERTO)]
    assert set(_em_teste(garagem, stints)) == {"arb_r", "camber_lf", "camber_rf"}
    f = gerar(CAR, TRACK, COND, garagem, table, stints)
    b = _item(f, "arb_r")
    assert not b["muda"] and b["proposto"] == "5" and b["por_testar"] == {"de": "4", "para": "5"}  # não manda voltar a 4
    c = _item(f, "camber_lf")
    assert not c["muda"] and c.get("por_testar")
    assert not f["mudancas"]
    ag = agora({"completo": f, "advice": None, "last": None})
    assert ag["titulo"] == "Agora conduz" and not ag["itens"] and "Conduz à vontade" in ag["frase"]


def test_outra_peca_diferencial_fica(tmp_path):
    table = SetupTable(tmp_path, CAR)
    garagem = _setup(preload="80 Nm")
    stints = [_stint(_setup(), B4), _stint(garagem, PERTO)]
    f = gerar(CAR, TRACK, COND, garagem, table, stints)
    d = _item(f, "diff_preload")
    assert not d["muda"] and d["por_testar"]["para"] == "80 Nm"


def test_duas_mudancas_juntas_ficam_as_duas(tmp_path):
    table = SetupTable(tmp_path, CAR)
    garagem = _setup(preload="80 Nm", tc="6 (TC)")
    stints = [_stint(_setup(), B4), _stint(garagem, PERTO)]
    f = gerar(CAR, TRACK, COND, garagem, table, stints)
    for pid in ("diff_preload", "tc"):
        it = _item(f, pid)
        assert not it["muda"] and it.get("por_testar"), pid
    assert not f["mudancas"]


def test_piorou_volta_atras(tmp_path):
    table = SetupTable(tmp_path, CAR)
    garagem = _setup(arb_r="5", preload="80 Nm")
    stints = [_stint(_setup(arb_r="4"), B4), _stint(garagem, (105.6, 105.5, 105.7, 105.6))]  # bem mais lento
    assert _em_teste(garagem, stints) == {}
    f = gerar(CAR, TRACK, COND, garagem, table, stints)
    assert _item(f, "arb_r")["proposto"] == "4" and _item(f, "diff_preload")["proposto"] == "110 Nm"


def test_tres_ajustes_juntos_e_outro_setup(tmp_path):
    garagem = _setup(arb_r="5", arb_f="2", preload="80 Nm")
    stints = [_stint(_setup(), B4), _stint(garagem, PERTO)]
    assert _em_teste(garagem, stints) == {}


def test_esquerda_e_direita_contam_como_um_ajuste(tmp_path):
    garagem = _setup(arb_r="5", camber="-3.7 deg")
    stints = [_stint(_setup(arb_r="4"), B4), _stint(garagem, PERTO)]
    assert set(_em_teste(garagem, stints)) == {"arb_r", "camber_lf", "camber_rf"}


def test_confortavel_com_a_barra_5_nao_reverte_nada(tmp_path):
    """22/12/2026: barra 5 e cambagem -3,7 em teste e o piloto diz que está confortável."""
    table = SetupTable(tmp_path, CAR)
    garagem = _setup(arb_r="5", camber="-3.7 deg")
    ultimo = _stint(garagem, PERTO)
    ultimo.sente = "bem"
    stints = [_stint(_setup(arb_r="3"), B3), _stint(_setup(arb_r="4"), B4), ultimo]
    f = gerar(CAR, TRACK, COND, garagem, table, stints)
    assert not f["mudancas"]
    assert _item(f, "arb_r")["proposto"] == "5" and _item(f, "camber_lf")["proposto"].startswith("-3.7")
