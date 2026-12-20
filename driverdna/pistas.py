"""Nomes das curvas, por distância à meta (m), para os relatórios falarem todos da mesma curva.

Os dois relatórios numeram as curvas de maneira diferente (um pelas travagens, o outro
pela aceleração lateral). Com o nome, a curva é a mesma nos dois.
"""

from __future__ import annotations

# (parte do nome da pista, comprimento em m, [(início, fim, nome)])
PISTAS = [("Monza", 5751, [(850, 1200, "1.ª chicane"), (1250, 1550, "Curva Grande"), (2050, 2350, "Roggia"),
                           (2430, 2650, "Lesmo 1"), (2750, 2950, "Lesmo 2"), (3850, 4400, "Ascari"), (4950, 5500, "Parabólica")])]


def nome(pista: str, comprimento: float, m: float) -> str:
    for chave, c, curvas in PISTAS:
        if chave in (pista or "") and abs((comprimento or 0) - c) < 60:
            return next((n for a, b, n in curvas if a <= m <= b), "")
    return ""
