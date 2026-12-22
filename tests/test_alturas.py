"""Alturas reais em pista: leitura dos .ibt de qualquer carro e decisão conjunta sobre asa e alturas."""

import json
import os
import struct
import time
from types import SimpleNamespace

import numpy as np
import pytest

from driverdna.setup import alturas as alt
from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import gerar
from driverdna.setup.table import SetupTable

CAR, TRACK = "Chevrolet Corvette Z06 GT3.R", "Autodromo Nazionale Monza"


def _yaml(car=CAR, asa="7.5°", frente="51.8 mm", tras="57.7 mm") -> bytes:
    roda = lambda n, h: f"  {n}:\n   RideHeight: {h}\n"
    return (f"---\nWeekendInfo:\n TrackDisplayName: {TRACK}\n TrackConfigName: \n"
            "SessionInfo:\n Sessions:\n - SessionNum: 0\n   ResultsFastestLap:\n   - CarIdx: 1\n     FastestLap: 3\n"
            "DriverInfo:\n DriverCarIdx: 1\n Drivers:\n - CarIdx: 0\n   UserName: Jos").encode() + b"\xe9: {x\n" + (  # nome em cp1252 que não é YAML válido
            f"   CarScreenName: \"Outro\"\n - CarIdx: 1\n   UserName: Eu\n   CarScreenName: \"{car}\"\n"
            "CarSetup:\n UpdateCount: 1\n Chassis:\n" + roda("LeftFront", frente) + roda("RightFront", frente) + roda("LeftRear", tras) + roda("RightRear", tras)
            + f"  Rear:\n   RearWingAngle: {asa}\n...\n").encode()


def _ibt(path, yml=None, alturas=True, fechado=True, toque=0, extra=None):
    """Um .ibt pequeno: 5 s de reta, 5 s de curva rápida e 5 s de travagem."""
    n = 300
    z = lambda reta, curva, trav: np.repeat([reta, curva, trav], n).astype("<f4")
    c = {"Speed": z(70, 50, 55), "Brake": z(0, 0, 0.9), "Throttle": z(1, 0.6, 0), "LatAccel": z(0, -20, 0),
         "IsOnTrack": np.ones(3 * n, "?"), "PlayerTrackSurface": np.full(3 * n, 3, "<i4")}
    if alturas:
        for lado, d in (("L", 0.001), ("R", -0.001)):
            c[f"{lado}FrideHeight"] = z(0.026, 0.036, 0.023) + np.float32(d)
            c[f"{lado}RrideHeight"] = z(0.039, 0.043, 0.055) + np.float32(d)
        c["CFSRrideHeight"] = z(0.024, 0.034, 0.007)
        c["CFSRrideHeight"][:toque] = 0.0
    if extra:  # canais inteiros de outra simulação, no lugar dos de cima
        n = len(extra["Speed"]) // 3
        c = {k: np.resize(v, 3 * n) for k, v in c.items()}
        c.update({k: v[:3 * n].astype({"b": "?", "i": "<i4", "f": "<f4"}[v.dtype.kind]) for k, v in extra.items()})
    dt = np.dtype([(k, v.dtype.str) for k, v in c.items()])
    linhas = np.empty(3 * n, dt)
    for k, v in c.items():
        linhas[k] = v
    tipo = {"|b1": 1, "<i4": 2, "<f4": 4}
    yml = yml or _yaml()
    v_off = 144
    y_off = v_off + 144 * len(c)
    dados = y_off + len(yml)
    head = struct.pack("<10i", 2, 1, 60, 0, len(yml), y_off, len(c), v_off, 1, dt.itemsize).ljust(48, b"\0") + struct.pack("<4i", 0, dados, 0, 0)
    head = head.ljust(112, b"\0") + struct.pack("<qddii", 0, 0, 0, 1, 3 * n if fechado else 0)
    vs = b"".join(struct.pack("<iiii", tipo[v.dtype.str], dt.fields[k][1], 1, 0) + k.encode().ljust(128, b"\0") for k, v in c.items())
    path.write_bytes(head + vs + yml + linhas.tobytes())
    return path


