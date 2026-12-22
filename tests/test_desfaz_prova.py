"""Desfazer a mudança que explica a queixa: só com prova nas voltas, sem andar para trás e para a frente."""

from driverdna.setup import conforto, report
from driverdna.setup.setup_completo import gerar
from driverdna.setup.table import SetupTable
from test_desfaz_primeiro import B3, B4, CAR, COND, PERTO, TRACK, _res, _setup, _stint


def _medido(stints):
    return conforto.efeito_medido("arb_r", "4", "5", stints)


def _tres(us3=0.45, us4=0.15, **k):
    return [_stint(_setup("3"), B3, us3, **k), _stint(_setup("4"), B4, us4, **k), _stint(_setup("5"), PERTO, us4, **k)]


def test_o_sentido_so_se_aprende_se_passar_a_variacao_das_passagens():
    assert _medido(_tres())[0] < 0
    assert _medido(_tres(ruido=1.5)) is None


def test_o_sentido_nao_se_aprende_com_condicoes_diferentes():
    for cond in ({"track_c": 24, "wet": True}, {"track_c": 40, "wet": False}):
        st = _tres()
        st[0].cond = cond
        assert _medido(st) is None


def test_testes_que_se_contradizem_nao_ensinam_nada():
    st = [_stint(_setup("3"), B3, 0.45), _stint(_setup("4"), B4, 0.15), _stint(_setup("3"), B3, 0.0), _stint(_setup("4"), B4, 0.4), _stint(_setup("5"), PERTO, 0.4)]
    assert _medido(st) is None


def test_sem_saber_o_lado_nao_se_culpa_a_mudanca_por_ruido(tmp_path):
    st = [_stint(_setup("4"), B4, 0.25, ruido=1.5, semente=1), _stint(_setup("5"), PERTO, 0.0, ruido=1.5, semente=2)]
    r = _res(tmp_path, st, "traseira")
    testes = [it for it in r["completo"]["folha"] if it.get("por_testar")]
    volta, zona = conforto.desfaz("traseira", testes, st, r["table"].spec)
    assert [it.get("sem_certeza") for it in volta] == [True] and zona is None  # volta-se ao de antes, sem dizer que é a causa


def test_depois_de_desfazer_a_folha_nao_pede_a_mudanca_outra_vez(tmp_path):
    """O stint em 5 é o mais rápido, mas deu trabalho e já voltou a 4 na garagem."""
    st = _tres()
    st[-1] = _stint(_setup("5"), (103.4, 103.5, 103.6, 103.5), 0.15)
    st[-1].sente = "traseira"
    f = gerar(CAR, TRACK, COND, _setup("4"), SetupTable(tmp_path, CAR), st)
    assert not any("arb_r" in m["pids"] for m in f["mudancas"])


def test_nao_volta_ao_que_ja_deu_trabalho(tmp_path):
    st = [_stint(_setup("4"), B4, 0.0), _stint(_setup("5"), B4, 0.15), _stint(_setup("4"), PERTO, 0.45)]
    st[1].sente = "traseira"
    r = _res(tmp_path, st, "frente")
    testes = [it for it in r["completo"]["folha"] if it.get("por_testar")]
    assert testes and conforto.desfaz("frente", testes, st, r["table"].spec) == ([], None)


def test_mais_lento_nao_manda_voltar_a_um_setup_que_dava_trabalho():
    ev = {"verdict": "piorou", "revert": [("arb_r", "5")], "delta": 0.3, "changes": [("arb_r", "5", "4")]}
    conforto.no_teste(ev, "traseira", "")
    assert "revert" not in ev and "dava trabalho" in report._resultado(ev)[1]
