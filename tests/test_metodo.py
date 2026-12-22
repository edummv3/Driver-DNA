"""Revisão do método de setup (20/12/2026): pressões no mínimo, sem regra de apoio pela tua velocidade, aero nas curvas rápidas."""

from types import SimpleNamespace

from driverdna.setup.arranque import plano
from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import gerar
from driverdna.setup.table import SetupTable

CAR = "Chevrolet Corvette Z06 GT3.R"
TRACK = "Autodromo Nazionale Monza"


def _setup(pressao="159 kPa", quente=("183 kPa", "178 kPa", "180 kPa", "175 kPa"), wing="7.5°", crown_frio=False):
    mid = "80C" if crown_frio else "92C"
    t = {"lf": f"84C, {mid}, 98C", "rf": f"98C, {mid}, 84C", "lr": "88C, 89C, 90C", "rr": "90C, 89C, 88C"}
    return read_setup({
        "TiresAero": {"LeftFront": {"StartingPressure": pressao, "LastHotPressure": quente[0], "LastTempsOMI": t["lf"]},
                      "RightFront": {"StartingPressure": pressao, "LastHotPressure": quente[1], "LastTempsIMO": t["rf"]},
                      "LeftRear": {"StartingPressure": pressao, "LastHotPressure": quente[2], "LastTempsOMI": t["lr"]},
                      "RightRear": {"StartingPressure": pressao, "LastHotPressure": quente[3], "LastTempsIMO": t["rr"]}},
        "Chassis": {"Front": {"ArbBlades": "6"}, "Rear": {"ArbBlades": "1", "WingAngle": wing},
                    "LeftRear": {"RideHeight": "58.0 mm"}, "RightRear": {"RideHeight": "58.0 mm"}}})


REF = [{"carro": "corvette z06 gt3", "pista": "monza", "data": "2026-12-20", "fonte": "teste", "apoio": "baixo",
        "pressoes_quente_kpa": {"lf": 195, "rf": 195, "lr": 195, "rr": 195}}]


def test_limite_de_159_kpa(tmp_path):
    table = SetupTable(tmp_path, CAR)
    p = _setup()["pressure_lf"]
    assert table.limites(p) == (159, None)
    assert table.info(p).lo_known
    assert table.target(p, -1) == (None, "limite")


def test_limite_so_vale_em_kpa(tmp_path):
    table = SetupTable(tmp_path, CAR)
    p = _setup(pressao="23.1 psi")["pressure_lf"]
    assert table.limites(p) == (None, None)


def test_arranque_nao_segue_a_pressao_a_quente_de_um_video(tmp_path):
    table = SetupTable(tmp_path, CAR)
    pl = plano(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(), table, REF)
    assert not [m for m in pl["mudancas"] if m["id"].startswith("pressao")]  # já está no mínimo: nada a fazer


def test_arranque_poe_a_pressao_no_minimo(tmp_path):
    from driverdna.setup import biblioteca

    table = SetupTable(tmp_path, CAR)
    # sem exemplos não há prova: não mexe
    assert not [m for m in plano(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(pressao="165 kPa"), table, REF)["mudancas"]
                if m["id"].startswith("pressao")]
    biblioteca.guarda(tmp_path, table.spec["id"], TRACK, {"nome": "iracing_sprint.sto", "modificado": 0}, _setup())
    (table.path.parent / "pneus_medidos.json").unlink(missing_ok=True)
    pl = plano(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(pressao="165 kPa"), table, REF)
    pr = [m for m in pl["mudancas"] if m["id"].startswith("pressao")]
    assert pr and all("159" in m["para"] for m in pr)


def test_folha_nunca_abaixo_do_minimo(tmp_path):
    table = SetupTable(tmp_path, CAR)
    # a quente acima da referência: a regra antiga baixava a pressão a frio para ~150 kPa
    f = gerar(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(quente=("200 kPa",) * 4), table, [])
    pr = next(it for it in f["folha"] if it["nome"] == "Pressão a frio (as 4)")
    assert pr["proposto"].startswith("159") and not pr["muda"]


def test_pneus_nao_pedem_mais_pressao_em_seco(tmp_path):
    from driverdna.setup.advisor import tyre_report

    table = SetupTable(tmp_path, CAR)
    tips = tyre_report(_setup(crown_frio=True), table)["tips"]
    assert not [t for t in tips if t["param"].startswith("pressure")]


def test_sem_regra_de_apoio_pela_tua_velocidade(tmp_path):
    from driverdna.setup.advisor import car_checks

    table = SetupTable(tmp_path, CAR)
    diag = SimpleNamespace(speed={"vmax_kmh": 245, "limiter_s_per_lap": 0})
    assert not [c for c in car_checks(_setup(), table, diag) if "Velocidade máxima" in c["txt"]]


def test_traseira_a_fugir_nas_rapidas_e_aerodinamica(tmp_path):
    table = SetupTable(tmp_path, CAR)
    f = gerar(CAR, TRACK, {"track_c": 30, "wet": False}, _setup(), table, [])
    g = next(g for g in f["afinacao"] if "curvas rápidas" in g["se"])
    assert [x["nome"] for x in g["faz"]] == ["Asa"]
    assert not any("Barra" in x["nome"] for x in g["faz"])
