"""Desenho do carro visto de cima, com as peças que se afinam na garagem.

Serve para qualquer carro: há uma carroçaria fechada e uma de monolugar, e as peças são
as mesmas. Azul é sempre o eixo da frente e laranja o de trás, em toda a app.
"""

from __future__ import annotations

import re

MONOLUGAR = re.compile(r"formula|f[1234]\b|\bfr ?[23]|dallara (ir|dw|f3|p217 f)|indy|\bir-?(05|18|01)\b|skip barber|usf|"
                       r"\bff1600|vee|w1[23]|mclaren mp4|williams|lotus (49|79)|sprint car|midget|silver crown", re.I)


def monolugar(carro: str) -> bool:
    return bool(MONOLUGAR.search(carro or ""))


def _espelha(pontos: list, fecha=True) -> str:
    """Contorno simétrico em relação a x=200. pontos: [(x, y)] do nariz à traseira, lado direito, em grupos C de 3."""
    ini, resto = pontos[0], pontos[1:]
    d = f"M{ini[0]} {ini[1]}"
    for i in range(0, len(resto), 3):
        d += " C" + " ".join(f"{x} {y}" for x, y in resto[i:i + 3])
    esq = [(400 - x, y) for x, y in reversed(pontos)][1 if pontos[-1][0] == 200 else 0:]
    if pontos[-1][0] != 200:
        d += f" L{esq[0][0]} {esq[0][1]}"
        esq = esq[1:]
    for i in range(0, len(esq), 3):
        d += " C" + " ".join(f"{x} {y}" for x, y in esq[i:i + 3])
    return d + ("Z" if fecha else "")


CORPO_GT = _espelha([(200, 42), (244, 42), (290, 45), (314, 62), (334, 78), (346, 112), (348, 160), (350, 214), (346, 250), (334, 286),
                     (326, 312), (325, 360), (326, 404), (328, 444), (346, 474), (356, 512), (360, 560), (360, 640), (352, 690), (346, 718),
                     (316, 730), (262, 732), (240, 733), (220, 733), (200, 733)])
VIDRO = _espelha([(200, 268), (232, 268), (262, 276), (278, 292), (276, 312), (272, 332), (266, 350), (246, 342), (222, 339), (200, 339)])
TEJADILHO = _espelha([(200, 339), (222, 339), (246, 342), (266, 350), (270, 384), (268, 420), (260, 446), (240, 452), (220, 454), (200, 454)])
VIDRO_TRAS = _espelha([(200, 454), (220, 454), (240, 452), (260, 446), (262, 478), (256, 506), (246, 528), (232, 534), (214, 536), (200, 536)])
CORPO_MONO = _espelha([(200, 40), (212, 42), (216, 80), (220, 130), (226, 200), (232, 260), (240, 310), (262, 330), (288, 360), (290, 410),
                       (290, 470), (262, 540), (236, 590), (226, 640), (222, 690), (216, 716), (212, 720), (204, 722), (200, 722)])

RODAS = {"lf": (87, 176), "rf": (313, 176), "lr": (81, 596), "rr": (319, 596)}


def _molas(c):
    x, y = RODAS[c]
    s = 1 if x < 200 else -1
    x0, y0 = x + s * 47, y - 34
    pts = " ".join(f"{x0 + s * (i * 5)},{y0 + (9 if i % 2 else -9)}" for i in range(9))
    return f"<polyline points='{pts}'/>"


def _amort(c):
    x, y = RODAS[c]
    s = 1 if x < 200 else -1
    x0, y0 = x + s * 44, y + 32
    a, b = sorted((x0 + s * 22, x0 + s * 48))
    return f"<path d='M{x0} {y0}H{x0 + s * 24}'/><rect x='{a}' y='{y0 - 8}' width='{b - a}' height='16' rx='4'/>"


def _roda(c):
    x, y = RODAS[c]
    return f"<rect x='{x - 25}' y='{y - 53}' width='50' height='106' rx='13'/>"


def _disco(c):
    x, y = RODAS[c]
    s = 1 if x < 200 else -1
    return f"<rect x='{x + s * 33 - 4}' y='{y - 27}' width='8' height='54' rx='4'/>"


