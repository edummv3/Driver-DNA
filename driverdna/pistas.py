"""Nomes das curvas, por distância à meta (m), para os relatórios falarem todos da mesma curva.

Os dois relatórios numeram as curvas de maneira diferente (um pelas travagens, o outro
pela aceleração lateral). Com o nome, a curva é a mesma nos dois.
"""

from __future__ import annotations

import re

# (parte do nome da pista, comprimento em m, [(início, fim, nome)])
PISTAS = [("Monza", 5751, [(850, 1200, "1.ª chicane"), (1250, 1550, "Curva Grande"), (2050, 2350, "Roggia"),
                           (2430, 2650, "Lesmo 1"), (2750, 2950, "Lesmo 2"), (3850, 4400, "Ascari"), (4950, 5500, "Parabólica")])]


def nome(pista: str, comprimento: float, m: float) -> str:
    for chave, c, curvas in PISTAS:
        if chave in (pista or "") and abs((comprimento or 0) - c) < 60:
            return next((n for a, b, n in curvas if a <= m <= b), "")
    return ""


# Pistas mais conhecidas por outro nome do que pelo oficial.
CONHECIDA = {"carlos pace": "Interlagos", "dino ferrari": "Imola", "of the americas": "Americas (COTA)", "laguna seca": "Laguna Seca", "24 heures": "Le Mans",
             "nürburgring combined": "Nürburgring", "algarve": "Algarve"}
# Palavras que só alongam o nome: "Autodromo Nazionale Monza" -> "Monza"
SOBRA = re.compile(r"\b(aut[oó]dromo( (nazionale|internazionale|internacional))?|circuit(o)?( (de|des|of|park))?( the)?|"
                   r"international( (raceway|racing course|speedway|circuit|motor speedway))?|motorsports? park|(motor )?speedway|raceway|racing course)\b", re.I)


def curto(pista: str) -> tuple[str, str]:
    """(nome curto, traçado) de qualquer pista, para títulos."""
    nome_, _, tracado = (pista or "").partition(" - ")
    c = next((v for k, v in CONHECIDA.items() if k in nome_.lower()), "")
    c = c or re.sub(r"\s+", " ", SOBRA.sub(" ", nome_)).strip(" -,")
    return (c if len(c) >= 3 else nome_.strip()), tracado.strip()
