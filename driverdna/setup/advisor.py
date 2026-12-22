"""Motor de sugestões: do diagnóstico da tua condução para cliques na garagem.

Regras:
- Uma mudança de cada vez, a não ser que outra trate de um problema diferente ou
  compense o que a primeira estraga: aí vão juntas e o teste vale para o conjunto.
- Cada sugestão diz o parâmetro, o sentido, quantos cliques e (quando o salto
  é conhecido) o valor exato antes e depois. Nunca um valor que o jogo não
  aceite: o passo vem do manual ou foi visto na garagem; se não for conhecido,
  a app diz só os cliques e lê o valor depois.
- A escolha pesa todo o comportamento do carro: uma mudança que corrige a
  saída mas estraga o meio da curva perde pontos.
- O que se explica pela condução vira dica de condução, não mudança de setup.
- Cada mudança fica registada como um teste: no stint seguinte a app compara
  tempos e comportamento e diz se fica ou se voltas ao valor anterior.

Os efeitos de cada ajuste vêm do manual oficial do carro (página indicada) e
da dinâmica do veículo. O tamanho dos efeitos é relativo (para ordenar
alternativas), não uma previsão de décimas.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .diagnose import THR, Diagnosis, quentes, t975, voltas_usadas
from .params import CORNER_PT, Param, diff, parse_value
from .table import SetupTable, _mm, canon, clicks_for_amount, equivalencia

# Ordem dos guias de setup: asa, alturas, molas, barras, diferencial e só no fim os amortecedores.
ULTIMOS = ("lsc", "lsr", "hsc", "hsr")

PROFILE = {"mec": {"lenta": 1.0, "media": 0.7, "rapida": 0.4},
           "aero": {"lenta": 0.1, "media": 0.5, "rapida": 1.0},
           "tudo": {"lenta": 1.0, "media": 1.0, "rapida": 1.0}}


@dataclass
class Remedy:
    """Uma ação física. 'eff' = efeito por fase (positivo = mais subviragem)."""
    key: str
    base: str  # parâmetro base
    locs: tuple  # ("f",) eixo, ("lf","rf") par, ("",) carro
    action: str  # texto: "mais rígida"
    sense: str  # como passar a cliques: "stiffer", "damping", "up", "down"
    eff: dict
    profile: str
    extras: dict = field(default_factory=dict)  # tracao, travagem, corretores, arrasto
    rank: int = 2  # 1 = tenta primeiro (efeito limpo e reversível)
    amount_mm: float | None = None  # alturas: variação em mm em vez de 1 clique
    why: str = ""
    src: str = ""


R = []


def _r(*a, **k):
    R.append(Remedy(*a, **k))


# Barras (manual p. 14, 18, 23)
_r("arb_f_soft", "arb", ("f",), "mais macia", "softer", {"entrada": -0.3, "meio": -0.8, "saida": -0.5}, "mec",
   {"corretores": 0.1}, 1, why="menos rigidez à frente dá mais aderência ao eixo dianteiro em apoio", src="Manual p. 14 e 23: barra dianteira mais macia = menos subviragem")
_r("arb_f_stiff", "arb", ("f",), "mais rígida", "stiffer", {"entrada": 0.3, "meio": 0.8, "saida": 0.5}, "mec", {}, 1,
   why="mais rigidez à frente acalma a traseira em apoio", src="Manual p. 14 e 23: barra dianteira mais rígida = mais subviragem")
_r("arb_r_soft", "arb", ("r",), "mais macia", "softer", {"entrada": 0.3, "meio": 0.8, "saida": 0.6}, "mec", {"tracao": 0.3}, 1,
   why="menos rigidez atrás dá mais aderência e tração ao eixo traseiro", src="Manual p. 18 e 23: barra traseira mais macia = menos sobreviragem")
_r("arb_r_stiff", "arb", ("r",), "mais rígida", "stiffer", {"entrada": -0.3, "meio": -0.8, "saida": -0.6}, "mec", {"tracao": -0.3}, 1,
   why="mais rigidez atrás ajuda o carro a rodar", src="Manual p. 18 e 23: barra traseira mais rígida = mais sobreviragem")
# Travões (p. 15)
_r("bias_fwd", "bias", ("",), "para a frente", "up", {"entrada": 0.5, "meio": 0.0, "saida": 0.0}, "tudo", {"travagem": 0.6}, 1,
   why="mais travagem à frente estabiliza a traseira a travar", src="Manual p. 15: repartição para a frente = mais estabilidade, mais risco de bloquear à frente")
_r("bias_rear", "bias", ("",), "para trás", "down", {"entrada": -0.5, "meio": 0.0, "saida": 0.0}, "tudo", {"travagem": -0.6}, 1,
   why="menos travagem à frente deixa as rodas da frente virar melhor a travar", src="Manual p. 15 e guia Coach Dave: repartição para trás = mais rotação na entrada")
# Diferencial (p. 19 e 24)
_r("preload_up", "diff_preload", ("",), "mais pré-carga", "up", {"entrada": 0.3, "meio": 0.2, "saida": -0.3}, "mec", {"travagem": 0.4}, 2,
   why="mais pré-carga estabiliza a entrada e o levantar do pé", src="Manual p. 24: mais pré-carga = menos sobreviragem ao levantar, mais estabilidade na entrada, mais sobreviragem com acelerador")
_r("preload_down", "diff_preload", ("",), "menos pré-carga", "down", {"entrada": -0.3, "meio": -0.2, "saida": 0.3}, "mec", {"travagem": -0.4}, 2,
   why="menos pré-carga deixa o carro rodar sem acelerador e acalma a saída", src="Manual p. 24: menos pré-carga = menos subviragem sem acelerador, menos sobreviragem com acelerador")
_r("faces_up", "diff_faces", ("",), "mais discos", "up", {"entrada": 0.3, "meio": 0.0, "saida": -0.4}, "mec", {"corretores": 0.2}, 3,
   why="mais discos bloqueiam mais o diferencial", src="Manual p. 19 e 24: mais discos = mais subviragem sem acelerador, mais sobreviragem com acelerador, menos patinagem da roda interior nos corretores")
_r("faces_down", "diff_faces", ("",), "menos discos", "down", {"entrada": -0.3, "meio": 0.0, "saida": 0.4}, "mec", {"corretores": -0.2}, 3,
   why="menos discos soltam o diferencial", src="Manual p. 19 e 24: menos discos = menos subviragem sem acelerador, menos sobreviragem com acelerador")
# Eletrónica (p. 15)
_r("tc_up", "tc", ("",), "+1 (mais intervenção)", "up", {"entrada": 0.0, "meio": 0.0, "saida": 0.4}, "mec", {"tracao": 0.5}, 1,
   why="o controlo de tração corta mais cedo a patinagem atrás", src="Manual p. 15: mais intervenção = menos patinagem e desgaste atrás, mas pode travar a saída se cortar demais")
_r("tc_down", "tc", ("",), "-1 (menos intervenção)", "down", {"entrada": 0.0, "meio": 0.0, "saida": -0.15}, "mec", {"tracao": -0.3}, 2,
   why="com menos cortes de potência o carro acelera mais na saída", src="Manual p. 15")
# Amortecedores (p. 20). "damping" = mais amortecimento.
_r("lsc_f_more", "lsc", ("f",), "mais amortecimento", "damping", {"entrada": 0.4, "meio": 0.1, "saida": 0.0}, "tudo", {}, 2,
   why="a frente comprime mais devagar a travar e a virar", src="Manual p. 20: mais compressão lenta à frente = mais subviragem a travar")
_r("lsc_f_less", "lsc", ("f",), "menos amortecimento", "undamping", {"entrada": -0.4, "meio": -0.1, "saida": 0.0}, "tudo", {}, 2,
   why="a frente carrega mais depressa na entrada e vira melhor", src="Manual p. 20: menos compressão lenta à frente = menos subviragem a travar")
_r("lsc_r_more", "lsc", ("r",), "mais amortecimento", "damping", {"entrada": -0.1, "meio": 0.0, "saida": 0.25}, "tudo", {"tracao": 0.3}, 2,
   why="a traseira assenta e ganha tração ao acelerar", src="Manual p. 20: mais compressão lenta atrás = mais tração com acelerador")
_r("lsr_f_less", "lsr", ("f",), "menos amortecimento", "undamping", {"entrada": 0.0, "meio": -0.05, "saida": -0.3}, "tudo", {}, 2,
   why="a frente sobe mais livre ao acelerar e não perde aderência", src="Manual p. 20: mais extensão lenta à frente segura a frente em baixo mas dá subviragem com acelerador")
_r("lsr_r_more", "lsr", ("r",), "mais amortecimento", "damping", {"entrada": 0.3, "meio": 0.05, "saida": 0.0}, "tudo", {"travagem": 0.3}, 2,
   why="a traseira levanta mais devagar a travar", src="Manual p. 20: mais extensão lenta atrás estabiliza a travar")
_r("lsr_r_less", "lsr", ("r",), "menos amortecimento", "undamping", {"entrada": -0.3, "meio": -0.05, "saida": 0.0}, "tudo", {"travagem": -0.3}, 3,
   why="a traseira alivia mais a travar e o carro roda", src="Manual p. 20")
_r("hsc_less", "hsc", ("f", "r"), "menos amortecimento", "undamping", {"entrada": 0.0, "meio": 0.0, "saida": 0.0}, "tudo", {"corretores": 0.5}, 2,
   why="a suspensão engole melhor corretores e lombas", src="Manual p. 20: menos compressão rápida absorve lombas e corretores, à custa da plataforma aerodinâmica")
# Aerodinâmica (p. 13, 18, 23)
_r("wing_up", "wing", ("",), "+1 grau", "up", {"entrada": 0.3, "meio": 0.6, "saida": 0.5}, "aero", {"arrasto": 1.0, "travagem": 0.2}, 2,
   why="mais asa dá mais apoio e leva o equilíbrio para trás", src="Manual p. 23: mais asa = mais subviragem, mais apoio, mais arrasto")
_r("wing_down", "wing", ("",), "-1 grau", "down", {"entrada": -0.3, "meio": -0.6, "saida": -0.5}, "aero", {"arrasto": -1.0, "travagem": -0.2}, 2,
   why="menos asa leva o equilíbrio para a frente e dá velocidade de ponta", src="Manual p. 23: menos asa = mais sobreviragem, menos apoio, menos arrasto")
_r("rh_f_down", "ride_height", ("lf", "rf"), "-1,5 mm", "down", {"entrada": -0.3, "meio": -0.6, "saida": -0.5}, "aero", {}, 2, amount_mm=-1.5,
   why="frente mais baixa dá mais apoio à frente em velocidade", src="Manual p. 16 e 23: frente mais baixa = mais apoio à frente; menos mm = equilíbrio para a frente")
_r("rh_f_up", "ride_height", ("lf", "rf"), "+1,5 mm", "up", {"entrada": 0.3, "meio": 0.6, "saida": 0.5}, "aero", {}, 2, amount_mm=1.5,
   why="frente mais alta tira apoio à frente em velocidade", src="Manual p. 16 e 23")
_r("rh_r_down", "ride_height", ("lr", "rr"), "-5 mm", "down", {"entrada": 0.3, "meio": 0.6, "saida": 0.5}, "aero", {"travagem": 0.2}, 3, amount_mm=-5.0,
   why="traseira mais baixa leva o equilíbrio aerodinâmico para trás", src="Garagem do iRacing: traseira -5 mm equivale a asa +1 no equilíbrio")
_r("rh_r_up", "ride_height", ("lr", "rr"), "+5 mm", "up", {"entrada": -0.3, "meio": -0.6, "saida": -0.5}, "aero", {"travagem": -0.2}, 3, amount_mm=5.0,
   why="traseira mais alta leva o equilíbrio aerodinâmico para a frente", src="Garagem do iRacing: traseira +5 mm equivale a asa -1 no equilíbrio")
# Geometria (p. 14, 16, 18)
_r("toe_f_out", "toe_front", ("f",), "mais divergência", "down", {"entrada": -0.35, "meio": -0.1, "saida": 0.0}, "mec", {}, 3,
   why="mais divergência à frente dá resposta na viragem", src="Manual p. 14: mais divergência = mais escorregamento da roda interior e menos estabilidade em reta")
_r("toe_r_in", "toe", ("lr", "rr"), "mais convergência", "up", {"entrada": 0.2, "meio": 0.2, "saida": 0.3}, "tudo", {"arrasto": 0.2}, 3,
   why="mais convergência atrás estabiliza a traseira", src="Manual p. 18: mais convergência atrás = mais estabilidade, menos resposta, mais arrasto; manter esquerda = direita")
_r("camber_f_more", "camber", ("lf", "rf"), "mais negativa", "down", {"entrada": -0.15, "meio": -0.4, "saida": -0.2}, "tudo", {"travagem": -0.2}, 4,
   why="mais cambagem à frente dá mais aderência lateral ao eixo dianteiro", src="Manual p. 16: mais cambagem à frente = mais aderência em curva média e rápida, menos travagem")
# Molas (p. 16 e 18)
_r("spring_f_soft", "spring", ("lf", "rf"), "mais macia", "down", {"entrada": -0.2, "meio": -0.4, "saida": -0.3}, "mec", {"corretores": 0.3}, 4,
   why="mola dianteira mais macia dá aderência mecânica à frente", src="Manual p. 16: molas mais macias = mais aderência mecânica, pior plataforma aerodinâmica")
_r("spring_r_soft", "spring", ("lr", "rr"), "mais macia", "down", {"entrada": 0.2, "meio": 0.4, "saida": 0.5}, "mec", {"tracao": 0.4, "corretores": 0.3}, 4,
   why="mola traseira mais macia dá tração na saída de curvas lentas", src="Manual p. 18: molas traseiras rígidas perdem tração a sair de curvas lentas com acelerador agressivo")
_r("spring_r_stiff", "spring", ("lr", "rr"), "mais rígida", "up", {"entrada": -0.2, "meio": -0.4, "saida": -0.4}, "mec", {"tracao": -0.4}, 4,
   why="mola traseira mais rígida ajuda o carro a rodar", src="Manual p. 18")

REMEDIES = {r.key: r for r in R}
TITLES = {
    "arb_f_soft": "Barra dianteira mais macia", "arb_f_stiff": "Barra dianteira mais rígida",
    "arb_r_soft": "Barra traseira mais macia", "arb_r_stiff": "Barra traseira mais rígida",
    "bias_fwd": "Repartição de travagem para a frente", "bias_rear": "Repartição de travagem para trás",
    "preload_up": "Mais pré-carga no diferencial", "preload_down": "Menos pré-carga no diferencial",
    "faces_up": "Mais discos de fricção no diferencial", "faces_down": "Menos discos de fricção no diferencial",
    "tc_up": "Controlo de tração +1", "tc_down": "Controlo de tração -1",
    "lsc_f_more": "Mais compressão lenta à frente", "lsc_f_less": "Menos compressão lenta à frente",
    "lsc_r_more": "Mais compressão lenta atrás", "lsr_f_less": "Menos extensão lenta à frente",
    "lsr_r_more": "Mais extensão lenta atrás", "lsr_r_less": "Menos extensão lenta atrás",
    "hsc_less": "Menos compressão rápida (frente e trás)",
    "wing_up": "Asa traseira +1 grau", "wing_down": "Asa traseira -1 grau",
    "toe_f_out": "Mais divergência à frente", "toe_r_in": "Mais convergência atrás",
    "camber_f_more": "Mais cambagem negativa à frente",
    "spring_f_soft": "Molas dianteiras mais macias", "spring_r_soft": "Molas traseiras mais macias",
    "spring_r_stiff": "Molas traseiras mais rígidas",
}


@dataclass
class Suggestion:
    remedy: Remedy
    score: float
    changes: list  # [(Param, Value|None alvo, cliques, nota)]
    targets: list  # sintomas que resolve
    side: list  # zonas que podem piorar
    note: str = ""
    junto: tuple | None = None  # (porquê, sintomas novos, zonas compensadas) quando se faz com a principal

    @property
    def title(self) -> str:
        if self.remedy.amount_mm is not None:
            mm = self.remedy.amount_mm
            return f"{'Frente' if self.remedy.locs[0] == 'lf' else 'Traseira'} {_mm(abs(mm))} mm mais {'baixa' if mm < 0 else 'alta'}"
        return TITLES.get(self.remedy.key, self.remedy.key)


def _click_sign(rem: Remedy, spec: dict, base: str, pid: str) -> int | None:
    ps = spec.get("params", {}).get(pid, {})
    if rem.sense in ("up", "down"):
        return 1 if rem.sense == "up" else -1
    if rem.sense in ("stiffer", "softer"):
        d = ps.get("stiffer")
        if d is None:
            return None
        s = 1 if d == "up" else -1
        return s if rem.sense == "stiffer" else -s
    if rem.sense in ("damping", "undamping"):
        d = ps.get("more_damping")
        if d is None:
            return None
        s = 1 if d == "up" else -1
        return s if rem.sense == "damping" else -s
    return None


def _cells(diag: Diagnosis):
    """Peso e sentido de cada zona (fase x classe) para a pontuação."""
    cells = {}
    for s in diag.symptoms:
        w = s.severity * s.consistency * (1 - 0.7 * s.driver_share)
        cells[(s.phase, s.cls)] = (1 if s.kind == "US" else -1, w, s)
    for (ph, cl), b in diag.balance.items():
        if (ph, cl) in cells or not math.isfinite(b):
            continue
        if abs(b) > 0.6 * THR["resid"]:
            cells[(ph, cl)] = (1 if b > 0 else -1, -0.12, None)  # perto do limite: não empurrar mais
        else:
            cells[(ph, cl)] = (0, 0.05, None)  # equilibrado: mudar muito também custa
    return cells


def _f(x) -> float:
    return x if isinstance(x, (int, float)) and math.isfinite(x) else 0.0


def _extras_need(diag: Diagnosis) -> dict:
    need = {}
    tr, repete = diag.traction, getattr(diag, "repete", None) or {}
    if repete.get("tracao", True) and _f(tr.get("tc_median")) > 0.35:
        need["tracao"] = min(1.0, tr["tc_median"])
    if repete.get("travagem", True) and _f(diag.braking.get("entry_os_rate")) > 0.25:
        need["travagem"] = diag.braking["entry_os_rate"]
    if repete.get("corretores", True) and diag.kerbs.get("available") and _f(diag.kerbs.get("upset_rate")) > 0.3:
        need["corretores"] = diag.kerbs["upset_rate"]
    return need


def _do_carro(rem: Remedy, table: SetupTable, present: list) -> Remedy | None:
    """A mesma ação com os mm que valem 1 grau de asa neste carro. None se não se sabe quanto vale ou, a baixar, até onde o jogo deixa."""
    if rem.amount_mm is None:
        return rem
    eq = equivalencia(table.spec)
    if eq is None or (rem.sense == "down" and any(table.limites(p)[0] is None for p in present)):
        return None
    frente = rem.locs[0] == "lf"
    mm = math.copysign(eq[0] if frente else eq[1], rem.amount_mm)
    asa = "-1" if (mm < 0) == frente else "+1"  # frente mais baixa ou traseira mais alta: equilíbrio para a frente, como menos asa
    return replace(rem, amount_mm=mm, action=f"{'+' if mm > 0 else '-'}{_mm(abs(mm))} mm",
                   src=f"{'Frente' if frente else 'Traseira'} {'+' if mm > 0 else '-'}{_mm(abs(mm))} mm equivale a asa {asa} no equilíbrio. "
                       + table.spec["targets"]["wing_equivalence"].get("src", ""))


def rank_remedies(diag: Diagnosis, params: dict[str, Param], table: SetupTable, used: set | None = None) -> list[Suggestion]:
    cells = _cells(diag)
    need = _extras_need(diag)
    style = diag.style
    out = []
    for rem in R:
        pids = [f"{rem.base}_{l}" if l else rem.base for l in rem.locs]
        if rem.base == "toe_front":
            pids = ["toe_front_f"]
        present = [params.get(pid) for pid in pids]
        if any(p is None or not p.adjustable for p in present):
            continue
        rem = _do_carro(rem, table, present)
        if rem is None:
            continue
        score, targets, side = 0.0, [], []
        for (ph, cl), (sgn, w, sym) in cells.items():
            e = rem.eff.get(ph, 0.0) * PROFILE[rem.profile][cl]
            if sgn == 0:
                score -= w * abs(e)
                continue
            gain = -sgn * e
            score += abs(w) * gain
            if sym is not None and gain > 0.15:
                targets.append(sym)
            if sym is None and w < 0 and gain < -0.15:
                side.append((ph, cl))
            if sym is not None and gain < -0.15:
                side.append((ph, cl))
        for k, v in rem.extras.items():
            if k in need:
                score += 0.5 * need[k] * v
        # estilo do piloto
        if style.get("trail_braker") and rem.key == "bias_fwd":
            score *= 0.7  # quem trava a virar perde rotação com a repartição muito à frente
        if style.get("aggressive_throttle") and rem.key in ("tc_up", "faces_down", "preload_down"):
            score *= 1.25
        if rem.key == "tc_up" and not (_f(diag.traction.get("tc_median")) or _f(diag.traction.get("exit_os_rate"))):
            score *= 0.5
        if rem.key == "tc_down" and _f(diag.traction.get("exit_os_rate")) > 0.15:
            score = -1
        score /= (1 + 0.25 * (rem.rank - 1))
        if score <= 0.01:
            continue
        if rem.base == "wing" and diag.speed.get("vmax_kmh", 0) > 270 and rem.key == "wing_up":
            score *= 0.6  # pista muito rápida: asa custa velocidade de ponta
        changes = []
        ok = True
        for pid, p in zip(pids, present):
            sign = _click_sign(rem, table.spec, rem.base, pid)
            if sign is None:
                changes.append((p, None, None, "sentido por confirmar no manual deste carro"))
                score *= 0.5
                continue
            n = sign
            if rem.amount_mm is not None:
                n2, src = clicks_for_amount(table, p, rem.amount_mm)
                n = n2 if n2 is not None else sign
            elif rem.base in ("lsc", "lsr", "hsc", "hsr"):
                worst = max([s.severity for s in diag.symptoms] or [0])
                n = sign * (2 if worst > 2 * THR["resid"] else 1)
            tgt, note = table.target(p, n)
            if note == "limite":
                ok = False
                break
            changes.append((p, tgt, n, note))
        if not ok or not changes:
            continue
        if used and rem.base in used:
            score *= 0.8
        out.append(Suggestion(rem, score, changes, targets, sorted(set(side))))
    out.sort(key=lambda s: (s.remedy.base in ULTIMOS, -s.score))
    # uma sugestão por parâmetro base (a melhor)
    seen, uniq = set(), []
    for s in out:
        if s.remedy.base in seen:
            continue
        seen.add(s.remedy.base)
        uniq.append(s)
    return uniq


MAX_JUNTAS = 3


def _empurra(rems, ph, cl) -> float:
    return sum(r.eff.get(ph, 0.0) * PROFILE[r.profile][cl] for r in rems)


def _valor(rems, cells, need) -> float:
    """Benefício do conjunto, com os efeitos somados zona a zona."""
    v = 0.0
    for (ph, cl), (sgn, w, _) in cells.items():
        e = _empurra(rems, ph, cl)
        v += -w * abs(e) if sgn == 0 else abs(w) * -sgn * e
    return v + sum(0.5 * need[k] * x for r in rems for k, x in r.extras.items() if k in need)


def combine(diag: Diagnosis, sugg: list[Suggestion]) -> list[Suggestion]:
    """[principal, ...]: o que vale a pena fazer junto.

    Só entra outra mudança se tratar de um problema que a principal não resolve
    ou se compensar uma zona que ela piora, sem lhe tirar metade do efeito e sem
    estragar zonas novas. Reforçar a mesma coisa não é razão para juntar.
    """
    if not sugg:
        return []
    cells, need = _cells(diag), _extras_need(diag)
    juntas = [sugg[0]]
    main = sugg[0].remedy
    # sinal trocado = piora; zonas equilibradas contam nos dois sentidos
    def pior(rems):
        return {z: (-sgn * _empurra(rems, *z) if sgn else -abs(_empurra(rems, *z))) for z, (sgn, _, _) in cells.items()}
    while len(juntas) < MAX_JUNTAS:
        rems = [s.remedy for s in juntas]
        base, antes = _valor(rems, cells, need), pior(rems)
        feitos = {t.key for s in juntas for t in s.targets}
        melhor = None
        for c in sugg[1:]:
            if c in juntas or c.remedy.rank > 2 or c.remedy.base in ULTIMOS or any(n is None for _, _, n, _ in c.changes):
                continue
            com = rems + [c.remedy]
            depois = pior(com)
            novo = [t for t in c.targets if t.key not in feitos and t.driver_share < 0.5]
            compensa = [z for z, g in antes.items() if cells[z][0] and g < -0.15 and depois[z] > g + 0.1]
            if not novo and not compensa:
                continue
            if any(depois[z] < min(g, 0.0) - 0.1 and depois[z] < (-0.15 if cells[z][0] else -0.5) for z, g in antes.items()):
                continue  # piora uma zona com problema, ou desequilibra muito uma que está bem
            if any(depois[(t.phase, t.cls)] < 0.5 * -cells[(t.phase, t.cls)][0] * _empurra([main], t.phase, t.cls) for t in juntas[0].targets):
                continue  # anula o que a principal resolve
            v = _valor(com, cells, need)
            if v > 1.15 * base and (melhor is None or v > melhor[0]):
                melhor = (v, c, novo, compensa)
        if melhor is None:
            break
        _, c, novo, compensa = melhor
        c.junto = ("trata de outro problema", novo, []) if novo else ("compensa a primeira", [], compensa)
        juntas.append(c)
    return juntas


# ---------------------------------------------------------------------------
# Pneus, aerodinâmica, caixa, condução
# ---------------------------------------------------------------------------


def tyre_report(params: dict[str, Param], table: SetupTable) -> dict:
    """Leitura das temperaturas e pressões a quente que o iRacing mostra depois de voltar às boxes."""
    rows, tips = [], []
    for c in ("lf", "rf", "lr", "rr"):
        tp = params.get(f"temps_{c}")
        if tp is None or len(tp.value.nums) != 3:
            continue
        a, b, cc = tp.value.nums
        conv = (lambda x: (x - 32) * 5 / 9) if tp.value.unit == "f" else (lambda x: x)
        a, b, cc = conv(a), conv(b), conv(cc)
        # Esquerda: Exterior-Meio-Interior; direita: Interior-Meio-Exterior (como no ecrã)
        if "omi" in tp.path.lower() or c in ("lf", "lr"):
            outer, mid, inner = a, b, cc
        else:
            inner, mid, outer = a, b, cc
        hot = params.get(f"hot_pressure_{c}")
        cold = params.get(f"pressure_{c}")
        rows.append({"c": c, "inner": inner, "mid": mid, "outer": outer, "avg": (inner + mid + outer) / 3,
                     "hot": hot.value.raw if hot else "", "cold": cold.value.raw if cold else "",
                     "spread": inner - outer, "crown": mid - (inner + outer) / 2})
    if not rows:
        return {"rows": [], "tips": [], "available": False}
    if all(abs(r["inner"] - rows[0]["inner"]) < 0.01 and abs(r["spread"]) < 0.01 and abs(r["crown"]) < 0.01 for r in rows):
        return {"rows": rows, "tips": [], "available": False,
                "note": "As temperaturas ainda são as da garagem (iguais em todo o pneu). Volta às boxes depois de um stint para a app as ler."}
    for r in rows:
        name = CORNER_PT[r["c"]]
        cold = params.get(f"pressure_{r['c']}")
        no_minimo = bool(table.spec.get("params", {}).get(canon(f"pressure_{r['c']}"), {}).get("seco_no_minimo"))
        if r["crown"] > 3:
            t, note = (table.target(cold, -1) if cold else (None, ""))
            if note != "limite":  # no mínimo que o jogo aceita não há para onde baixar
                tips.append({"c": r["c"], "param": f"pressure_{r['c']}", "clicks": -1, "target": t, "note": note,
                             "txt": f"Pneu {name}: o centro está {r['crown']:.0f} °C mais quente do que as bordas, sinal de pressão a mais. Baixa a pressão a frio 1 clique."})
        elif r["crown"] < -3 and not no_minimo:  # GT3 em seco: a pressão a frio fica no mínimo (ver ficheiro do carro)
            t, note = (table.target(cold, +1) if cold else (None, ""))
            tips.append({"c": r["c"], "param": f"pressure_{r['c']}", "clicks": 1, "target": t, "note": note,
                         "txt": f"Pneu {name}: o centro está {-r['crown']:.0f} °C mais frio do que as bordas, sinal de pressão a menos. Sobe a pressão a frio 1 clique."})
        if r["spread"] > 10:
            tips.append({"c": r["c"], "param": f"camber_{r['c']}", "clicks": 1,
                         "txt": f"Pneu {name}: o interior está {r['spread']:.0f} °C mais quente do que o exterior. A cambagem pode estar negativa demais para esta pista; experimenta 1 clique menos negativa (mudar os dois lados do eixo)."})
        elif r["spread"] < 0:
            tips.append({"c": r["c"], "param": f"camber_{r['c']}", "clicks": -1,
                         "txt": f"Pneu {name}: o exterior está mais quente do que o interior. O pneu trabalha na borda de fora: há margem para mais cambagem negativa."})
    fr = np.mean([r["avg"] for r in rows if r["c"] in ("lf", "rf")]) if any(r["c"] in ("lf", "rf") for r in rows) else math.nan
    rr = np.mean([r["avg"] for r in rows if r["c"] in ("lr", "rr")]) if any(r["c"] in ("lr", "rr") for r in rows) else math.nan
    return {"rows": rows, "tips": tips, "available": True, "front_avg": float(fr), "rear_avg": float(rr)}


def car_checks(params: dict[str, Param], table: SetupTable, diag: Diagnosis) -> list[dict]:
    """Verificações simples com base no manual: peso cruzado, simetria, asa vs velocidade, caixa."""
    out = []
    spec = table.spec
    t = spec.get("targets", {})
    cw = params.get("cross_weight")
    if cw and cw.value.is_number and "cross_weight_pct" in t and abs(cw.value.num - t["cross_weight_pct"]["value"]) > 0.3:
        out.append({"kind": "aviso", "txt": f"Peso cruzado em {cw.value.raw}: o manual recomenda 50,0% em circuitos para o carro curvar igual para os dois lados. Acerta-se com as alturas de cada roda.", "src": t["cross_weight_pct"]["src"]})
    for base in ("camber", "spring", "toe", "ride_height", "pressure", "bump_gap"):
        for a, b in (("lf", "rf"), ("lr", "rr")):
            pa, pb = params.get(f"{base}_{a}"), params.get(f"{base}_{b}")
            if pa and pb and pa.value.is_number and pb.value.is_number and pa.value.raw != pb.value.raw and base != "pressure":
                out.append({"kind": "aviso", "txt": f"{pa.label}: esquerda {pa.value.raw} e direita {pb.value.raw} são diferentes. Em circuito o normal é igual dos dois lados; confirma se é de propósito.", "src": "Manual p. 18 (convergência traseira: manter esquerda = direita)"})
    # O nível de apoio NÃO se decide pela tua velocidade máxima: com muita asa a velocidade baixa e a regra
    # do manual (p. 22) mandava pôr ainda mais asa. Decide-se pelo tipo de pista (setup_completo.PERFIS)
    # e pela velocidade de pilotos rápidos (arranque.referencia).
    gs = params.get("gear_stack")
    lim = diag.speed.get("limiter_s_per_lap") if diag else None
    if gs and lim is not None and math.isfinite(lim) and lim > 0.5:
        tgt, note = table.target(gs, +1)
        if tgt:
            out.append({"kind": "sugestao", "param": "gear_stack", "txt": f"Bates no limitador em última mudança {lim:.1f} s por volta. Passa a caixa de {gs.value.raw} para {tgt.text or tgt.raw} (mais longa).", "src": spec.get("params", {}).get("gear_stack", {}).get("src", "")})
    return out


def driver_tips(diag: Diagnosis) -> list[dict]:
    tips = []
    for s in diag.symptoms:
        if s.driver_share >= 0.5:
            c = diag.onde(s.corners)
            tips.append({"txt": f"{s.label} ({c}): acompanha a tua condução de volta para volta. Parece que {s.driver_cause}. Corrige isto primeiro; só depois vale a pena mexer no setup.",
                         "share": s.driver_share, "corr": s.corr})
    b = diag.braking
    if math.isfinite(b.get("peak_median", math.nan)) and b["peak_median"] < 0.7 and (not math.isfinite(b.get("abs_median", math.nan)) or b["abs_median"] < 0.1):
        tips.append({"txt": f"Usas em média {b['peak_median'] * 100:.0f}% do pedal no pico da travagem e o ABS quase não entra. Ou travas pouco ou o pedal não chega a 100% na calibração. Se o pedal estiver bem calibrado, a relação do pedal (Brake pedal ratio) mais alta pede menos força para a mesma travagem (manual p. 14).",
                     "share": 1.0})
    if b.get("abs_heavy"):
        tips.append({"txt": f"Nestas curvas: {diag.onde(b['abs_heavy'])}, o ABS trabalha em mais de metade da travagem. Alivia um pouco o pedal no fim da travagem: o ABS sempre ativo alonga a travagem e tira capacidade de virar.", "share": 0.7})
    return tips


# ---------------------------------------------------------------------------
# Testes (antes / depois)
# ---------------------------------------------------------------------------


def _lap_stats(laps):
    """Tempo típico (mediana) das mesmas voltas que o diagnóstico usa."""
    ts = sorted(l.lap_time for l in voltas_usadas(laps))
    if len(ts) < 2 or len(quentes(laps)) < 2:  # só com os pneus frios não se compara
        return None
    arr = np.array(ts)
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - np.median(arr)))) * 1.4826
    return {"n": len(arr), "best": float(arr.min()), "med": med, "se": 1.25 * max(mad, 0.05) / math.sqrt(len(arr))}


def _zona(da, db, ph, cl):
    """(diferença, incerteza) do equilíbrio numa zona, curva a curva, ou None. Só curvas medidas nos dois stints."""
    difs, var = [], 0.0
    for ca in da.corners:
        if ca["cls"] != cl:
            continue
        cb = next((c for c in db.corners if abs(c["apex_m"] - ca["apex_m"]) < 60), None)
        if cb is None:
            continue
        a = [p.resid[ph] for p in da.passes if p.corner == ca["n"] and math.isfinite(p.resid.get(ph, math.nan))]
        b = [p.resid[ph] for p in db.passes if p.corner == cb["n"] and math.isfinite(p.resid.get(ph, math.nan))]
        if len(a) < 3 or len(b) < 3:
            continue
        difs.append(float(np.median(b) - np.median(a)))
        for x in (a, b):
            x = np.array(x)
            var += (1.4826 * float(np.median(np.abs(x - np.median(x)))) * 1.25) ** 2 / len(x)
    return (float(np.mean(difs)), math.sqrt(var) / len(difs)) if difs else None


SEM_PROVA_S = 0.5  # com uma dúvida maior do que isto o teste ainda não diz nada, nem que a mudança não fez efeito


def evaluate(before: dict, after: dict) -> dict:
    """before/after: {'params', 'laps', 'diag'}. Compara dois stints seguidos no mesmo carro e pista."""
    changes = diff(before["params"], after["params"])
    a, b = _lap_stats(before["laps"]), _lap_stats(after["laps"])
    res = {"changes": changes, "before": a, "after": b, "verdict": "inconclusivo", "why": ""}
    if not changes:
        res["why"] = "O setup não mudou."
        return res
    if a is None or b is None:
        res["why"] = "Ainda não há voltas limpas dos dois lados, com os pneus quentes, para comparar."
        res["poucos"] = True
        return res
    d = b["med"] - a["med"]
    gl = a["n"] + b["n"] - 2
    noise = max(0.05, (t975(gl) if gl < 14 else 2.0) * math.hypot(a["se"], b["se"]))  # com poucas voltas só uma diferença grande conta
    res["poucos"] = noise > SEM_PROVA_S
    res["delta"] = d
    res["noise"] = noise
    # comportamento: zonas que eram sintoma
    beh = []
    da, db = before.get("diag"), after.get("diag")
    if da and db:
        for s in da.symptoms:
            v0 = da.balance.get((s.phase, s.cls), math.nan)
            v1 = db.balance.get((s.phase, s.cls), math.nan)
            z = _zona(da, db, s.phase, s.cls)
            if math.isfinite(v0) and z is not None:
                dif, se = z
                v1 = v0 + dif  # nas mesmas curvas: a mediana da zona muda se mudarem as curvas apanhadas
                certo = abs(dif) > max(0.2, 2 * se)  # tem de passar a variação normal das passagens
                better = certo and abs(v1) < abs(v0)
                worse = certo and abs(v1) > abs(v0)
                beh.append({"label": s.label, "before": v0, "after": v1, "better": better, "worse": worse})
    res["behaviour"] = beh
    if len(changes) > 1:
        res["why"] = f"Mudaram {len(changes)} valores juntos: o resultado vale para o conjunto, não para cada um."
    if d < -noise:
        res["verdict"] = "melhorou"
    elif d > noise:
        res["verdict"] = "piorou"
    else:
        nb = sum(x["better"] for x in beh) - sum(x["worse"] for x in beh)
        if nb > 0:
            res["verdict"] = "igual no tempo, melhor no comportamento"
        elif nb < 0 and d >= 0:
            res["verdict"] = "igual no tempo, pior no comportamento"
        # tempo igual ou melhor e carro sem pioria clara: não há razão para voltar atrás
    if res["verdict"] in ("piorou", "igual no tempo, pior no comportamento"):
        res["revert"] = [(pid, old) for pid, old, new in changes]
    return res


def _sentido(changes, table: SetupTable) -> int:
    """+1 se as mudanças prendem a traseira, -1 se soltam a traseira para a frente virar mais, 0 se não se sabe."""
    total = 0.0
    for pid, a, b in changes:
        va, vb = (parse_value(x).num if x else None for x in (a, b))
        if va is None or vb is None or va == vb:
            continue
        for r in R:
            if pid not in [f"{r.base}_{l}" if l else r.base for l in r.locs]:
                continue
            if _click_sign(r, table.spec, r.base, pid) == (1 if vb > va else -1):
                total += sum(r.eff.values()) * PROFILE[r.profile]["media"]
                break
    return int(np.sign(total)) if abs(total) > 0.1 else 0


def insistencia(history: list, table: SetupTable) -> tuple[int, int]:
    """(quantos testes seguidos, sentido) a puxar para o mesmo lado sem efeito que se consiga medir."""
    n, lado = 0, 0
    for ev in reversed(history or []):
        if ev.get("poucos") and ev["verdict"] == "inconclusivo":
            continue  # não chegou a ser testado
        s = _sentido(ev["changes"], table)
        if not s or (lado and s != lado) or ev["verdict"] != "inconclusivo":
            break
        n, lado = n + 1, s
    return n, lado


MAX_INSISTE = 2


def _amort_medidos(sugg: list, amort: dict | None) -> list:
    """Com os amortecedores medidos nas voltas (amortecedores.estado), só fica a mudança que a medida pede:
    senão a app dizia "estão bem" num ecrã e "mexe na compressão" no outro."""
    if not amort or not amort.get("linhas"):
        return sugg
    pede = {(m["pid"], m["para"]) for m in amort.get("mudar") or []}
    return [s for s in sugg if s.remedy.base not in ULTIMOS
            or any(tgt is not None and (p.pid, tgt.raw) in pede for p, tgt, _, _ in s.changes)]


def advise(diag: Diagnosis, params: dict[str, Param], table: SetupTable, history: list | None = None, arranque: list | None = None,
           amort: dict | None = None, pedido: bool = False) -> dict:
    """pedido: foi o piloto que disse o que lhe dá trabalho (conforto.dirige), por isso não se pára por falta de efeito no tempo."""
    from .arranque import sem_choque

    tested = set()
    for h in history or []:
        for pid, _, _ in h.get("changes", []):
            head, _, tail = pid.rpartition("_")
            tested.add(head if head and tail in ("lf", "rf", "lr", "rr", "f", "r") else pid)
    sugg = _amort_medidos(sem_choque(rank_remedies(diag, params, table, tested), arranque or []), amort)
    if not diag.symptoms and not diag.fugas and not _extras_need(diag):
        sugg = []  # sem nada provado nas voltas não se mexe
    if diag.fugas:  # nada que solte a traseira, em fase nenhuma, enquanto ela foge
        sugg = [s for s in sugg if min(s.remedy.eff.values()) >= 0]
        if float(np.median([f["kmh"] for f in diag.fugas])) > 130:  # a esta velocidade é sobretudo falta de apoio atrás
            for s in sugg:
                s.score *= 2.0 if s.remedy.profile == "aero" else 1.0
            sugg.sort(key=lambda s: (s.remedy.base in ULTIMOS, -s.score))
    n, lado = insistencia(history, table)
    parado = None
    if not pedido and not diag.fugas and n >= MAX_INSISTE and sugg and np.sign(sum(sugg[0].remedy.eff.values())) == lado:
        # Mais do mesmo só arrisca o outro extremo: pára e diz porquê.
        parado, sugg = {"n": n, "lado": lado}, []
    juntas = combine(diag, sugg)
    return {
        "main": sugg[0] if sugg else None,
        "together": juntas[1:],
        "parado": parado,
        "alternatives": [s for s in sugg[1:] if s not in juntas][:3],
        "driver": driver_tips(diag),
        "tyres": tyre_report(params, table),
        "checks": car_checks(params, table, diag),
    }
