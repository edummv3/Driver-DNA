"""Sem número fixo de voltas: uma mudança aparece quando o efeito se repete e é maior do que a variação do piloto."""

import math
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from driverdna.setup import demo, report
from driverdna.setup.advisor import evaluate, insistencia
from driverdna.setup.diagnose import Symptom, _por_medir, _provado, duvida
from driverdna.setup.engine import run
from driverdna.setup.params import read_setup
from driverdna.setup.setup_completo import _seguidas_ate_as_boxes
from driverdna.setup.table import SetupTable
from driverdna.storage import load_laps

SINT = Symptom("US_meio_lenta", "US", "meio", "lenta", 1.0, 1.0, 3, [1], 0.0)


def _passes(por_volta):
    return [NS(lap=i, cls="lenta", resid={"meio": x}, os_event={"meio": False}) for i, v in enumerate(por_volta) for x in v]


def test_efeito_grande_prova_se_depressa_e_irregular_nao():
    assert _provado(SINT, _passes([[1.0, 1.1], [1.05, 1.0]]))  # grande e igual: duas voltas chegam
    assert not _provado(SINT, _passes([[1.0, 1.1, 1.0]]))  # uma volta só nunca prova, por muitas passagens que tenha
    assert not _provado(SINT, _passes([[1.4], [0.1], [0.6]]))  # varia tanto que pode não ser nada
    assert _provado(SINT, _passes([[1.4], [0.1], [0.6], [0.9], [0.8], [0.5], [1.0]]))  # a mesma variação, com mais voltas


def test_equilibrado_tambem_precisa_de_prova():
    zona = lambda v: _por_medir(_passes(v), {("meio", "lenta"): 9}, [], False)
    assert zona([[0.0], [0.05], [0.0]]) == []  # dúvida pequena: está mesmo equilibrado
    assert zona([[0.5], [-0.5], [0.1]]) == [("meio", "lenta")]
    assert _por_medir(_passes([[0.0], [0.0]]), {("meio", "lenta"): 2}, [], True)  # pneus frios não provam nada
    assert math.isinf(duvida([1.0], 0.1)[1])


def _voltas(ts, inicio=3):
    return [NS(lap_time=t, meta={"valid": True, "volta_stint": inicio + i, "lap_index": inicio + i}) for i, t in enumerate(ts)]


def _teste(a, b):
    s = lambda x: {"params": read_setup({"Chassis": {"Rear": {"ArbBlades": x[0]}}}), "laps": x[1], "diag": None}
    return evaluate(s(("1", a)), s(("2", b)))


def test_comparacao_sem_minimo_de_voltas():
    assert _teste(_voltas([109.0, 109.05]), _voltas([107.5, 107.55]))["verdict"] == "melhorou"  # diferença enorme e repetida
    pouco = _teste(_voltas([109.0, 109.2]), _voltas([108.8, 109.0]))
    assert pouco["verdict"] == "inconclusivo"
    frio = _teste(_voltas([109.0] * 5), _voltas([112.0, 111.0], inicio=1))
    assert "delta" not in frio and frio["poucos"]  # só voltas de aquecer pneus: não se compara


def test_teste_com_poucas_voltas_nao_conta_como_insistir(tmp_path):
    ev = {"changes": [("arb_r", "1", "2")], "verdict": "inconclusivo"}
    t = SetupTable(tmp_path, "Chevrolet Corvette Z06 GT3.R")
    assert insistencia([ev, ev], t)[0] == 2
    assert insistencia([ev, dict(ev, poucos=True)], t)[0] == 1


def test_cambagem_so_com_voltas_seguidas():
    v = lambda n, s, m=None: NS(meta={"lap_index": n, "volta_stint": s, **({"motivo": m} if m else {})})
    # três saídas curtas somam seis voltas, mas os pneus nunca aqueceram
    assert _seguidas_ate_as_boxes([v(1, 2), v(2, 3), v(3, 1, "boxes"), v(4, 2), v(5, 3), v(6, 1, "boxes")]) == 3


@pytest.mark.parametrize("n", [3, 4, 5, 10])
def test_a_app_diz_sempre_onde_esta(tmp_path, n):
    demo.run_stint(tmp_path, demo.BASE_SETUP_IMPERIAL, datetime(2026, 12, 20, 21), n, 11, rivals=False)
    res = run(load_laps(tmp_path), tmp_path, [])[0]
    ag = report.agora(res)
    print(n, ag["titulo"], [m["nome"] for m in ag["itens"]], ag["frase"])
    if n == 3:  # só uma volta com pneus quentes
        assert not ag["itens"] and not ag.get("pronto") and "prova" in ag["frase"]
    if n == 10:
        assert ag["itens"]


def test_nada_na_app_pede_um_numero_de_voltas(tmp_path):
    demo.generate(tmp_path)
    res = run(load_laps(tmp_path), tmp_path, [])[0]
    vazio = report.documento([])
    pede = re.compile(r"(faz|fizeres|mais|faltam|pelo menos)\s+(\d+|umas)\s+voltas|\d+ de \d+ voltas", re.I)
    textos = [report.documento([res]), vazio, (Path(report.__file__).parent.parent / "janela.html").read_text(encoding="utf-8")]
    assert [m.group(0) for t in textos for m in pede.finditer(re.sub(r"base64,[^']+", "", t))] == []


def _res(tmp_path):
    t = datetime(2026, 12, 20, 21)
    demo.run_stint(tmp_path, demo.BASE_SETUP_IMPERIAL, t, 10, 11, rivals=False)
    return run(load_laps(tmp_path), tmp_path, [])[0]


def test_acrescenta_ou_espera_pela_ordem_de_afinacao(tmp_path):
    res = _res(tmp_path)
    p = res["params"]
    linha = lambda pid, para: {"pids": [pid], "nome": pid, "atual": p[pid].value.raw, "proposto": para, "porque": "x", "origem": "visto"}
    sozinhas = len(report.agora(res)["itens"])
    fc = res["completo"]
    fc["mudancas"] = [linha("bias", "54.0%")]
    ag = report.agora(res)
    assert ag["folha"] and len(ag["itens"]) == 1 + sozinhas and not ag["depois"]
    assert "o resultado vale para o conjunto" in report.documento([res])
    fc["mudancas"] = [linha("wing", "7.5 degrees")]  # a asa muda o equilíbrio: o resto espera
    ag = report.agora(res)
    assert len(ag["itens"]) == 1 and "Fica para depois" in ag["depois"]


def test_saida_longa_so_com_o_setup_pronto(tmp_path):
    from driverdna.setup import objetivo

    res = _res(tmp_path)
    o = res["completo"]["objetivo"] = {**objetivo.plano({**objetivo.ler(None, "", ""), "tipo": "endurance", "nome": "Endurance"}, res["stints"], res["params"]), "evoluiu": False}
    assert "saída longa" not in report._objetivo(res, report.agora(res))
    assert "saída longa" in report._objetivo(res, {"pronto": True})
    o["evoluiu"] = True
    assert "saída longa" not in report._objetivo(res, {"pronto": True})
