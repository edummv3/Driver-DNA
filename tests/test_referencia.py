"""Volta de outro piloto (CSV da Garage 61) face à do piloto. Voltas inventadas, com diferenças conhecidas."""

import json
import urllib.request
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from driverdna import referencia as R
from driverdna.setup import demo, report
from driverdna.setup.engine import run
from driverdna.storage import Lap, load_laps

L = 4000.0
CURVAS = [(800, 25.0), (2000, 40.0), (3200, 30.0)]


def _perfil(d, curvas=CURVAS, trava=(150, 150, 150)):
    """Velocidade por distância: a fundo a 70 m/s, queda antes de cada curva e subida em 300 m."""
    v = np.full(len(d), 70.0)
    for (m, vmin), tr in zip(curvas, trava):
        v = np.minimum(v, np.interp(d, [m - tr, m, m + 300], [70.0, vmin, 70.0]))
    return v


def _amostras(**k):
    """A volta a 60 amostras por segundo, como o iRacing a grava."""
    g = np.linspace(0, L, 40001)
    v = _perfil(g, **k)
    t = np.r_[0, np.cumsum(np.diff(g) * 2 / (v[1:] + v[:-1]))]
    ts = np.arange(0, t[-1], 1 / 60)
    d = np.interp(ts, t, g)
    v = _perfil(d, **k)
    descer = np.gradient(v) < -1e-3
    return {"t": ts, "dist": d, "speed": v, "brake": descer * 0.8, "throttle": 1.0 - descer, "gear": np.where(v < 45, 2.0, 5.0)}, float(t[-1])


def _csv(x, kmh=False, tempo=False, sep=","):
    cab = ["Speed", "LapDistPct", "Brake", "Throttle", "Gear"] + ["Time"] * tempo
    cols = [x["speed"] * (3.6 if kmh else 1), x["dist"] / L, x["brake"], x["throttle"], x["gear"]] + [x["t"]] * tempo
    return "\n".join([sep.join(cab)] + [sep.join(f"{v:.7g}" for v in r) for r in zip(*cols)])


def _lap(x, tempo):
    return Lap({"sim": "iRacing", "car": "Carro", "track": "Pista", "track_length": L, "lap_time": tempo, "valid": True}, x)


def _compara(**eu):
    a, ta = _amostras(**eu)
    b, tb = _amostras()
    return R.comparar(R.de_lap(_lap(a, ta)), R.de_csv(R.ler_csv(_csv(b)), L)), ta - tb


@pytest.mark.parametrize("opcoes", [{}, {"kmh": True}, {"tempo": True}, {"sep": ";"}])
def test_tempo_da_volta_sai_do_csv(opcoes):
    x, t = _amostras()
    assert R.de_csv(R.ler_csv(_csv(x, **opcoes)), L).tempo == pytest.approx(t, abs=0.02)


def test_csv_com_menos_amostras_usa_a_distancia_e_a_velocidade():
    x, t = _amostras()
    assert R.de_csv(R.ler_csv(_csv({k: v[::6] for k, v in x.items()})), L).tempo == pytest.approx(t, rel=0.01)


def test_amostras_da_volta_seguinte_nao_contam():
    x, t = _amostras()
    linhas = _csv(x).split("\n")
    assert R.de_csv(R.ler_csv("\n".join(linhas + linhas[1:40])), L).tempo == pytest.approx(t, abs=0.02)


def test_voltas_iguais_nao_tem_diferenca():
    c, _ = _compara()
    assert abs(c["total"]) < 0.02 and len(c["curvas"]) == 3
    assert all(abs(x["perde"]) < 0.02 for x in c["curvas"])


def test_mais_lento_a_meio_da_segunda_curva():
    c, dif = _compara(curvas=[(800, 25.0), (2000, 35.0), (3200, 30.0)])
    assert c["total"] == pytest.approx(dif, abs=0.03)
    assert sum(x["perde"] for x in c["curvas"]) == pytest.approx(c["total"], abs=1e-6)
    pior = max(c["curvas"], key=lambda x: x["perde"])
    assert pior["m"] == pytest.approx(2000, abs=10) and pior["perde"] == pytest.approx(dif, abs=0.04)
    assert pior["eu"]["vmin"] == pytest.approx(126, abs=1) and pior["ref"]["vmin"] == pytest.approx(144, abs=1)