def test_le_as_alturas_por_situacao(tmp_path):
    s = alt.ler(_ibt(tmp_path / "a.ibt"))
    assert (s["carro"], s["pista"]) == (CAR, TRACK)
    assert s["setup"]["wing"] == "7.5°"  # o nome em cp1252 de outro piloto não estraga o resto
    r = s["resumo"]
    assert (r["reta"]["frente"], r["reta"]["tras"]) == (26.0, 39.0)
    assert (r["curva"]["frente"], r["curva"]["tras"]) == (36.0, 43.0)
    assert r["travagem"]["nariz_min"] == 7.0 and r["toque_pct"] == 0


def test_carro_sem_alturas_ou_ficheiro_estragado_nao_para(tmp_path):
    (tmp_path / "mau.ibt").write_bytes(b"lixo")
    _ibt(tmp_path / "sem.ibt", alturas=False)
    t = SetupTable(tmp_path / "dados", CAR)
    assert alt.atualiza(t, CAR, [tmp_path]) == 2
    assert alt.ultimas(t, TRACK) is None
    assert alt.atualiza(t, CAR, [tmp_path]) == 0  # não volta a abrir o que já viu


def test_ficheiro_aberto_pelo_jogo_fica_para_depois(tmp_path):
    f = _ibt(tmp_path / "a.ibt", fechado=False)
    t = SetupTable(tmp_path / "dados", CAR)
    alt.atualiza(t, CAR, [tmp_path])
    assert alt.ultimas(t, TRACK) is None
    os.utime(f, (time.time() - 3600,) * 2)  # o jogo foi abaixo: lê-se na mesma
    alt.atualiza(t, CAR, [tmp_path])
    assert alt.ultimas(t, TRACK)["reta"]["frente"] == 26.0


def test_equilibrio_bate_com_a_calculadora_do_jogo(tmp_path):
    spec = SetupTable(tmp_path, CAR).spec
    for asa, pct in ((9.5, 41.2), (7.5, 43.3), (5.5, 45.5)):  # lidos na garagem com 38/46 mm
        assert alt.equilibrio(spec, asa, 38, 46) == pytest.approx(pct, abs=0.11)
    assert alt.equilibrio(spec, 8.5, 38, 46) == alt.equilibrio(spec, 7.5, 38, 41)  # -1 grau = traseira -5 mm


def _params(asa="7.5°", frente="51.8 mm", tras="57.7 mm"):
    c = {"LeftFront": {"RideHeight": frente}, "RightFront": {"RideHeight": frente}, "LeftRear": {"RideHeight": tras},
         "RightRear": {"RideHeight": tras}, "Rear": {"RearWingAngle": asa}}
    return read_setup({"Chassis": c})


def _diag(graus=0.0, vmax=263.0, sintoma=None):
    s = [SimpleNamespace(cls="rapida", kind=sintoma, driver_share=0.0)] if sintoma else []
    return SimpleNamespace(symptoms=s, balance={("meio", "rapida"): graus}, speed={"vmax_kmh": vmax})


REF = {"vmax_kmh": 268, "vmax_sem_vacuo": True}


@pytest.fixture
def caso(tmp_path):
    def f(car=CAR, toque=0, diag=None, ref=REF, stints=None, params=None, **setup):
        ficheiro = _ibt(tmp_path / "a.ibt", _yaml(car, **setup), toque=toque)
        os.utime(ficheiro, (time.time() - 60 - toque,) * 2)
        t = SetupTable(tmp_path / "dados", car)
        alt.atualiza(t, car, [tmp_path])
        p = params or _params(**setup)
        return alt.conjunto(p, t, alt.ultimas(t, TRACK), diag, None, ref, stints), t, p
    return f


@pytest.mark.parametrize("diag, esperado", [
    (_diag(0.0), (-1, 0, -5)),  # equilibrado e lento: as duas, equilíbrio igual
    (_diag(-0.2), (0, 0, -5)),  # traseira leve: só a traseira, que também a prende
    (_diag(-0.5, sintoma="OS"), (0, 0, -5)),
    (_diag(0.5, sintoma="US"), (-1, 0, 0)),  # sai de frente: só a asa
])
def test_a_conducao_decide_o_que_muda(caso, diag, esperado):
    c, _, _ = caso(diag=diag)
    assert c["estado"] == "muda" and (c["asa"], c["frente"], c["tras"]) == esperado


