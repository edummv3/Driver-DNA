"""Um setup é um carro, uma pista e um tipo: começar, retomar e nunca misturar."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from driverdna.app import App
from driverdna.live import Ligacao, resumo
from driverdna.pistas import curto
from driverdna.setup import demo, objetivo, report
from driverdna.setup.engine import run
from driverdna.setup.params import read_setup, to_path_dict, to_raw_dict
from driverdna.storage import load_laps

T0 = datetime(2026, 12, 20, 21)
ASA = "Chassis.Rear.RearWingAngle"


def _stint(root, minutos, seed, tipo="", asa=None, n=4):
    antes = set(root.rglob("*.json"))
    s = demo.set_value(demo.BASE_SETUP_IMPERIAL, ASA, asa) if asa else demo.BASE_SETUP_IMPERIAL
    demo.run_stint(root, s, T0 + timedelta(minutes=minutos), n, seed, session_t0=minutos * 60.0, rivals=False)
    for f in set(root.rglob("*.json")) - antes:
        if tipo and f.with_suffix(".csv.gz").exists():
            f.write_text(json.dumps(dict(json.loads(f.read_text()), objetivo=tipo)))


def _onde(root):
    m = load_laps(root)[0].meta
    return m["car"], m["track"]


def test_voltas_antigas_ficam_no_primeiro_tipo_escolhido(tmp_path):
    _stint(tmp_path, 0, 11)
    car, track = _onde(tmp_path)
    tipos = lambda: {(s["tipo"], s["voltas"]) for s in resumo(tmp_path)["setups"]}
    assert tipos() == {("", 4)}
    objetivo.escolher(tmp_path, car, track, "corrida")
    assert tipos() == {("corrida", 4)}
    objetivo.escolher(tmp_path, car, track, "qualificacao")  # outro setup: não leva as voltas do primeiro
    assert tipos() == {("corrida", 4)}
    _stint(tmp_path, 30, 12, "qualificacao")
    assert tipos() == {("corrida", 4), ("qualificacao", 4)}


def test_tipos_diferentes_nao_partilham_testes(tmp_path):
    _stint(tmp_path, 0, 11, "corrida")
    _stint(tmp_path, 25, 12, "qualificacao", "5.5 degrees")
    _stint(tmp_path, 50, 13, "corrida")
    res = {r["tipo"]: r for r in run(load_laps(tmp_path), tmp_path, [])}
    assert set(res) == {"corrida", "qualificacao"}
    assert [len(r["stints"]) for r in res.values()] == [1, 1] and not res["corrida"]["history"]
    assert res["qualificacao"]["completo"]["objetivo"]["tipo"] == "qualificacao"
    h = report.documento(list(res.values()))
    assert "class='sessao corrida'" in h and "class='sessao qualificacao'" in h


def test_o_setup_da_garagem_so_vale_para_o_setup_aberto(tmp_path):
    _stint(tmp_path, 0, 11, "corrida")
    _stint(tmp_path, 25, 12, "qualificacao", "5.5 degrees")
    car, track = _onde(tmp_path)
    p = read_setup(demo.set_value(demo.BASE_SETUP_IMPERIAL, ASA, "8.5 degrees"))
    pasta = run(load_laps(tmp_path), tmp_path, [])[0]["table"].path.parent
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "ultimo_setup.json").write_text(json.dumps({"setup": to_raw_dict(p), "paths": to_path_dict(p)}))
    objetivo.escolher(tmp_path, car, track, "qualificacao")
    objetivo.na_garagem(tmp_path, car, track)
    asa = {r["tipo"]: report._no_carro(r)["wing"].value.raw for r in run(load_laps(tmp_path), tmp_path, [])}
    assert asa["qualificacao"].startswith("8.5") and not asa["corrida"].startswith("8.5")


def test_retomar_nao_muda_a_duracao(tmp_path):
    objetivo.guarda_jogo(tmp_path, "C", "P", {"tipo": "corrida", "minutos": 45.0, "voltas": None})
    objetivo.escolher(tmp_path, "C", "P", "sessao")
    objetivo.escolher(tmp_path, "C", "P", "endurance")
    marca = objetivo.ficheiro(tmp_path).stat().st_mtime_ns
    objetivo.abrir(tmp_path, "C", "P", "corrida")
    assert objetivo.ler(tmp_path, "C", "P")["nome"] == "Corrida de 45 min"
    assert objetivo.ler(tmp_path, "C", "P", "endurance")["nome"] == "Endurance"
    assert objetivo.ficheiro(tmp_path).stat().st_mtime_ns == marca  # só mudar de setup não refaz o relatório


def test_a_escolha_da_versao_anterior_continua_a_valer(tmp_path):
    _stint(tmp_path, 0, 11)
    car, track = _onde(tmp_path)
    f = objetivo.ficheiro(tmp_path)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"escolha": {f"{car}|{track}": {"tipo": "corrida", "minutos": 45.0, "voltas": None, "sessao": True}}}))
    ver = lambda: ([(s["tipo"], s["voltas"]) for s in resumo(tmp_path)["setups"]], objetivo.ler(tmp_path, car, track, "corrida")["nome"])
    assert ver() == ([("corrida", 4)], "Corrida de 45 min")
    objetivo.abrir(tmp_path, car, track, "corrida")
    objetivo.escolher(tmp_path, car, track, "endurance")
    assert ver() == ([("corrida", 4)], "Corrida de 45 min")


def test_a_app_lista_os_setups_com_o_ponto_em_que_estao(tmp_path):
    dados = tmp_path / "dados"
    _stint(dados, 0, 11, "corrida", n=8)
    car, track = _onde(dados)
    report.render(run(load_laps(dados), dados, []), tmp_path / "rel")
    app = App(dados, tmp_path / "rel", Ligacao(dados, SimpleNamespace(on_setup=None)))
    app.pedir = lambda rota: True
    s, = app.estado()["setups"]
    assert s["feito"] and s["voltas"] == 8 and s["mapa"]["d"].startswith("M") and s["estado"] not in ("A preparar", "Ainda sem voltas")
    pede = lambda rota, tipo: app.referencia(rota, json.dumps({"carro": car, "pista": track, "tipo": tipo}).encode())
    assert pede("objetivo", "endurance") == {}
    e = app.estado()
    assert {(x["tipo"], x["estado"]) for x in e["setups"]} == {("corrida", s["estado"]), ("endurance", "Ainda sem voltas")}
    assert set(e["sitios"][0]["tipos"]) == {"corrida", "endurance"}
    assert pede("abrir", "corrida") == {} and len(app.estado()["setups"]) == 1  # um setup começado por engano, sem voltas, sai da lista


@pytest.mark.parametrize("pista, nome", [("Autodromo Nazionale Monza", ("Monza", "")), ("Circuit de Spa-Francorchamps - Grand Prix Pits", ("Spa-Francorchamps", "Grand Prix Pits")),
                                         ("Autódromo José Carlos Pace - Grand Prix", ("Interlagos", "Grand Prix")), ("Watkins Glen International - Boot", ("Watkins Glen", "Boot")),
                                         ("Pista", ("Pista", "")), ("Circuit", ("Circuit", "")), ("", ("", ""))])
def test_nome_curto_da_pista(pista, nome):
    assert curto(pista) == nome