def test_trava_mais_cedo():
    c, dif = _compara(trava=(150, 150, 200))
    pior = max(c["curvas"], key=lambda x: x["perde"])
    assert pior["m"] == pytest.approx(3200, abs=10) and pior["perde"] == pytest.approx(dif, abs=0.04)
    assert (pior["ref"]["trava"] - pior["eu"]["trava"]) * R.PASSO == pytest.approx(50, abs=4)


def test_outra_pista_e_ficheiros_maus_sao_recusados():
    a, ta = _amostras()
    b, _ = _amostras(curvas=[(400, 25.0), (1400, 25.0), (2600, 25.0)])
    with pytest.raises(R.ErroReferencia, match="desta pista"):
        R.comparar(R.de_lap(_lap(a, ta)), R.de_csv(R.ler_csv(_csv(b)), L))
    for mau in ("", "a,b\n" + "1,2\n" * 200, "\n".join(_csv(a).split("\n")[:900])):
        with pytest.raises(R.ErroReferencia):
            R.ler_csv(mau)


def test_tempo_no_nome_do_ficheiro():
    assert R.tempo_no_nome("Garage 61 - Lamborghini - Watkins Glen - 01.44.483.csv") == pytest.approx(104.483)
    assert R.tempo_no_nome("volta 2026.12.20.csv") is None and R.tempo_no_nome("") is None


def test_relatorio_e_app(tmp_path):
    from driverdna.app import App, servidor
    from driverdna.live import Ligacao, resumo
    from tests.test_app import IRacingFalso

    dados = tmp_path / "dados"
    demo.run_stint(dados, demo.BASE_SETUP_IMPERIAL, datetime(2026, 12, 20, 21), 8, 11, rivals=False)
    laps = load_laps(dados)
    carro, pista = laps[0].meta["car"], laps[0].meta["track"]
    html = lambda: report.documento(run(load_laps(dados), dados, []))  # noqa: E731
    assert "A usar uma volta" not in html()
    melhor = min((l for l in laps if l.meta["valid"]), key=lambda l: l.lap_time)
    x = melhor.data
    texto = "Speed,LapDistPct,Brake,Throttle,Gear\n" + "\n".join(
        f"{v * 1.02:.6g},{d / melhor.meta['track_length']:.7g},{b:.4g},{t:.4g},{g:.0f}" for v, d, b, t, g in zip(x["speed"], x["dist"], x["brake"], x["throttle"], x["gear"]))
    app = App(dados, tmp_path / "rel", Ligacao(dados, IRacingFalso()))
    s, url = servidor(app)
    try:
        def pede(rota, corpo):
            return json.load(urllib.request.urlopen(urllib.request.Request(url + rota, json.dumps(corpo).encode(), method="POST")))

        assert "erro" in pede("referencia", {"carro": carro, "pista": pista, "nome": "x.csv", "csv": "lixo"})
        assert R.marca(dados) == 0.0
        antes = resumo(dados)["total"]
        assert pede("referencia", {"carro": carro, "pista": pista, "nome": "../../x.csv", "csv": texto}) == {}
        assert R.marca(dados) > 0 and app._dados_de() >= R.marca(dados)
        assert resumo(dados)["total"] == antes == len(load_laps(dados))  # a referência nunca conta como volta do piloto
        assert "A usar uma volta de outro piloto" in html() and "Outro piloto" not in html()
        assert not list(Path(tmp_path).glob("*.csv"))
        assert pede("referencia/tirar", {"carro": carro, "pista": pista}) == {}
        assert "A usar uma volta" not in html()
    finally:
        s.shutdown()
        s.server_close()


def _c(saida=0, topo=0, vmin=150, dif=0, reta=500):
    return {"reta_m": reta, "saida_eu": 150.0, "saida_ref": 150.0 + saida, "topo_eu": 250.0, "topo_ref": 250.0 + saida + topo,
            "eu": {"vmin": vmin - dif}, "ref": {"vmin": vmin}}


@pytest.mark.parametrize("curvas, tipos", [
    ([_c(topo=5), _c(topo=6)], ["arrasto"]),
    ([_c(topo=8), _c(topo=0)], []),  # só numa reta: pode ser vácuo
    ([_c(saida=9, topo=5), _c(saida=9, topo=5)], []),  # saiu mais depressa da curva: é condução
    ([_c(vmin=200, dif=5), _c(vmin=210, dif=6)], ["apoio"]),
    ([_c(vmin=200, dif=5), _c(vmin=210, dif=-1)], []),
    ([_c(vmin=80, dif=4), _c(vmin=90, dif=5)], ["mecanica"]),
    ([_c(topo=5, vmin=200, dif=5), _c(topo=5, vmin=210, dif=6)], ["tudo"]),
])
def test_pistas_para_o_setup_so_com_o_que_se_repete(curvas, tipos):
    assert [s["tipo"] for s in R.sinais_setup({"curvas": curvas})] == tipos


