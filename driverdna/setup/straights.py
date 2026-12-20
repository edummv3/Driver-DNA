"""Velocidade em reta comparada com uma referência externa: os outros carros
da mesma classe na mesma sessão (posição de cada carro dada pelo SDK).

Porque isto importa: comparar o piloto só consigo próprio não apanha um setup
com arrasto a mais. Se todos chegam ao fim da reta 10 km/h mais depressa, a
app tem de o ver.

E tem de separar a causa:
- sais da curva à mesma velocidade dos outros e chegas ao fim da reta mais
  lento  -> é o carro (asa, rake, caixa no limitador);
- já sais da curva mais lento e a diferença mantém-se -> é a condução na
  saída da curva anterior.

Para ser justo, a velocidade de todos (incluindo a tua) é calculada da mesma
maneira: distância na volta ao longo do tempo. Passagens com outro carro
logo à frente (aspiração) ficam de fora.
"""

from __future__ import annotations

import math

import numpy as np

from ..storage import load_rivals

DRAFT_M = 120.0  # carro à frente a menos disto = em aspiração
ON_TRACK = 3


def _smooth(x, n):
    if len(x) < n or n <= 1:
        return x
    return np.convolve(x, np.ones(n) / n, mode="same")


def find_straights(lap, min_len=300.0, min_s=3.0):
    """Zonas de acelerador a fundo (inclui curvas feitas a fundo): (início, fim) em metros na volta.
    O início é a verdadeira saída da última curva onde levantaste o pé ou travaste."""
    d, t, thr = lap.data["dist"], lap.data["t"], lap.data["throttle"]
    full = thr > 0.95
    # tapar falhas curtas (menos de 0,25 s), p.ex. um pequeno levantar de pé
    n = len(d)
    i = 0
    while i < n:
        if full[i]:
            i += 1
            continue
        j = i
        while j < n and not full[j]:
            j += 1
        if i > 0 and j < n and t[j] - t[i] < 0.25:
            full[i:j] = True
        i = j
    out, i = [], 0
    while i < n:
        if not full[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and full[j + 1]:
            j += 1
        out.append((float(d[i]), float(d[j]), float(t[j] - t[i])))
        i = j + 1
    L = float(lap.meta.get("track_length") or d[-1])
    # reta que atravessa a meta: junta o fim da volta ao início
    if len(out) >= 2 and out[0][0] < 40 and out[-1][1] > L - 40:
        a, _, ta = out.pop()
        _, b, tb = out.pop(0)
        out.append((a, b + L, ta + tb))
    return [(a, b) for a, b, dt in out if b - a >= min_len and dt >= min_s]


def _speed_from_dist(t, dist, L):
    """Velocidade (m/s) e distância contínua (sem voltar a zero na meta)."""
    dd = np.diff(dist)
    dd = np.where(dd < -L / 2, dd + L, dd)
    D = dist[0] + np.concatenate([[0.0], np.cumsum(dd)])
    v = np.gradient(_smooth(D, 3)) / np.maximum(np.gradient(t), 1e-3)
    return _smooth(v, 5), D


def _metrics(t, D, v, straights, L):
    """Para cada reta e cada volta coberta: (velocidade à saída da curva, máxima até ao fim, instante e local da máxima)."""
    res = [[] for _ in straights]
    if len(D) < 5:
        return res
    k0, k1 = int(D[0] // L) - 1, int(D[-1] // L) + 1
    for si, (a, b) in enumerate(straights):
        for k in range(k0, k1 + 1):
            aa, bb = a + k * L, b + k * L
            if aa < D[0] or bb + 30 > D[-1]:
                continue  # reta não coberta por inteiro
            m_exit = (D >= aa - 20) & (D <= aa + 60)  # saída da curva: velocidade mínima no início da zona a fundo
            m_end = (D >= aa) & (D <= bb + 30)
            if m_exit.sum() < 2 or m_end.sum() < 3:
                continue
            i = np.where(m_end)[0][np.argmax(v[m_end])]
            res[si].append((float(np.min(v[m_exit])), float(v[i]), float(t[i]), float(D[i] % L)))
    return res


def _pieces(t, dist, L, max_gap=1.0):
    """Pedaços contínuos no tempo."""
    cuts = np.where(np.diff(t) > max_gap)[0] + 1
    return [seg for seg in np.split(np.arange(len(t)), cuts) if len(seg) >= 20]


def compare(laps, length: float, my_car: str) -> dict:
    """laps: voltas válidas do stint. Devolve a comparação por reta ou {'available': False}."""
    if not laps or not length:
        return {"available": False, "why": "sem comprimento da pista"}
    ref_lap = min(laps, key=lambda l: l.lap_time)
    straights = find_straights(ref_lap)
    if not straights:
        return {"available": False, "why": "não encontrei retas a fundo"}
    # todas as amostras dos outros carros deste stint
    chunks, drivers = [], {}
    for l in laps:
        r = load_rivals(l)
        if r is not None and len(r):
            chunks.append(r)
            drivers.update(l.meta.get("rivals", {}))
    if not chunks:
        return {"available": False, "why": "sem outros carros gravados (sessão sozinho ou gravação antiga)",
                "straights": len(straights)}
    R = np.vstack(chunks)
    R = R[np.argsort(R[:, 0], kind="stable")]
    times = R[:, 0]

    def ahead_gap(t0, d0, exclude=None):
        """Menor distância a um carro à frente no instante t0."""
        i0, i1 = np.searchsorted(times, [t0 - 0.06, t0 + 0.06])
        best = math.inf
        for row in R[i0:i1]:
            if exclude is not None and int(row[1]) == exclude:
                continue
            g = (row[2] - d0) % length
            if 0 < g < best:
                best = g
        return best

    # os meus valores, com o mesmo método (voltas seguidas juntas, para apanhar a reta da meta)
    ls = sorted(laps, key=lambda l: float(l.data["t"][0]))
    mt = np.concatenate([l.data["t"] for l in ls])
    md = np.concatenate([l.data["dist"] for l in ls])
    mine = [[] for _ in straights]
    for seg in _pieces(mt, md, length):
        v, D = _speed_from_dist(mt[seg], md[seg], length)
        for k, ms in enumerate(_metrics(mt[seg], D, v, straights, length)):
            for m in ms:
                if ahead_gap(m[2], m[3]) >= DRAFT_M:
                    mine[k].append(m)
    # os outros, carro a carro
    rivals = {}
    for ci in np.unique(R[:, 1]).astype(int):
        rows = R[(R[:, 1] == ci) & (R[:, 3] == ON_TRACK)]
        if len(rows) < 50:
            continue
        info = drivers.get(str(ci), {})
        t, d = rows[:, 0], rows[:, 2]
        vals = [[] for _ in straights]
        for seg in _pieces(t, d, length):
            v, D = _speed_from_dist(t[seg], d[seg], length)
            for k, ms in enumerate(_metrics(t[seg], D, v, straights, length)):
                for m in ms:
                    if ahead_gap(m[2], m[3], exclude=ci) >= DRAFT_M:
                        vals[k].append(m)
        rivals[ci] = {"car": info.get("car", "?"), "vals": vals}
    same_car = {ci: r for ci, r in rivals.items() if r["car"] == my_car}
    pool, pool_kind = (same_car, "mesmo carro") if len(same_car) >= 2 else (rivals, "mesma classe")
    out = []
    for k, (a, b) in enumerate(straights):
        my = mine[k]
        if len(my) < 2:
            continue
        my_exit = float(np.median([m[0] for m in my])) * 3.6
        my_end = float(np.median([m[1] for m in my])) * 3.6
        # referência: a mediana dos 5 carros mais rápidos no fim da reta (cada um pela sua melhor passagem típica)
        per = []
        for r in pool.values():
            vs = r["vals"][k]
            if len(vs) >= 2:
                ends = sorted(m[1] for m in vs)[-max(1, len(vs) // 2):]  # metade mais rápida de cada carro
                exits = [m[0] for m in vs]
                per.append((float(np.median(ends)) * 3.6, float(np.median(exits)) * 3.6))
        if len(per) < 2:
            continue
        per.sort(key=lambda x: -x[0])
        top = per[:5]
        ref_end = float(np.median([p[0] for p in top]))
        ref_exit = float(np.median([p[1] for p in top]))
        gap_end, gap_exit = my_end - ref_end, my_exit - ref_exit
        gain_gap = gap_end - gap_exit  # quanto perdes AO LONGO da reta
        if gap_end > -3:
            verdict, cause = "igual ou melhor", ""
        elif gain_gap < -3 and gap_exit > -3:
            verdict, cause = "perdes na reta", "carro"
        elif gap_exit < -3 and gain_gap > -3:
            verdict, cause = "perdes à saída da curva", "condução"
        else:
            verdict, cause = "perdes à saída e na reta", "carro e condução"
        out.append({"start_m": a, "end_m": b % length, "length_m": b - a, "my_exit": my_exit, "my_end": my_end,
                    "ref_exit": ref_exit, "ref_end": ref_end, "gap_exit": gap_exit, "gap_end": gap_end,
                    "gain_gap": gain_gap, "n_ref": len(top), "verdict": verdict, "cause": cause})
    if not out:
        return {"available": False, "why": "poucas passagens limpas (sem aspiração) dos outros carros", "straights": len(straights)}
    worst = min(out, key=lambda x: x["gain_gap"])
    return {"available": True, "rows": out, "pool": pool_kind, "n_cars": len(pool), "worst": worst}


def straight_advice(cmp: dict, params: dict, table, diag) -> list[dict]:
    """Traduz a perda de velocidade de ponta em verificações e sugestões."""
    if not cmp.get("available"):
        return []
    rows = cmp["rows"]
    car_loss = [r for r in rows if r["cause"] in ("carro", "carro e condução")]
    drv_loss = [r for r in rows if r["cause"] == "condução"]
    out = []
    if car_loss:
        w = min(car_loss, key=lambda r: r["gain_gap"])
        lim = diag.speed.get("limiter_s_per_lap") if diag else None
        txt = (f"Na reta que começa aos {w['start_m']:.0f} m sais da curva a {w['my_exit']:.0f} km/h "
               f"(os outros {w['ref_exit']:.0f}) mas chegas ao fim a {w['my_end']:.0f} km/h (os outros {w['ref_end']:.0f}). "
               f"Perdes {abs(w['gain_gap']):.0f} km/h ao longo da reta: é o carro, não a condução.")
        if lim is not None and math.isfinite(lim) and lim > 0.3:
            gs = params.get("gear_stack")
            tgt = table.target(gs, +1)[0] if gs else None
            txt += f" Bates no limitador {lim:.1f} s por volta: a caixa está curta" + (f"; passa de {gs.value.raw} para {tgt.text or tgt.raw}." if tgt else ".")
        else:
            wing = params.get("wing")
            txt += (" Não é a caixa (não bates no limitador). A causa provável é arrasto: asa ou rake a mais. "
                    "Experimenta asa −1 grau e, para manter o equilíbrio, frente +1,5 mm ou traseira −5 mm (texto da garagem do iRacing).")
            if wing is not None:
                txt += f" Asa atual: {wing.value.raw}."
        out.append({"kind": "sugestao", "txt": txt, "src": f"Referência: {cmp['n_cars']} carros ({cmp['pool']}) nesta sessão, sem passagens em aspiração."})
    for w in sorted(drv_loss, key=lambda r: r["gap_exit"])[:2]:
        corner, sym = _corner_before(w["start_m"], diag)
        base = (f"Na reta que começa aos {w['start_m']:.0f} m já sais da curva {abs(w['gap_exit']):.0f} km/h mais lento do que os outros "
                f"e a diferença mantém-se até ao fim. A perda está na curva antes da reta" + (f" (curva {corner})" if corner else "") + ", não na reta.")
        if sym is not None:
            base += (f" Nessa curva o carro tem {sym.label.lower()}, que não depende da tua condução: corrigir isso "
                     "(vê o Próximo passo) deve dar-te velocidade à saída.")
            kind = "sugestao"
        else:
            base += " O carro está equilibrado nessa curva, por isso é condução: trabalha a saída (abrir o acelerador mais cedo, usar a pista toda)."
            kind = "aviso"
        out.append({"kind": kind, "txt": base, "src": "Mesma referência de outros carros."})
    return out


def _corner_before(start_m, diag):
    """Curva que acaba onde começa a reta, e um sintoma do carro nessa curva (se houver)."""
    if diag is None or not diag.corners:
        return None, None
    cands = [c for c in diag.corners if math.isfinite(c.get("apex_m", math.nan)) and 0 <= start_m - c["apex_m"] < 400]
    if not cands:
        return None, None
    c = max(cands, key=lambda c: c["apex_m"])
    for s in diag.symptoms:
        if c["n"] in s.corners and s.driver_share < 0.5:
            return c["n"], s
    return c["n"], None