def test_sem_motivo_na_telemetria_nao_muda(caso):
    c, _, _ = caso(diag=_diag(0.0, vmax=267))
    assert c["estado"] == "fica" and not (c["asa"] or c["frente"] or c["tras"])
    assert caso(diag=_diag(0.0), ref=None)[0]["estado"] == "fica"  # sem ninguém com quem comparar, não inventa


def test_referencia_com_vacuo_nao_conta(caso):
    c, _, _ = caso(diag=_diag(-0.2), ref={"vmax_kmh": 268, "vmax_sem_vacuo": False})
    assert c["estado"] == "fica" and "vácuo" in c["porque"]


def test_velocidade_minha_com_vacuo_nao_conta(tmp_path):
    """Passei a 270 atrás de um carro que ultrapassei antes do fim da reta; sozinho só chego a 262."""
    from driverdna.setup.straights import vmax_sem_vacuo
    from driverdna.storage import load_laps, save_lap

    t = np.arange(0, 60, 1 / 60)
    v = np.where((t > 20) & (t < 24), 75.0, np.where((t > 45) & (t < 48), 262 / 3.6, 50.0))
    d = np.cumsum(v) / 60
    samples = [{"t": float(a), "dist": float(b), "speed": float(c)} for a, b, c in zip(t, d, v)]
    meta = dict(sim="iRacing", car=CAR, track=TRACK, recorded_at="2026-12-21T20:00:00", lap_time=60.0, valid=True)
    rivais = [(float(a), 5, float(b) + 60, 3) for a, b in zip(t[::6], d[::6]) if 15 < a < 21]
    save_lap(tmp_path, dict(meta, lap_index=1), samples, rivals=rivais)
    com, = load_laps(tmp_path)
    assert vmax_sem_vacuo([com], 5000.0) == pytest.approx(262, abs=0.5)
    save_lap(tmp_path / "so", dict(meta, lap_index=1), samples)
    assert vmax_sem_vacuo(load_laps(tmp_path / "so"), 5000.0) == pytest.approx(270, abs=0.5)  # sozinho não há vácuo


def test_frente_a_tocar_no_chao_sobe(caso):
    c, _, _ = caso(diag=_diag(0.0, vmax=268), toque=30)
    assert (c["asa"], c["frente"], c["tras"]) == (-1, 1.5, 0)


def test_nunca_passa_do_minimo_legal(caso):
    c, _, _ = caso(diag=_diag(0.0), tras="54.0 mm")  # 54 - 5 = 49 mm: o jogo não deixa sair
    assert c["tras"] == 0 and (c["asa"], c["frente"]) == (-1, 1.5)


def test_minimo_do_nordschleife(caso):
    c, _, _ = caso(diag=_diag(0.0), frente="70.5 mm", tras="74.0 mm")
    assert c["tras"] == 0


def test_setup_mudado_espera_por_voltas(caso):
    c, t, p = caso(diag=_diag(0.0), params=_params(tras="52.7 mm"))
    assert c["estado"] == "por_medir"
    linhas = {i["nome"]: i for i in gerar(CAR, TRACK, {}, p, t, [], aero=c)["folha"]}
    assert not linhas["Asa traseira"]["muda"] and not linhas["Altura ao solo (trás)"]["muda"]


def test_carro_desconhecido_mostra_mas_nao_sugere(caso):
    c, _, _ = caso(car="Carro Que Não Existe", diag=_diag(0.0))
    assert c["estado"] == "nao_sei" and "26,0 mm" in c["viu"][0]


def _outro_carro(t, equivale=(-1.0, 2.0)):
    """Como os ficheiros feitos só com o manual: sem altura mínima e sem aero_model."""
    alvos = {"min_drag": {"wing": 1}, "max_downforce": {"wing": 11}}
    if equivale:
        alvos["wing_equivalence"] = dict(zip(("front_rh_mm_per_wing", "rear_rh_mm_per_wing"), equivale))
    t.spec = {**t.spec, "targets": alvos, "params": {}}


