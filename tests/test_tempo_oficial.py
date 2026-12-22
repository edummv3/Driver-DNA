"""O tempo de volta é o oficial do iRacing (comparado com o .ibt de Watkins Glen, 21/12/2026: o contado
pelas amostras errava até 0,033 s)."""

from driverdna.recorder import LapAssembler

META = {"sim": "iRacing", "car": "C", "track": "T", "track_length": 1000.0}


def _frames(lap, t0, n, oficial, passo=0.05, dist0=0.0):
    for i in range(n):
        yield {"t": t0 + i * passo, "lap": lap, "dist": dist0 + i * (1000.0 / n), "speed": 50.0, "ok": True, "motivo": None,
               "fuel": 50.0, "last_lap": oficial}


def _corre(oficiais, depois=80):
    voltas = []
    a = LapAssembler(lambda m, s: voltas.append(m))
    for f in _frames(1, 0.0, 200, 0.0):
        a.push(f, META)
    for f in _frames(2, 10.0, 200, 0.0):  # volta 2: 200 x 0,05 = 10,0 s pelas amostras
        a.push(f, META)
    seq = list(_frames(3, 20.0, depois, oficiais[0]))
    for i, f in enumerate(seq):
        if i >= 10:
            f["last_lap"] = oficiais[1]  # o jogo publica o tempo oficial pouco depois da meta
        a.push(f, META)
    return a, voltas


def test_usa_o_tempo_oficial_quando_chega():
    _, voltas = _corre((0.0, 10.017))
    assert len(voltas) == 1
    v = voltas[0]
    assert v["lap_time"] == 10.017 and v["tempo_oficial"] and v["lap_time_amostras"] == 10.0


def test_sem_tempo_oficial_fica_o_contado_e_diz():
    _, voltas = _corre((0.0, 0.0))
    assert len(voltas) == 1 and voltas[0]["lap_time"] == 10.0 and voltas[0]["tempo_oficial"] is False


def test_tempo_oficial_de_outra_volta_nao_conta():
    _, voltas = _corre((0.0, 13.5))  # muito diferente do contado: não é desta volta
    assert voltas[0]["lap_time"] == 10.0 and voltas[0]["tempo_oficial"] is False


def test_ao_fechar_a_volta_nao_se_perde():
    a, voltas = _corre((0.0, 0.0), depois=5)  # fecha antes de o tempo oficial chegar
    assert voltas == []
    a.flush()
    assert len(voltas) == 1 and voltas[0]["tempo_oficial"] is False
