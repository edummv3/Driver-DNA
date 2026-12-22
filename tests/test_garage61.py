"""Ligação à Garage 61, com um servidor a fingir que segue a documentação da API (sem internet e sem token real)."""

import json
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from driverdna import garage61 as G
from driverdna import referencia as R
from driverdna.setup import demo, report
from driverdna.setup.engine import run
from driverdna.storage import load_laps

TOKEN = "token-de-teste-123"


def volta(i, tempo, **k):
    return {"id": i, "lapTime": tempo, "canViewTelemetry": True, "clean": True, "trackWetness": 0, "trackTemp": 30, "driver": {"slug": f"p{i}"}, **k}


def test_escolhe_uma_volta_ao_alcance():
    vs = [volta("recorde", 95.0), volta("boa", 98.5), volta("outra", 99.0), volta("eu", 98.2, driver={"slug": "eu"}), volta("fechada", 98.1, canViewTelemetry=False),
          volta("chuva", 98.3, trackWetness=60), volta("suja", 98.3, clean=False), volta("lenta", 101.0)]
    assert G.escolhe(vs, "eu", 100.0, {})["id"] == "boa"
    assert G.escolhe(vs, "eu", 100.0, {"wetness": 4})["id"] == "chuva"
    assert G.escolhe([volta("recorde", 90.0), volta("menos", 94.0)], "eu", 100.0, {})["id"] == "menos"
    assert G.escolhe([volta("quente", 98.5, trackTemp=50), volta("igual", 99.0)], "eu", 100.0, {"track_c": 28})["id"] == "igual"
    assert G.escolhe([volta("eu", 98.0, driver={"slug": "eu"})], "eu", 100.0, {}) is None


def test_acha_pelo_numero_e_confirma_pelo_nome():
    itens = [{"id": 1, "platform": "iracing", "platform_id": "77", "name": "Watkins Glen International", "variant": "Boot"},
             {"id": 2, "platform": "iracing", "platform_id": "78", "name": "Watkins Glen International", "variant": "Classic"}]
    assert G.acha(itens, 77, "Watkins Glen International - Boot")["id"] == 1
    assert G.acha(itens, None, "Watkins Glen International - Classic")["id"] == 2
    assert G.acha(itens, 77, "Monza") is None  # os números não querem dizer o mesmo: não adivinha
    assert G.acha(itens, None, "Watkins Glen International") is None


@pytest.fixture
def g61(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "cifra", lambda t: t.encode()[::-1])  # no Windows é a conta do utilizador que cifra
    monkeypatch.setattr(G, "decifra", lambda b: b[::-1].decode())
    dados = tmp_path / "dados"
    demo.run_stint(dados, demo.BASE_SETUP_IMPERIAL, datetime(2026, 12, 20, 21), 8, 11, rivals=False)
    m = min((l for l in load_laps(dados) if l.meta["valid"]), key=lambda l: l.lap_time)
    x, comp = m.data, m.meta["track_length"]
    texto = "Speed,LapDistPct,Brake,Throttle,Gear\n" + "\n".join(
        f"{v:.6g},{d / comp:.7g},{b:.4g},{t:.4g},{g:.0f}" for v, d, b, t, g in zip(x["speed"], x["dist"], x["brake"], x["throttle"], x["gear"]))
    est = {"pedidos": [], "permissoes": ["driving_data"], "voltas": [volta("a/1", m.lap_time - 0.5)], "travao": 0, "teste": [], "equipa": {"members": [{"slug": "eu"}, {"slug": "colega"}]}}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            u = urlsplit(self.path)
            est["pedidos"].append((u.path, parse_qs(u.query)))
            cod, corpo = 200, None
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                cod, corpo = 401, {"code": "unauthorized"}
            elif est["travao"]:
                cod, corpo = 429, {"code": "rate_limited"}
            elif u.path == "/me":
                corpo = {"slug": "eu", "apiPermissions": est["permissoes"], "teams": [{"id": "e1"}]}
            elif u.path == "/teams/e1":
                corpo = est["equipa"]
            elif u.path == "/cars":
                corpo = {"items": [{"id": 5, "platform": "iracing", "platform_id": "900", "name": m.meta["car"]}]}
            elif u.path == "/tracks":
                corpo = {"items": [{"id": 6, "platform": "iracing", "platform_id": "901", "name": m.meta["track"], "variant": ""},
                                   {"id": 7, "platform": "iracing", "platform_id": "902", "name": "Autodromo Nazionale Monza", "variant": "GP"}]}
            elif u.path == "/laps":
                corpo = {"items": est["teste"] if "limit=" in u.query else est["voltas"]}
            elif u.path == "/laps/a%2F1/csv":
                corpo = texto
            else:
                cod, corpo = 404, {}
            b = (corpo if isinstance(corpo, str) else json.dumps(corpo)).encode()
            self.send_response(cod)
            if cod == 429:
                self.send_header("Retry-After", str(est["travao"]))
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    g = G.Garage61(dados, f"http://127.0.0.1:{s.server_address[1]}")
    yield g, est, {"car": m.meta["car"], "track": m.meta["track"], "car_id": 900, "track_id": 901, "cond": {}}, m.lap_time
    s.shutdown()
    s.server_close()