@pytest.mark.parametrize("graus, asa, frente, frase", [
    (-0.2, 0, 0, "ainda não sei a altura mínima"),  # só baixar a traseira ajudava
    (0.0, -1, 1.0, "não sei a altura mínima"),  # 1 mm, e não os 1,5 do Corvette
])
def test_sem_altura_minima_diz_que_nao_sabe(caso, graus, asa, frente, frase):
    _, t, p = caso(diag=_diag(graus))
    _outro_carro(t)
    al = alt.ultimas(t, TRACK, alt.plataforma(alt.to_raw_dict(p)))
    assert al["reta"]["equilibrio_pct"] is None
    c = alt.conjunto(p, t, al, _diag(graus), None, REF)
    assert (c["asa"], c["frente"], c["tras"]) == (asa, frente, 0) and frase in c["porque"]
    gerar("Outro", TRACK, {}, p, t, [], aero=c)


def test_as_sugestoes_usam_os_mm_de_cada_carro(caso):
    from driverdna.setup.advisor import R, _do_carro

    _, t, p = caso(diag=_diag(0.0))
    por = {r.key: r for r in R if r.amount_mm is not None}
    mm = lambda k, *pids: getattr(_do_carro(por[k], t, [p[x] for x in pids]), "amount_mm", None)
    assert mm("rh_r_down", "ride_height_lr") == -5 and mm("rh_f_down", "ride_height_lf") == -1.5
    assert "asa -1 " in _do_carro(por["rh_f_down"], t, [p["ride_height_lf"]]).src
    assert "asa +1 " in _do_carro(por["rh_r_down"], t, [p["ride_height_lr"]]).src
    _outro_carro(t)
    assert mm("rh_r_up", "ride_height_lr") == 2 and mm("rh_f_up", "ride_height_lf") == 1
    assert mm("rh_r_down", "ride_height_lr") is None  # sem altura mínima não se manda baixar
    _outro_carro(t, None)
    assert mm("rh_r_up", "ride_height_lr") is None


def test_nao_repete_o_que_ja_correu_pior(caso):
    st = lambda p, t: SimpleNamespace(params=p, cond={"track_c": 47}, laps=[SimpleNamespace(lap_time=t + i / 10, meta={"valid": True}) for i in range(4)])
    stints = [st(_params(), 108.6), st(_params(asa="6.5°", tras="52.7 mm"), 109.0)]
    c, _, _ = caso(diag=_diag(0.0), stints=stints)
    assert c["estado"] == "fica" and "0,40 s pior" in c["porque"]
    stints[1] = st(_params(asa="6.5°", tras="52.7 mm"), 108.4)
    assert caso(diag=_diag(0.0), stints=stints)[0]["estado"] == "muda"


def test_folha_mostra_as_tres_linhas(caso):
    c, t, p = caso(diag=_diag(0.0))
    f = gerar(CAR, TRACK, {}, p, t, [], aero=c)
    m = {i["nome"]: (i["atual"], i["proposto"]) for i in f["mudancas"]}
    assert m["Asa traseira"] == ("7.5°", "6.5°") and m["Altura ao solo (trás)"] == ("57.7 mm", "52.7 mm")
    assert sum(i["nome"].startswith("Altura") for i in f["folha"]) == 2
    json.dumps(f["folha"])


def test_saida_em_curso_nao_obriga_a_reler_tudo(tmp_path, monkeypatch):
    """Revisão de 22/12/2026: o .ibt que o jogo está a escrever muda de hora sem parar."""
    f = _ibt(tmp_path / "a.ibt", fechado=False)
    m1 = alt.marca([tmp_path])
    os.utime(f, (time.time() + 3,) * 2)  # o jogo escreveu mais
    assert alt.marca([tmp_path]) == m1  # a app não volta a ler as voltas por causa disto
    lidos = []
    monkeypatch.setattr(alt, "ler", lambda p: lidos.append(p) or {"fechado": False})
    assert alt.atualiza(SetupTable(tmp_path / "dados", CAR), CAR, [tmp_path]) == 0
    assert not lidos  # nem abre a telemetria: o cabeçalho diz que ainda está aberto
    os.utime(f, (time.time() - 60,) * 2)  # acabou de escrever
    assert alt.marca([tmp_path]) != m1
