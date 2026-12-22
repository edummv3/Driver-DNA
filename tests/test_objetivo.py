"""Para que é o setup: o que o iRacing diz, a escolha do piloto, o combustível e o que não se pode comparar."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from driverdna.setup import demo, objetivo, report
from driverdna.setup.engine import run
from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import melhor_stint
from driverdna.storage import load_laps

CAR, PISTA = "Lamborghini Temerario GT3", "Pista"
DEPOSITO = {"DriverCarFuelMaxLtr": 104.0, "DriverCarMaxFuelPct": 1.0, "DriverCarEstLapTime": 110.0}
CORRIDA = [{"SessionNum": 0, "SessionLaps": "unlimited", "SessionTime": "180.0000 sec", "SessionType": "Practice"},
           {"SessionNum": 1, "SessionLaps": 2, "SessionTime": "300.0000 sec", "SessionType": "Lone Qualify"},
           {"SessionNum": 2, "SessionLaps": "unlimited", "SessionTime": "2700.0000 sec", "SessionType": "Race"}]


def _jogo(sessoes=CORRIDA, atual=0):
    return objetivo.do_jogo(sessoes, atual, DEPOSITO)


def test_o_jogo_sugere_a_corrida_mesmo_no_treino_dela():
    j = _jogo()
    assert (j["tipo"], j["minutos"], j["tanque_l"], j["voltas_quali"], j["em_quali"]) == ("corrida", 45.0, 104.0, 2.0, False)
    assert _jogo(atual=1)["em_quali"]
    assert _jogo([*CORRIDA[:2], dict(CORRIDA[2], SessionTime="21600.0000 sec")])["tipo"] == "endurance"
    por_voltas = _jogo([*CORRIDA[:2], dict(CORRIDA[2], SessionTime="unlimited", SessionLaps=100)])  # 100 voltas de 110 s: 3 horas
    assert (por_voltas["tipo"], por_voltas["voltas"]) == ("endurance", 100.0)
    assert _jogo(CORRIDA[:1])["tipo"] == ""  # um treino não diz para que corrida é


def test_quem_escolhe_e_o_piloto(tmp_path):
    ler = lambda: objetivo.ler(tmp_path, CAR, PISTA)
    objetivo.guarda_jogo(tmp_path, CAR, PISTA, _jogo())
    assert (ler()["tipo"], ler()["sugere"]) == ("", "Corrida de 45 min")  # o jogo só sugere
    assert objetivo.plano(ler(), [], {})["linhas"] == []
    objetivo.escolher(tmp_path, CAR, PISTA, "endurance")
    objetivo.guarda_jogo(tmp_path, CAR, PISTA, _jogo(atual=1))
    assert (ler()["tipo"], ler()["sugere"]) == ("endurance", "Qualificação")  # a escolha fica até ele a mudar
    objetivo.escolher(tmp_path, CAR, PISTA, "sessao")
    objetivo.guarda_jogo(tmp_path, CAR, PISTA, _jogo(CORRIDA[:1]))
    assert (ler()["nome"], ler()["minutos"]) == ("Corrida de 45 min", 45.0)
    objetivo.escolher(tmp_path, CAR, PISTA, "")
    assert ler()["tipo"] == "" and objetivo.ler(tmp_path, CAR, "Outra")["tipo"] == ""
    for mau in ("outra coisa", "sessao"):  # "sessao" sem corrida nenhuma indicada pelo jogo
        with pytest.raises(ValueError):
            objetivo.escolher(tmp_path, CAR, PISTA, mau)


def _stint(litros, tempo=109.0, n=4, gasto=3.5, tipo=None, fuel="54.0 L"):
    laps = [SimpleNamespace(lap_time=tempo, data={"fuel": [litros - i * gasto]}, meta={"valid": True, "fuel_used": gasto, **({"objetivo": tipo} if tipo else {})}) for i in range(n)]
    return SimpleNamespace(laps=laps, params=read_setup({"Chassis": {"Rear": {"FuelLevel": fuel}}}), cond={}, diag=None)


def _comb(tmp_path, tipo, stints, jogo=None, fuel="54.0 L"):
    objetivo.guarda_jogo(tmp_path, CAR, PISTA, jogo or _jogo(CORRIDA[:1]))
    objetivo.escolher(tmp_path, CAR, PISTA, tipo)
    return objetivo.plano(objetivo.ler(tmp_path, CAR, PISTA), stints, read_setup({"Chassis": {"Rear": {"FuelLevel": fuel}}}))["linhas"][0]


def test_combustivel_pelo_consumo_medido(tmp_path):
    st = [_stint(54)]
    est, txt = _comb(tmp_path, "corrida", st)  # 3600 / 109 = 34 voltas, mais 2, a 3,5 L
    assert est == "medido" and "126 L para cerca de 34 voltas" in txt and "pelo menos 1 paragem" in txt
    assert "14 L chegam para 2 voltas" in _comb(tmp_path, "qualificacao", st)[1]
    txt = _comb(tmp_path, "endurance", st)[1]
    assert "29 voltas" in txt and "Não sei quanto dura" in txt
    assert "33,3 gal" in _comb(tmp_path, "corrida", st, fuel="14.3 gal")[1]
    assert _comb(tmp_path, "corrida", [_stint(54, n=1)])[0] == "nao_sei"
    assert _comb(tmp_path, "corrida", [])[0] == "nao_sei"


def test_tempos_com_outro_peso_ou_outro_objetivo_nao_se_comparam():
    assert objetivo.diferenca(_stint(54), _stint(54, n=9)) == ""  # mais voltas com a mesma carga é o mesmo teste
    assert "54 para 100 L" in objetivo.diferenca(_stint(54), _stint(100))
    assert "qualificação" in objetivo.diferenca(_stint(54, tipo="qualificacao"), _stint(54, tipo="corrida"))
    assert objetivo.diferenca(_stint(54), _stint(54, tipo="corrida")) == ""  # voltas antigas não têm objetivo gravado
    leve, pesado = _stint(15, tempo=107.5), _stint(100, tempo=109.5)
    assert melhor_stint([leve, pesado])[0] is pesado


def _grava(root, litros2):
    t = datetime(2026, 12, 20, 21)
    demo.run_stint(root, demo.BASE_SETUP_IMPERIAL, t, 5, 11, rivals=False)
    s2 = demo.set_value(demo.BASE_SETUP_IMPERIAL, "Chassis.FrontBrakes.ArbBlades", "5")
    demo.run_stint(root, s2, t + timedelta(minutes=25), 11, 12, session_t0=1500.0, rivals=False)
    for f in root.rglob("*.json"):  # o segundo stint sai com 'litros2' e tem o número da volta desde as boxes
        g = f.with_suffix(".csv.gz")
        if not g.exists():
            continue
        m = json.loads(f.read_text())
        m["volta_stint"], m["fuel_used"] = m["lap_index"], 3.0
        f.write_text(json.dumps(m))
    laps = load_laps(root)
    for l in laps:
        if l.meta["setup"] != laps[0].meta["setup"]:
            l.data["fuel"] = l.data["fuel"] + litros2 - 50.0
    return laps


def test_o_objetivo_nao_mexe_no_teste_da_barra(tmp_path):
    laps = _grava(tmp_path, 50.0)
    car, track = laps[0].meta["car"], laps[0].meta["track"]
    antes = run(laps, tmp_path, [])[0]
    assert antes["completo"]["objetivo"]["linhas"] == []
    objetivo.guarda_jogo(tmp_path, car, track, _jogo())
    objetivo.escolher(tmp_path, car, track, "sessao")
    depois = run(laps, tmp_path, [])[0]
    ver = lambda r: ([(i["pids"], i["de"], i["para"]) for i in report.agora(r)["itens"]], [(h["verdict"], h.get("delta")) for h in r["history"]],
                     [(i["nome"], i["proposto"]) for i in r["completo"]["folha"]])
    assert ver(antes) == ver(depois)
    h = report.documento([depois])
    assert "Corrida de 45 min" in h and "Só teoria" in h and "Medido nas tuas voltas" in h and "Ritmo em 9 voltas seguidas" in h
    assert "<b>Corrida de 45 min</b>" in h  # desenho A: o tipo escolhido aparece no topo


def test_teste_com_outro_combustivel_fica_sem_conclusao(tmp_path):
    r = run(_grava(tmp_path, 90.0), tmp_path, [])[0]
    ev = r["history"][-1]
    assert ev["incomparavel"] and "revert" not in ev and "inconclusivo" in ev["verdict"]
    assert "50 para 90 L" in report.documento([r])


def test_a_app_guarda_a_escolha(tmp_path):
    from driverdna.app import App
    from driverdna.live import Ligacao

    app = App(tmp_path / "dados", tmp_path / "rel", Ligacao(tmp_path / "dados", SimpleNamespace(on_setup=None)))
    pede = lambda tipo: app.referencia("objetivo", json.dumps({"carro": CAR, "pista": PISTA, "tipo": tipo}).encode())
    assert pede("corrida") == {} and objetivo.ler(app.dados, CAR, PISTA)["nome"] == "Corrida de 1 hora"
    assert app._dados_de() >= objetivo.ficheiro(app.dados).stat().st_mtime  # o relatório refaz-se
    assert "erro" in pede("x")


def test_sessao_do_iracing_muda_sem_nova_informacao():
    from driverdna.sources.iracing import IRacingSource

    class IR(dict):
        session_info_update, var_headers_names = 1, []
        __missing__ = lambda self, k: None

    src = IRacingSource()
    src.ir = IR(SessionNum=0, SessionInfo={"Sessions": CORRIDA}, WeekendInfo={"TrackDisplayName": "P", "SubSessionID": 7}, DriverInfo=dict(DEPOSITO))
    src._refresh_meta()
    assert src._meta["sessao"]["tipo"] == "corrida" and not src._meta["sessao"]["em_quali"]
    src.ir["SessionNum"] = 1
    src._refresh_meta()
    assert src._meta["sessao"]["em_quali"]
