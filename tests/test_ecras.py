"""Os ecrãs da app têm de servir qualquer carro e pista, também quando ainda há poucos dados."""

import json
import re
from datetime import datetime

import pytest

from driverdna.setup import demo, report
from driverdna.setup.arranque import plano
from driverdna.setup.engine import run
from driverdna.setup.params import from_raw_dict, read_setup, setup_hash, to_path_dict, to_raw_dict
from driverdna.setup.setup_completo import gerar
from driverdna.setup.table import SetupTable
from driverdna.storage import load_laps

VETTE, MCLAREN, NOVO, FORMULA = "Chevrolet Corvette Z06 GT3.R", "McLaren 720S GT3 EVO", "Carro Novo GT3", "Dallara F3"
SECO, CHUVA = {"track_c": 28.0, "air_c": 20.0, "wet": False}, {"track_c": 18.0, "air_c": 15.0, "wet": True}
MONOLUGAR = {"TiresAero": {"AeroSettings": {"FrontFlapAngle": "14 deg", "RearWingAngle": "10 deg"}},
             "Chassis": {"Front": {"ArbSetting": "3", "ToeIn": "-1.0 mm", "PushrodLength": "5 mm"}, "LeftFront": {"SpringDefl": "3 mm"}}}
SEM_ASA = {"Suspension": {"LeftFront": {"Camber": "-2.0 deg", "SpringPerchOffset": "2.5 in"}, "RightFront": {"Camber": "-2.0 deg", "SpringPerchOffset": "2.5 in"},
                          "LeftRear": {"RideHeight": "4.7 in"}, "RightRear": {"RideHeight": "4.7 in"}, "Rear": {"ArbSetting": "2"}}}


def _novo(tmp_path, car, setup, cond=SECO, track="Suzuka International Racing Course - Grand Prix"):
    p, t = read_setup(setup), SetupTable(tmp_path, car)
    return report.sem_voltas(car, track, cond, p, t, plano(car, track, cond, p, t), gerar(car, track, cond, p, t))


def _texto(res) -> str:
    return re.sub(r"<(style|script).*?</\1>|<[^>]+>", " ", report.documento([res]), flags=re.S)


@pytest.mark.parametrize("cond", [SECO, CHUVA])
@pytest.mark.parametrize("car, setup", [(VETTE, demo.BASE_SETUP_IMPERIAL), (MCLAREN, demo.BASE_SETUP_IMPERIAL), (NOVO, demo.BASE_SETUP_IMPERIAL),
                                        (FORMULA, MONOLUGAR), ("Global Mazda MX-5 Cup", SEM_ASA), (NOVO, {})])
def test_carro_sem_voltas_tem_todos_os_ecras(tmp_path, car, setup, cond):
    h = report.documento([_novo(tmp_path, car, setup, cond)])
    assert all(f"data-ecra='{k}'" in h for k, _ in report.ECRAS)
    if car != VETTE:
        assert "Corvette" not in h


def test_folha_mostra_ajustes_que_so_alguns_carros_tem(tmp_path):
    t = _texto(_novo(tmp_path, FORMULA, MONOLUGAR))
    assert all(x in t for x in ("Asa dianteira", "14°", "Comprimento do pushrod", "-1.0 mm"))
    assert "Defl" not in t  # leituras do jogo não são ajustes


def test_ajuste_desconhecido_sobrevive_a_gravacao_e_nao_muda_a_impressao_digital():
    p = read_setup(MONOLUGAR)
    q = from_raw_dict(json.loads(json.dumps(to_raw_dict(p))), to_path_dict(p))
    assert {k: v.value.raw for k, v in p.items()} == {k: v.value.raw for k, v in q.items()}
    sem = {k: v for k, v in p.items() if not k.startswith("extra:")}
    assert len(sem) < len(p) and setup_hash(sem) == setup_hash(p)


def test_carro_sem_asa(tmp_path):
    res = _novo(tmp_path, "Global Mazda MX-5 Cup", SEM_ASA)
    assert "data-peca='asa'" not in report.documento([res])
    assert "asa já está no máximo" not in _texto(res)


def test_sentido_da_barra_segue_o_manual_de_cada_carro(tmp_path):
    serve = lambda car: report._serve("arb_f", SetupTable(tmp_path, car))
    assert "Mais macia (número mais alto)" in serve(VETTE)
    assert "Mais macia (número mais baixo)" in serve("BMW M4 GT3 EVO")
    assert "número" not in serve(NOVO)


def test_chuva_no_mercedes_conta_ao_contrario(tmp_path):
    aviso = lambda n: [a["txt"] for a in plano("Mercedes-AMG GT3 2020", "Sebring", CHUVA, read_setup({"Chassis": {"InCarAdjustments": {"AbsSetting": n}}}),
                                               SetupTable(tmp_path, "Mercedes-AMG GT3 2020"))["avisos"]]
    assert any("entre 1 e 5" in t for t in aviso("9")) and not aviso("3")


def test_voltas_com_carro_sem_manual_nao_inventam_cliques(tmp_path):
    demo.run_stint(tmp_path, demo.BASE_SETUP_IMPERIAL, datetime(2026, 12, 20, 21), 8, 11, rivals=False)
    for f in tmp_path.rglob("*.json"):
        if f.with_suffix(".csv.gz").exists():
            f.write_text(json.dumps(dict(json.loads(f.read_text()), car=NOVO, track="Pista Nova")))
    res = run([l for l in load_laps(tmp_path) if l.meta.get("setup")], tmp_path, [])[0]
    ag = report.agora(res)
    assert ag["itens"]
    for m in ag["itens"]:
        assert m["para"]
        if m["pids"][0].startswith("arb"):
            assert m["n"] is None and m["para"] in ("mais macia", "mais rígida")
    assert "Corvette" not in report.documento([res])