def _pecas() -> dict:
    p = {}
    for c in RODAS:
        p[f"roda_{c}"], p[f"disco_{c}"], p[f"mola_{c}"], p[f"amort_{c}"] = _roda(c), _disco(c), _molas(c), _amort(c)
    p["barra_f"] = "<path d='M126 176V240H274V176'/>"
    p["barra_r"] = "<path d='M122 596V536H278V596'/>"
    p["asa"] = "<path d='M168 700V752M232 700V752'/><rect x='46' y='744' width='308' height='32' rx='4'/><path d='M46 734V786M354 734V786'/>"
    p["piso_f"] = "<path d='M70 78C84 40 130 26 200 26S316 40 330 78'/>"
    p["piso_r"] = "<path d='M100 712H300M130 696V726M160 696V726M240 696V726M270 696V726'/>"
    p["diferencial"] = "<path d='M108 596H292'/><rect x='172' y='572' width='56' height='48' rx='10'/>"
    p["caixa"] = "<rect x='180' y='628' width='40' height='56' rx='8'/><path d='M186 642H214M186 656H214M186 670H214'/>"
    p["volante"] = "<circle cx='168' cy='384' r='22'/><path d='M147 380H189M168 384V405'/>"
    p["deposito"] = "<rect x='152' y='470' width='96' height='44' rx='9'/>"
    return p


PECAS = _pecas()
ONDE_PINO = {"asa": (308, 759), "barra_f": (200, 240), "barra_r": (200, 536), "piso_f": (200, 27), "piso_r": (200, 711),
             "diferencial": (200, 596), "caixa": (200, 656), "volante": (168, 384), "deposito": (200, 492),
             "roda_rf": (313, 160), "roda_rr": (319, 580), "disco_rf": (280, 176), "disco_rr": (286, 596),
             "mola_rf": (246, 142), "mola_rr": (252, 562), "amort_rf": (240, 208), "amort_rr": (246, 628)}


def pecas_de(pid: str) -> list[str]:
    """Peças do desenho que um parâmetro mexe: 'spring_lf' -> ['mola_lf']."""
    base, _, loc = pid.rpartition("_")
    if loc not in ("lf", "rf", "lr", "rr", "f", "r") or not base:
        base, loc = pid, ""
    lados = {"f": ("lf", "rf"), "r": ("lr", "rr")}.get(loc, (loc,) if loc else ())
    if base in ("pressure", "camber", "toe", "toe_front"):
        return [f"roda_{c}" for c in (lados or RODAS)]
    if base in ("spring", "bump_gap"):
        return [f"mola_{c}" for c in lados]
    if base in ("lsc", "hsc", "lsr", "hsr"):
        return [f"amort_{c}" for c in (lados or RODAS)]
    if base == "arb":
        return [f"barra_{loc}"] if loc in ("f", "r") else ["barra_f", "barra_r"]
    if base == "ride_height":
        return ["piso_" + ("f" if loc in ("lf", "rf") else "r")]
    if base == "tyre_type":
        return [f"roda_{c}" for c in RODAS]
    if base in ("bias", "pads", "pedal_ratio"):
        return [f"disco_{c}" for c in RODAS]
    return {"wing": ["asa"], "diff_preload": ["diferencial"], "diff_faces": ["diferencial"], "gear_stack": ["caixa"],
            "abs": ["volante"], "tc": ["volante"], "fuel": ["deposito"]}.get(base, [])


def eixo(peca: str) -> str:
    fim = peca.rpartition("_")[2]
    return "f" if fim in ("f", "lf", "rf") else "r" if fim in ("r", "lr", "rr") or peca in ("asa", "diferencial", "caixa") else "n"