def test_erro_repetido_na_entrada_conta_como_conducao():
    from types import SimpleNamespace as S

    c, _ = _compara(curvas=[(800, 25.0), (2000, 35.0), (3200, 30.0)], trava=(150, 110, 150))  # trava 40 m mais tarde e passa mais lento
    novo = lambda **k: S(**{"phase": "meio", "corners": [2], "driver_share": 0.0, "driver_cause": "", **k})  # noqa: E731
    diag = S(corners=[{"n": 1, "apex_m": 800}, {"n": 2, "apex_m": 2010}, {"n": 3, "apex_m": 3200}],
             symptoms=[novo(), novo(corners=[1]), novo(phase="saida"), novo(corners=[1, 2, 3])])
    R.aplica(diag, c)
    assert [s.driver_share for s in diag.symptoms] == [0.5, 0.0, 0.0, 0.0]  # só a entrada, e só se for em metade das curvas
    assert "m mais tarde" in diag.symptoms[0].driver_cause


# -- revisão: uma referência que não serve não pode mexer no diagnóstico ------------------------
def _outro_tracado(x, f=1.1):
    """A mesma volta numa variante da pista 10% mais comprida: as curvas caem nos mesmos pontos da volta."""
    return {**x, "t": x["t"] * f}


def test_referencia_de_outro_tracado_com_tempo_no_ficheiro_e_recusada():
    b, _ = _amostras()
    with pytest.raises(R.ErroReferencia, match="outro traçado"):
        R.de_csv(R.ler_csv(_csv(_outro_tracado(b), tempo=True)), L)


def test_referencia_de_outro_tracado_pelo_tempo_da_volta_e_recusada():
    b, tb = _amostras()
    with pytest.raises(R.ErroReferencia, match="outro traçado"):
        R.de_csv(R.ler_csv(_csv(b)), L, tb * 1.1)
    assert R.de_csv(R.ler_csv(_csv(b)), L, tb).tempo == pytest.approx(tb, abs=0.02)  # a certa continua a servir


def test_outro_tracado_nao_muda_o_diagnostico(tmp_path):
    from types import SimpleNamespace as S

    a, ta = _amostras(curvas=[(800, 25.0), (2000, 35.0), (3200, 30.0)], trava=(150, 110, 150))
    b, tb = _amostras()
    R.guardar(tmp_path, "Carro", "Pista", "", _csv(_outro_tracado(b), tempo=True))
    cmp = R.analisar(tmp_path, "Carro", "Pista", [_lap(a, ta)])
    assert "outro traçado" in cmp["erro"]
    s = S(phase="meio", corners=[2], driver_share=0.0, driver_cause="")
    R.aplica(S(corners=[{"n": 2, "apex_m": 2010}], symptoms=[s]), cmp)
    assert s.driver_share == 0.0 and s.driver_cause == ""


def test_sem_referencia_nada_muda(tmp_path):
    from types import SimpleNamespace as S

    a, ta = _amostras()
    assert R.analisar(tmp_path, "Carro", "Pista", [_lap(a, ta)]) is None
    s = S(phase="entrada", corners=[1], driver_share=0.1, driver_cause="")
    R.aplica(S(corners=[{"n": 1, "apex_m": 800}], symptoms=[s]), None)
    assert s.driver_share == 0.1


def test_referencia_no_vacuo_nao_passa_a_culpa_para_o_piloto():
    """O outro piloto vai mais depressa nas retas (vácuo) e trava no mesmo sítio: o carro continua a ser o carro."""
    from types import SimpleNamespace as S

    a, ta = _amostras()
    b, _ = _amostras()
    vacuo = {**b, "speed": np.where(b["brake"] > 0, b["speed"], b["speed"] * 1.04)}
    c = R.comparar(R.de_lap(_lap(a, ta)), R.de_csv(R.ler_csv(_csv(vacuo)), L))
    sint = [S(phase=f, corners=[1, 2, 3], driver_share=0.0, driver_cause="") for f in ("entrada", "meio")]
    R.aplica(S(corners=[{"n": n, "apex_m": m} for n, (m, _) in enumerate(CURVAS, 1)], symptoms=sint), c)
    assert [s.driver_share for s in sint] == [0.0, 0.0]
