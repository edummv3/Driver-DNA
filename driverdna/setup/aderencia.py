"""Aderência usada a meio de cada curva: onde ainda há margem, e se a margem é da condução ou do setup.

O jogo não diz quanto agarra o pneu. O que se mede é a força que o carro fez em cada curva (LatAccel e
LongAccel, que no iRacing já trazem a gravidade: numa curva inclinada só contam o que o pneu fez) e
compara-se com o máximo que este carro já mostrou, com este setup, nas outras curvas:

    limite = c0 x carga (VertAccel) + c1 x velocidade²      (pneu + apoio aerodinâmico)

A carga vem medida, por isso a inclinação da pista, as lombas e as compressões entram na conta. Foi por
as ignorar que o programa do vídeo que deu a ideia se enganou.

100% é portanto o melhor que o piloto já tirou do carro, não o limite absoluto do pneu. E pouca aderência
usada não prova que a culpa é do piloto: um carro que foge de frente também a impede. Por isso cada curva
é cruzada com o equilíbrio medido no diagnóstico, e onde os dados não chegam a resposta é 'não sei'.

Só se olha para o meio da curva: a sair quem limita é o motor e o eixo de trás, e a entrar o carro ainda
está a rodar, por isso aí menos força não quer dizer margem.
"""

from __future__ import annotations

import math

import numpy as np

from .diagnose import THR, voltas_usadas

MARGEM = 0.90  # abaixo disto há margem: 10% de aderência são uns 5% de velocidade, acima do ruído entre voltas
MIN_PASSAGENS = 3
MIN_CURVAS = 4  # com menos não se separa o pneu do apoio aerodinâmico
QUANTIL = 0.8  # a linha do limite passa pelas melhores curvas, sem ir atrás de uma só que saia fora
PERTO_MS = 35 / 3.6  # para lá das velocidades das outras curvas, o limite só se estende até aqui
JANELA_S = 0.4


def _passagem(d: dict, apex: float) -> dict | None:
    """Força, velocidade e carga no meio da curva: o melhor bocado de 0,4 s à volta do ápex."""
    t, k = d["t"], int(np.argmin(np.abs(d["dist"] - apex)))
    i, j = np.searchsorted(t, [t[k] - 0.6, t[k] + 0.6])
    n = max(3, int(round(JANELA_S / max(float(np.median(np.diff(t[i:j]))), 1e-3)))) if j - i > 3 else 0
    if not n or j - i < n:
        return None
    media = lambda x: np.convolve(x[i:j], np.ones(n) / n, mode="valid")  # noqa: E731
    lat, lon, vert = media(d["lat_acc"]), media(d["long_acc"]), media(d["vert_acc"])
    a = np.hypot(lat, lon)
    m = int(np.argmax(a / np.maximum(vert, 3.0)))
    return {"a": float(a[m]), "v2": float(media(d["speed"] ** 2)[m]), "carga": float(vert[m]),
            "fundo": bool(np.mean(d["throttle"][i:j]) > 0.95)}


def _limite(pontos: np.ndarray) -> tuple[float, float]:
    """(c0, c1) da linha por cima dos pontos (a, v², carga), um por curva: regressão de quantil, com o apoio nunca negativo."""
    a, v2, g = pontos.T
    cand = [(float(np.quantile(a / g, QUANTIL)), 0.0)]
    for i in range(len(a)):
        for j in range(i):
            det = g[i] * v2[j] - g[j] * v2[i]
            if abs(det) > 1e-6 * v2.max() * g.max():
                c0, c1 = (a[i] * v2[j] - a[j] * v2[i]) / det, (g[i] * a[j] - g[j] * a[i]) / det
                if c0 > 0 and c1 >= 0:
                    cand.append((float(c0), float(c1)))

    def custo(c):
        r = a - c[0] * g - c[1] * v2
        return float(np.sum(np.where(r > 0, QUANTIL * r, (QUANTIL - 1) * r)))

    return min(cand, key=custo)


