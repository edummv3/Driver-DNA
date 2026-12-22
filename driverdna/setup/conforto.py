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
from .objetivo import _le, _muda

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


def no_teste(ev: dict, antes: str, depois: str):
    """O resultado de um teste também é o que o piloto sentiu: confortável, a app não manda voltar atrás."""
    ev["sente"] = (antes, depois)
    if depois == "bem":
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
