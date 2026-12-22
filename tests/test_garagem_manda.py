"""O que mudar parte do que está na garagem, e uma queixa com um teste por decidir volta ao setup de antes.

Caso real (Temerario, Watkins Glen, 22/12/2026): barra 4 -> 5 e cambagem -4,0 -> -3,7 em teste e o sentido da barra
por provar. A app pedia mais discos no diferencial, e com a barra já de volta a 4 pedia "mais rígida" a partir de 5."""

import json

from driverdna.setup import conforto, demo, report
from driverdna.setup.params import read_setup, to_path_dict, to_raw_dict
from test_conforto import S1, S2, _res as _res_demo, voltas  # noqa: F401
from test_desfaz_primeiro import B3, B4, PERTO, _res, _setup, _stint


def _incerto(garagem=None, ruido=1.5):
    return [_stint(_setup("3"), B3, 0.3, ruido, 1), _stint(_setup("4"), B4, 0.3, ruido, 2), _stint(garagem or _setup("5", "-3.7 deg"), PERTO, 0.3, ruido, 3)]


def test_sem_saber_qual_e_a_causa_volta_as_duas(tmp_path):
    ag = report.agora(_res(tmp_path, _incerto(), "traseira"))
    assert sorted((i["de"], i["para"]) for i in ag["itens"]) == [("-3.7 deg", "-4.0 deg"), ("5", "4")]
    assert "duas" in ag["frase"] and "não sei qual" in ag["frase"]
    assert all("não sei qual das duas" in i["porque"] for i in ag["itens"])  # nenhuma linha fica sem motivo
    linhas = [report._mudanca(k, i, _res(tmp_path, _incerto(), "traseira")) for k, i in enumerate(ag["itens"], 1)]
    assert all("<summary>Porquê</summary><p>Disseste" in x for x in linhas)


def test_com_uma_so_mudanca_volta_essa(tmp_path):
    ag = report.agora(_res(tmp_path, _incerto(_setup("5")), "traseira"))
    assert [(i["pids"], i["de"], i["para"]) for i in ag["itens"]] == [(["arb_r"], "5", "4")] and "duas" not in ag["frase"]


def test_se_as_voltas_mostram_o_contrario_nao_se_desfaz(tmp_path):
    st = [_stint(_setup("4"), B4, 0.0), _stint(_setup("5"), PERTO, 0.5)]  # com o teste o carro passou a sair mais de frente
    r = _res(tmp_path, st, "traseira")
    testes = [it for it in r["completo"]["folha"] if it.get("por_testar")]
    assert conforto.desfaz("traseira", testes, st, r["table"].spec) == ([], None)


def test_se_nao_desfaz_diz_o_que_continua_em_teste(tmp_path):
    st = _incerto()
    st[1].sente = "frente"  # o setup de antes também dava trabalho: não se volta a ele
    r = {**_res(tmp_path, st, "traseira"), "advice": {"main": None, "together": []}}
    ag = report.agora(r)
    assert not ag["itens"] and "a testar" in ag["frase"] and "de 4 para 5" in ag["frase"]


def _garagem(voltas, root, setup, **sente):
    pasta = _res_demo(voltas, root)["table"].path.parent
    pasta.mkdir(parents=True, exist_ok=True)
    p = read_setup(setup)
    (pasta / "ultimo_setup.json").write_text(json.dumps({"setup": to_raw_dict(p), "paths": to_path_dict(p)}))
    return _res_demo(voltas, root, stints=2, **sente)


def test_o_ecra_parte_da_garagem_e_nao_do_ultimo_stint(voltas, tmp_path):  # noqa: F811
    assert not _garagem(voltas, tmp_path, S2)["mudou"]
    r = _garagem(voltas, tmp_path, S1, s2="traseira")  # voltou à barra de antes e ainda não deu voltas
    assert set(r["mudou"]) == {"arb_f"} and r["sente"] == ""
    ag = report.agora(r)
    assert ag["titulo"] == "Agora conduz" and not ag["itens"] and "de 5 para 4" in ag["frase"]


def test_o_que_o_ecra_pede_e_sempre_o_da_folha(voltas, tmp_path):  # noqa: F811
    """Seja qual for o setup na garagem, cada valor de partida é o da garagem e o de chegada o da folha."""
    muitas = S1
    for k, v in (("Chassis.FrontBrakes.ArbBlades", "2"), ("Chassis.Rear.ArbBlades", "5"), ("Chassis.GearsDifferential.DiffPreload", "44 ft-lbf")):
        muitas = demo.set_value(muitas, k, v)
    for s in (S1, S2, demo.set_value(S2, "Chassis.Rear.ArbBlades", "3"), muitas):
        r = _garagem(voltas, tmp_path, s)
        folha = {p: it for it in r["completo"]["folha"] for p in it["pids"]}
        carro = read_setup(s)
        for m in report.agora(r)["itens"]:
            assert all(m["de"] == carro[p].value.raw for p in m["pids"])
            if r["mudou"]:
                assert all(folha[p]["muda"] and folha[p]["proposto"] == m["para"] for p in m["pids"])


def test_se_ja_voltou_atras_nao_manda_voltar(voltas, tmp_path):  # noqa: F811
    ev = {"verdict": "piorou", "delta": 0.3, "changes": [("arb_f", "4", "5")], "revert": [("arb_f", "4")]}
    diz = lambda s: report._ultimo({**_garagem(voltas, tmp_path, s), "history": [ev]})
    assert "Volta a pôr" in diz(S2)
    assert "já voltaste atrás" in diz(S1) and "Volta a pôr" not in diz(S1)
