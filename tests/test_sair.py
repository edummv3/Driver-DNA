"""O botão Sair desliga tudo sem perder nem estragar voltas, e nada abre a janela sem o piloto pedir."""

import ctypes
import json
import threading
import time
import urllib.request
from types import SimpleNamespace

import pytest

from driverdna import app as m
from driverdna import live
from driverdna.live import Ligacao
from driverdna.storage import load_laps
from tests.test_app import IRacingFalso


@pytest.fixture
def aberta(tmp_path, monkeypatch):
    """A app a correr como no PC, com um iRacing a fingir e sem janela."""
    ir, urls = IRacingFalso(), []
    monkeypatch.setattr(m, "_ja_aberta", lambda fundo=False: False)
    monkeypatch.setattr(m, "abrir_janela", lambda url, perfil: urls.append(url) or True)
    monkeypatch.setattr(m, "ENDERECO", tmp_path / "janela" / "endereco.txt")
    monkeypatch.setattr(m, "Ligacao", lambda dados: Ligacao(dados, ir))
    monkeypatch.setattr(m.App, "pedir", lambda self, rota: self.parar.set() or True if rota == "sair" else True)  # sem fazer relatórios
    fio = threading.Thread(target=m.main, args=(["--dados", str(tmp_path / "dados"), "--saida", str(tmp_path / "rel")],), daemon=True)

    def abre(frames):
        ir.frames = frames
        fio.start()
        espera(lambda: urls and not ir.frames)
        return urls[0]

    return SimpleNamespace(abre=abre, fio=fio, dados=tmp_path / "dados", endereco=m.ENDERECO)


class _F:
    """Uma função do Windows a fingir."""

    def __init__(self, valor):
        self.valor = valor

    def __call__(self, *a):
        return self.valor


def espera(cond, s=15):
    fim = time.monotonic() + s
    while not cond():
        assert time.monotonic() < fim, "demorou demais"
        time.sleep(0.01)


def volta(n, ate=200, **mais):
    return [dict(lap=n, dist=i * 5.0, **mais) for i in range(ate)]


def test_sair_acaba_de_guardar_a_volta_que_ainda_se_escreve(aberta, monkeypatch):
    escrever, comecou = live.save_lap, threading.Event()

    def devagar(*a, **k):
        comecou.set()
        time.sleep(1.5)
        return escrever(*a, **k)

    monkeypatch.setattr(live, "save_lap", devagar)
    url = aberta.abre([dict(lap=1, dist=500.0)] + volta(2) + volta(3) + volta(4, 60))
    assert comecou.wait(10)
    urllib.request.urlopen(urllib.request.Request(url + "sair", method="POST")).read()
    json.load(urllib.request.urlopen(url + "estado"))  # enquanto guarda, a app ainda responde
    aberta.fio.join(20)
    assert not aberta.fio.is_alive() and not aberta.endereco.exists()
    assert [round(v.lap_time) for v in load_laps(aberta.dados)] == [20, 20]  # a terceira ia a meio


def test_sair_guarda_a_volta_que_esperava_pelo_tempo_oficial(aberta):
    url = aberta.abre([dict(lap=1, dist=500.0, last_lap=0.0)] + volta(2, last_lap=0.0) + volta(3, 5, last_lap=0.0))
    urllib.request.urlopen(urllib.request.Request(url + "sair", method="POST")).read()
    aberta.fio.join(20)
    assert [round(v.lap_time) for v in load_laps(aberta.dados)] == [20]


def test_ja_aberta_em_fundo_nunca_abre_a_janela(monkeypatch, tmp_path):
    aberto, k32, user32 = [], SimpleNamespace(CreateMutexW=_F(1)), SimpleNamespace(FindWindowW=_F(0))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **k: k32, raising=False)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=user32), raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 183, raising=False)
    monkeypatch.setattr(m, "ENDERECO", tmp_path / "endereco.txt")
    (tmp_path / "endereco.txt").write_text("http://127.0.0.1:1/x/")
    monkeypatch.setattr(m, "abrir_janela", lambda url, perfil: aberto.append(url))
    assert m._ja_aberta(fundo=True) and not aberto
    assert m._ja_aberta() and aberto == ["http://127.0.0.1:1/x/"]  # pelo atalho, sim