def desenha(carro: str = "", acesas: dict | None = None, titulo: str = "Carro visto de cima", asa: bool = True) -> str:
    """acesas: {número do pino: [peças]}. Sem peças acesas o desenho fica todo apagado."""
    acesas = acesas or {}
    mono = monolugar(carro)
    ligadas = {p for ps in acesas.values() for p in ps}
    h = [f"<svg viewBox='20 8 360 786' class='carro' role='img' aria-label='{titulo}'>"
         "<defs><linearGradient id='lata' x2='1'><stop stop-color='#1f5563'/><stop offset='.5' stop-color='#387b8b'/><stop offset='1' stop-color='#1f5563'/></linearGradient></defs>"]
    vol = (32, -6) if mono else (0, 0)  # no monolugar o piloto vai ao centro
    g = lambda p: f"<g{f' transform=\'translate{vol}\'' if mono and p == 'volante' else ''} class='peca {eixo(p)}{' on' if p in ligadas else ''}' data-peca='{p}'>{PECAS[p]}</g>"  # noqa: E731
    if mono:
        h.append(f"<path class='corpo' d='{CORPO_MONO}'/><path class='corpo' d='M84 52C130 40 270 40 316 52V84C270 74 130 74 84 84Z'/>"
                 "<ellipse class='vidro' cx='200' cy='372' rx='26' ry='46'/>")
    else:
        h.append(f"<path class='corpo' d='{CORPO_GT}'/><path class='corpo esp' d='M76 312l-32 -9q-6 10 2 19l30 6zM324 312l32 -9q6 10 -2 19l-30 6z'/>"
                 f"<path class='vidro' d='{VIDRO}'/><path class='teto' d='{TEJADILHO}'/><path class='vidro' d='{VIDRO_TRAS}'/>"
                 "<path class='luz' d='M86 78Q100 58 130 56L122 76Q100 80 90 98ZM314 78Q300 58 270 56L278 76Q300 80 310 98Z'/>"
                 "<path class='luz t' d='M66 700L112 716V724L74 716ZM334 700L288 716V724L326 716Z'/>"
                 "<path class='risco' d='M150 62C140 130 134 200 126 268M250 62C260 130 266 200 274 268M164 98H236M168 108H232M172 118H228M76 330V430M324 330V430'/>")
    h += [g(f"roda_{c}") for c in RODAS]
    ordem = [p for p in PECAS if not p.startswith("roda_") and (asa or p != "asa")]
    h += [g(p) for p in sorted(ordem, key=lambda p: p in ligadas)]
    usados: dict = {}
    for n, ps in acesas.items():
        p = next((x for x in ps if x in ONDE_PINO), None)
        if p is None:
            continue
        x, y = ONDE_PINO[p]
        if p == "volante":
            x, y = x + vol[0], y + vol[1]
        k = usados[p] = usados.get(p, -1) + 1
        y += k * 38
        h.append(f"<g class='pino {eixo(p)}' data-n='{n}'><circle cx='{x}' cy='{y}' r='17'/><text x='{x}' y='{y + 6.5}' text-anchor='middle'>{n}</text></g>")
    h.append("</svg>")
    return "".join(h)


# Carro pequeno, para os sintomas (nariz para cima, centrado em 0,0).
_MINI = ("<rect x='-15' y='-24' width='6' height='13' rx='2' class='p'/><rect x='9' y='-24' width='6' height='13' rx='2' class='p'/>"
         "<rect x='-15' y='12' width='6' height='13' rx='2' class='p'/><rect x='9' y='12' width='6' height='13' rx='2' class='p'/>"
         "<path d='M-11 -26Q0 -36 11 -26L12 28H-12Z' class='c'/><path d='M-8 -8Q0 -13 8 -8L7 10H-7Z' class='v'/><rect x='-14' y='29' width='28' height='4' rx='1' class='c'/>")


def sintoma(tipo: str) -> str:
    """Desenho de uma curva com o carro a sair de frente, a fugir de traseira, a patinar ou a saltar no corretor."""
    pista = "<path class='asf' d='M36 118V92A56 56 0 0 1 92 36H150'/>"
    ideal = "<path class='ideal' d='M36 118V92A56 56 0 0 1 92 36H150'/>"
    if tipo == "frente":
        c, extra = "translate(46 58) rotate(12)", "<path class='mov f' d='M50 32C52 22 55 14 60 7'/>"
    elif tipo == "traseira":
        c, extra = "translate(60 56) rotate(82)", "<path class='mov r' d='M26 58C22 50 22 40 26 30'/>"
    elif tipo == "tracao":
        c = "translate(108 38) rotate(90)"
        extra = "<path class='mov r' d='M72 24q-8 4 -14 0t-14 0M72 52q-8 4 -14 0t-14 0'/>"
    elif tipo == "corretor":
        c, extra = "translate(52 66) rotate(32)", "<path class='corr' d='M66 100V94A28 28 0 0 1 94 66H150'/>"
    else:
        c, extra = "translate(50 62) rotate(38)", ""
    return f"<svg viewBox='0 0 160 120' class='sint' aria-hidden='true'>{pista}{ideal}{extra}<g transform='{c}'>{_MINI}</g></svg>"