def test_entra_em_pista_e_a_referencia_aparece_sozinha(g61):
    g, est, meta, melhor = g61
    g.em_pista(meta)
    assert est["pedidos"] == []  # sem token não pergunta nada
    g.ligar(TOKEN)
    g.em_pista(meta)
    fim = time.monotonic() + 10
    while R.marca(g.dados) == 0 or g._trinco.locked():
        assert time.monotonic() < fim, g.nota
        time.sleep(0.02)
    rota, q = next(p for p in est["pedidos"] if p[0] == "/laps" and "limit" not in p[1])
    assert q["cars"] == ["5"] and q["tracks"] == ["6"] and float(q["maxLapTime"][0]) == pytest.approx(melhor)
    n = len(est["pedidos"])
    assert not g.procura(meta) and len(est["pedidos"]) == n  # já tem: não volta a perguntar
    html = report.documento(run(load_laps(g.dados), g.dados, []))
    assert "A usar uma volta de outro piloto" in html
    assert TOKEN not in html and all(TOKEN.encode() not in f.read_bytes() for f in g.dados.rglob("*") if f.is_file())


def test_a_escolhida_a_mao_fica(g61):
    g, est, meta, _ = g61
    g.ligar(TOKEN)
    assert g.procura(meta)
    f = R._ficheiro(g.dados, meta["car"], meta["track"])
    R.guardar(g.dados, meta["car"], meta["track"], "minha.csv", f.read_text())
    n = len(est["pedidos"])
    assert not g.procura(meta) and len(est["pedidos"]) == n


def test_sem_voltas_visiveis_explica_e_nao_insiste(g61):
    g, est, meta, _ = g61
    est["voltas"] = []
    g.ligar(TOKEN)
    assert not g.procura(meta) and "colegas de equipa" in g.nota
    n = len(est["pedidos"])
    assert not g.procura(meta) and len(est["pedidos"]) == n


def test_respeita_o_pedido_para_esperar(g61):
    g, est, meta, _ = g61
    g.ligar(TOKEN)
    est["travao"] = 40
    assert not g.procura(meta) and "esperar" in g.nota
    n = len(est["pedidos"])
    est["travao"] = 0
    assert not g.procura(meta) and len(est["pedidos"]) == n


def test_token_errado_ou_sem_permissao_nao_fica_guardado(g61):
    g, est, _, _ = g61
    for mau in ("", "curto", "tem espaços no meio", "token-que-nao-existe"):
        with pytest.raises(G.Erro61):
            g.ligar(mau)
    est["permissoes"] = []
    with pytest.raises(G.Erro61, match="driving_data"):
        g.ligar(TOKEN)
    assert not g.ligado


def test_sem_internet_explica_e_o_token_nunca_aparece_nos_registos(g61, capsys):
    g, est, meta, _ = g61
    g.ligar(TOKEN)
    g.api = "http://127.0.0.1:9"  # ninguém responde: como sem internet
    g._eu, g._listas = None, {}
    assert not g.procura(meta) and "internet" in g.nota
    assert not g.procura(meta)  # e não volta a tentar logo a seguir
    with pytest.raises(G.Erro61, match="internet"):
        g.ligar(TOKEN + "x")
    sai = capsys.readouterr()
    assert TOKEN not in sai.out + sai.err + g.nota


@pytest.mark.parametrize("quem, telemetria, equipa, diz", [
    (["eu", "colega"], True, None, "só deixa ver as tuas voltas e as da tua equipa"),
    ([], True, None, "só deixa ver as tuas voltas e as da tua equipa"),
    (["eu", "estranho"], True, None, "também voltas de outros pilotos"),
    (["estranho"], False, None, "nenhum partilha a telemetria"),
    (["estranho"], True, {"name": "sem lista"}, "não consegui confirmar"),
])
def test_ao_colar_a_chave_diz_o_que_ela_deixa_ver(g61, quem, telemetria, equipa, diz):
    g, est, _, _ = g61
    est["teste"] = [volta(q, 99.0, driver={"slug": q}, canViewTelemetry=telemetria) for q in quem]
    est["equipa"] = equipa or est["equipa"]
    g.ligar(TOKEN)
    assert diz in g.alcance and g.nota == ""
    assert diz in G.Garage61(g.dados, g.api).alcance  # continua a saber depois de reabrir a app


def test_quando_a_aprovacao_chega_basta_testar_outra_vez(g61):
    g, est, meta, _ = g61
    est["voltas"] = []
    g.ligar(TOKEN)
    assert not g.procura(meta) and "só deixa ver" in g.alcance
    est["teste"], est["voltas"] = [volta("estranho", 99.0)], [volta("a/1", g._tentou[(meta["car"], meta["track"])][1] - 0.5)]
    g.testar()
    assert "também voltas de outros" in g.alcance and g.procura(meta)


def test_teste_que_falha_nao_desliga_a_chave(g61):
    g, est, _, _ = g61
    g.ligar(TOKEN)
    est["travao"] = 40
    g.testar()
    assert g.ligado and "ainda não consegui testar" in g.alcance and "esperar" in g.nota


def test_poucos_pedidos_por_dia_mesmo_reabrindo_a_app(g61, monkeypatch):
    g, est, meta, _ = g61
    monkeypatch.setattr(G, "PEDIDOS_DIA", 6)
    g.ligar(TOKEN)
    for _ in range(5):
        g.testar()
    assert len(est["pedidos"]) == 6 and "Por hoje" in g.nota and g.ligado
    outra = G.Garage61(g.dados, g.api)
    assert not outra.procura(meta) and len(est["pedidos"]) == 6
    monkeypatch.setattr(G.time, "strftime", lambda f: "2099-01-01")
    outra.testar()
    assert len(est["pedidos"]) > 6


def test_melhorar_a_volta_nao_dispara_pesquisas_seguidas(g61, monkeypatch):
    g, est, meta, melhor = g61
    est["voltas"] = []
    g.ligar(TOKEN)
    g.procura(meta)
    n = len(est["pedidos"])
    monkeypatch.setattr(R, "melhor_tempo", lambda *a: melhor - 0.1)
    assert not g.procura(meta) and len(est["pedidos"]) == n