def _equilibrio(c: dict, diag) -> tuple[str, bool, str]:
    """('frente' | 'traseira' | 'saida' | 'ok' | '', se a causa é a condução, explicação) nesta curva."""
    sint = [s for s in diag.symptoms if c["n"] in s.corners and s.phase != "saida"]
    if sint:
        s = sint[0]  # vêm por ordem de importância
        return ("frente" if s.kind == "US" else "traseira"), s.driver_share >= 0.5, s.driver_cause
    if not diag.steer.ok or not math.isfinite(c.get("meio", math.nan)):
        return "", False, ""
    fora = {}
    for ph in ("meio", "entrada", "saida"):
        v, osr = c.get(ph, math.nan), c.get("os_" + ph, math.nan)
        fora[ph] = "traseira" if osr >= THR["os_event_rate"] or v < -THR["resid"] else "frente" if v > THR["resid"] else ""
    return fora["meio"] or fora["entrada"] or ("saida" if fora["saida"] else "ok"), False, ""


def por_curva(laps, diag, molhado: bool = False) -> dict:
    """{'curvas': [{'n', 'usa', 'tipo', 'eq', 'causa', 'kmh'}], 'falta': texto}.

    tipo: 'conducao' (há margem e o carro deixa), 'setup' (há margem mas o carro não deixa), 'limite' (já no melhor
    que se viu neste carro), 'fundo' (a fundo, não precisa de mais) ou 'nao_sei' (com a razão em 'causa')."""
    nada = lambda t: {"curvas": [], "falta": t}  # noqa: E731
    if molhado:
        return nada("Com a pista molhada a aderência muda de curva para curva, por isso não dá para comparar.")
    laps = voltas_usadas(laps)
    # a versão anterior da app não gravava a carga; parado ou a andar a direito tem de dar a gravidade
    if not laps or any("vert_acc" not in l.data for l in laps) or not 8 < np.median(np.concatenate([l.data["vert_acc"] for l in laps])) < 13:
        return nada("Faltam voltas gravadas com a versão nova da app, que já lê o peso em cima dos pneus. Faz 8 voltas limpas.")
    por: dict = {}
    for p in diag.passes:
        x = _passagem(laps[p.lap].data, p.apex_dist)
        if x:
            por.setdefault(p.corner, []).append(x)
    fundo = {n for n, xs in por.items() if np.mean([x["fundo"] for x in xs]) >= 0.5}
    serve = {n: xs for n, xs in por.items() if n not in fundo and len(xs) >= MIN_PASSAGENS}
    if len(serve) < MIN_CURVAS:
        return nada("Nesta pista há poucas curvas em que se levante o pé, e assim não dá para saber o limite do carro.")
    # de cada curva, as melhores passagens: a força relativa à carga
    pts = {n: [float(np.quantile([x["a"] / x["carga"] for x in xs], 0.8)) * float(np.median([x["carga"] for x in xs])),
               float(np.median([x["v2"] for x in xs])), float(np.median([x["carga"] for x in xs]))] for n, xs in serve.items()}
    # O limite sem cada uma das curvas: uma só que agarre mais (outro piso, um corretor) não pode pôr margem nas outras.
    limites = {m: _limite(np.array([p for k, p in pts.items() if k != m])) for m in pts}
    curvas = []
    for c in diag.corners:
        n = c["n"]
        out = {"n": n, "kmh": c["apex_kmh"], "usa": None, "tipo": "nao_sei", "eq": "", "causa": ""}
        curvas.append(out)
        if n in fundo:
            out["tipo"] = "fundo"
            continue
        if n not in serve:
            out["causa"] = "poucas passagens"
            continue
        v = math.sqrt(pts[n][1])
        outras = [math.sqrt(p[1]) for m, p in pts.items() if m != n]
        if not min(outras) - PERTO_MS <= v <= max(outras) + PERTO_MS:
            out["causa"] = "não há outra curva a uma velocidade parecida"
            continue
        # a margem só conta se se vir na mesma tirando qualquer outra curva da conta
        out["usa"] = min(1.0, max(float(np.median([x["a"] / (c0 * x["carga"] + c1 * x["v2"]) for x in serve[n]]))
                                  for m, (c0, c1) in limites.items() if m != n))
        eq, conducao, causa = _equilibrio(c, diag)
        out["eq"] = eq
        if conducao:
            out.update(tipo="conducao", causa=causa)
        elif eq in ("frente", "traseira"):
            out["tipo"] = "setup"
        elif out["usa"] >= MARGEM:
            out["tipo"] = "limite"
        elif eq == "ok":
            out["tipo"] = "conducao"
        else:
            out["causa"] = "a traseira ou a frente falham só à saída" if eq == "saida" else "ainda não se mediu o equilíbrio do carro aí"
    return {"curvas": curvas, "falta": ""}
