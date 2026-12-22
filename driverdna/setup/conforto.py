"""O que o piloto sente com cada setup: pesa na decisão a par do tempo e da telemetria.

Um tempo bom pode custar muito esforço, e um carro que os números dão como solto pode ser aquele em que o
piloto está à vontade. Só ele o sabe, por isso a app pergunta (um toque, nunca obrigatório) antes de mexer:
  bem       confortável: a app não pede mudanças que alterem o comportamento do carro
  traseira  a traseira dá-lhe trabalho: a próxima mudança prende-a, mesmo que o tempo seja bom
  frente    a frente não vira: a próxima mudança trata disso

A resposta vale para aquele setup (carro, pista, tipo e valores da garagem). Com outros valores pergunta-se outra
vez. As correções ao volante medem-se nas voltas e só servem de apoio: nunca respondem pelo piloto.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import replace
from pathlib import Path

import numpy as np

from .diagnose import THR, Symptom, _corner_segments, _smooth, duvida, quentes
from .objetivo import _le, _muda, diferenca

SENTE = {"bem": "Estou confortável", "traseira": "A traseira dá-me trabalho", "frente": "A frente não vira"}
CORRECAO_GRAUS = 5.0  # provisório, graus no volante: abaixo disto é tremor da mão ou da força do volante, não uma correção
PISO_CORRECOES = 1.0  # variação mínima entre voltas, em correções por volta


def ficheiro(root: Path) -> Path:
    return Path(root) / "setup" / "conforto.json"


def impressao(params: dict) -> str:
    """Impressão digital do setup sem o combustível: gastar ou meter gasolina não muda a resposta."""
    v = sorted((p.pid, p.value.raw) for p in params.values() if p.adjustable and p.value is not None and p.base != "fuel")
    return hashlib.sha1(json.dumps(v).encode()).hexdigest()[:12]


def guardar(root: Path, car: str, track: str, tipo: str, setup: str, sente: str):
    if sente not in SENTE or not setup:
        raise ValueError(sente)
    _muda(ficheiro(root), lambda d: d.setdefault(f"{car}|{track}|{tipo}", {}).update({setup: sente}))


def ler(root: Path, car: str, track: str, tipo: str) -> dict:
    """{impressão do setup: resposta}"""
    d = _le(ficheiro(root)).get(f"{car}|{track}|{tipo}")
    return {k: v for k, v in d.items() if v in SENTE} if isinstance(d, dict) else {}


def dirige(diag, sente: str):
    """O diagnóstico com o que o piloto sente à frente do que se mediu. Os números dizem só onde se nota mais."""
    if sente not in ("traseira", "frente"):
        return diag
    tipo, sinal = ("OS", -1) if sente == "traseira" else ("US", 1)
    mesmos = [s for s in diag.symptoms if s.kind == tipo]
    if not mesmos:
        zonas = {z: b for z, b in diag.balance.items() if math.isfinite(b)}
        if not zonas:
            return diag
        (ph, cl) = max(zonas, key=lambda z: sinal * zonas[z])
        curvas = [c["n"] for c in diag.corners if c["cls"] == cl]
        mesmos = [Symptom(key=f"piloto_{ph}_{cl}", kind=tipo, phase=ph, cls=cl, severity=max(THR["resid"], sinal * zonas[(ph, cl)]),
                          consistency=1.0, n=0, corners=curvas, driver_share=0.0)]
    return replace(diag, symptoms=mesmos)


MEXEU = 0.2  # graus: deslocamento do equilíbrio numa zona que já não é a variação normal entre passagens


def efeito_previsto(pid: str, de: str, para: str, spec: dict) -> float | None:
    """Para onde a mudança leva o carro pelo que se sabe da peça: > 0 sai mais de frente, < 0 roda mais (traseira mais solta).
    None se neste carro não se sabe para que lado anda o número (sem manual)."""
    from .advisor import R, _click_sign
    from .params import parse_value

    va, vb = parse_value(de).num, parse_value(para).num
    if va is None or vb is None or va == vb:
        return None
    lado = 1 if vb > va else -1
    for r in R:
        if pid not in [f"{r.base}_{l}" if l else r.base for l in r.locs]:
            continue
        cs = _click_sign(r, spec, r.base, pid)
        if cs is None:
            return None
        return sum(r.eff.values()) * (1 if cs == lado else -1)
    return None


def _comparaveis(a, b) -> bool:
    """O mesmo critério dos testes de setup: seco com seco, pista a ±6 °C e o mesmo peso."""
    ca, cb = a.cond or {}, b.cond or {}
    if bool(ca.get("wet")) != bool(cb.get("wet")) or diferenca(a, b):
        return False
    return not ("track_c" in ca and "track_c" in cb and abs(ca["track_c"] - cb["track_c"]) > 6)


def _mexeu(x, y) -> tuple[float | None, dict]:
    """(quanto o equilíbrio mexeu em média, {zona: quanto}) entre dois stints (> 0: mais de frente).
    Só conta o que passa a variação normal das passagens, curva a curva; sem prova é None e a zona não entra."""
    from .advisor import _zona

    a, b = getattr(x, "diag", None), getattr(y, "diag", None)
    if a is None or b is None or not _comparaveis(x, y):
        return None, {}
    medidas = {z: m for z in a.balance if (m := _zona(a, b, *z)) is not None}
    if not medidas:
        return None, {}
    media = float(np.mean([d for d, _ in medidas.values()]))
    duv = 2 * math.sqrt(sum(se**2 for _, se in medidas.values())) / len(medidas)
    return (media if abs(media) >= max(MEXEU / 2, duv) else None), {z: d for z, (d, se) in medidas.items() if abs(d) >= max(MEXEU, 2 * se)}


def efeito_medido(pid: str, de: str, para: str, stints: list) -> tuple[float, str] | None:
    """Sem manual: o lado da peça visto num teste anterior em que só ela mudou, no mesmo sentido.
    Devolve (efeito, texto) do teste mais recente, ou None se nunca se mediu com prova ou se os testes se contradizem."""
    from .params import parse_value
    from .setup_completo import _diferentes, _grupo

    va, vb = parse_value(de).num, parse_value(para).num
    if va is None or vb is None or va == vb:
        return None
    lado = 1 if vb > va else -1
    vistos = []
    for x, y in zip(stints[:-2], stints[1:-1]):
        dif = _diferentes(x.params, y.params, list(y.params))
        if {_grupo(p) for p in dif} != {_grupo(pid)} or pid not in dif:
            continue
        a, b = parse_value(dif[pid]).num, y.params[pid].value.num if y.params[pid].value else None
        if a is None or b is None or (1 if b > a else -1) != lado:
            continue
        m = _mexeu(x, y)[0]
        if m is not None:
            vistos.append((m, f"no teste de {dif[pid]} para {y.params[pid].value.raw} o carro passou a {'sair mais de frente' if m > 0 else 'rodar mais'}"))
    return vistos[-1] if vistos and len({m > 0 for m, _ in vistos}) == 1 else None


def desfaz(sente: str, testes: list, stints: list, spec: dict) -> tuple[list, tuple | None]:
    """As mudanças em teste que vão no sentido do que o piloto sente, para voltar só essas ao valor de antes.

    Conta só uma mudança já conduzida (as últimas voltas foram com ela): o que ele sente é desse carro.
    Primeiro pelo que se sabe da peça; se neste carro não se sabe o lado, pelo que as voltas mostraram
    (o equilíbrio mexeu-se no sentido da queixa entre o stint de antes e o do teste).
    Se o setup de antes também lhe dava trabalho, não se volta a ele: seria andar para trás e para a frente.
    Se não se sabe qual delas é, volta-se ao setup de antes do teste, inteiro, que o jogo já aceitou e ele já conduziu
    (itens com 'sem_certeza'), em vez de mexer numa peça nova.
    Devolve (itens a desfazer, (fase, tipo de curva) onde mais se notou ou None)."""
    if sente not in ("traseira", "frente") or not testes or len(stints or []) < 2 or getattr(stints[-2], "sente", "") in ("traseira", "frente"):
        return [], None
    sinal = -1 if sente == "traseira" else 1  # traseira: o carro passou a rodar mais (para negativo)
    ultimo = stints[-1].params
    conduzidas = [it for it in testes
                  if all(ultimo.get(pid) is not None and ultimo[pid].value is not None
                         and ultimo[pid].value.raw.replace(" ", "") == it["por_testar"]["para"].replace(" ", "") for pid in it["pids"])]
    if not conduzidas:
        return [], None
    media, zonas = _mexeu(stints[-2], stints[-1])
    zona = max((z for z in zonas if sinal * zonas[z] > 0), key=lambda z: sinal * zonas[z], default=None)
    sabidas, sem_lado = [], []
    for it in conduzidas:
        e = efeito_previsto(it["pids"][0], it["por_testar"]["de"], it["por_testar"]["para"], spec)
        if e is None:
            m = efeito_medido(it["pids"][0], it["por_testar"]["de"], it["por_testar"]["para"], stints)
            if m is not None:
                e = m[0]
                it = {**it, "como_se_sabe": m[1]}
        if e is None:
            sem_lado.append(it)
        elif sinal * e > 0:
            sabidas.append(it)
    if sabidas:
        return sabidas, zona
    if sem_lado and media is not None and sinal * media > 0:
        return sem_lado, zona
    molhado = [bool((s.cond or {}).get("wet")) for s in stints[-2:]]
    if sem_lado and media is None and molhado[0] == molhado[1]:  # com a chuva a queixa pode ser da pista
        return [{**it, "sem_certeza": True} for it in conduzidas], None
    return [], None


def no_teste(ev: dict, antes: str, depois: str):
    """O resultado de um teste também é o que o piloto sentiu: confortável, a app não manda voltar atrás;
    nem manda voltar a um setup que lhe dava trabalho só por ser mais rápido."""
    ev["sente"] = (antes, depois)
    if depois == "bem" or antes in ("traseira", "frente"):
        ev.pop("revert", None)


# -- esforço medido ------------------------------------------------------------
def _inversoes(graus) -> int:
    """Quantas vezes o volante troca de sentido em mais de CORRECAO_GRAUS."""
    n, lado, extremo = 0, 0, graus[0]
    for g in graus:
        if lado >= 0 and g > extremo or lado <= 0 and g < extremo:
            if lado == 0 and abs(g - graus[0]) >= CORRECAO_GRAUS:
                lado = 1 if g > graus[0] else -1
            if lado:
                extremo = g
        elif lado and abs(g - extremo) >= CORRECAO_GRAUS:
            n, lado, extremo = n + 1, -lado, g
    return n


def correcoes(lap) -> float:
    """Correções ao volante dentro das curvas, numa volta. Virar e endireitar é uma troca de sentido normal e não conta."""
    maximo = float(lap.meta.get("steer_max") or 0.0)
    if maximo <= 0:
        return math.nan
    graus = np.degrees(_smooth(lap.data["steer"], 5) * maximo)
    return float(sum(max(0, _inversoes(graus[i:j + 1].tolist()) - 1) for i, j in _corner_segments(lap.data)))


def trabalho(stints: list) -> dict | None:
    """{'agora', 'antes'}: correções por volta com este setup e, só se a diferença for certa, com o anterior."""
    def mede(st):
        return duvida([correcoes(l) for l in quentes(st.laps) if l.meta.get("valid", True)], PISO_CORRECOES)

    if not stints:
        return None
    m, d = mede(stints[-1])
    if not math.isfinite(d):  # menos de duas voltas
        return None
    out = {"agora": m, "antes": None}
    if len(stints) > 1 and bool(stints[-1].cond.get("wet")) == bool(stints[-2].cond.get("wet")):
        m0, d0 = mede(stints[-2])
        if math.isfinite(d0) and abs(m - m0) > math.hypot(d, d0):
            out["antes"] = m0
    return out
