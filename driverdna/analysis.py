"""Análise de uma sessão: deteta curvas, mede cada curva e cada volta, e diz
onde o piloto pode ganhar tempo no carro que está a conduzir.

A referência é sempre o próprio piloto, no mesmo carro e pista: a sua melhor
passagem em cada curva e a volta teórica (soma dos melhores troços).
Os limiares são heurísticos e provisórios; estão em LIMIARES para serem
afinados com dados reais.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from .storage import Lap

G = 9.81
WHEELS = ("fl", "fr", "rl", "rr")

# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------


def _dist(lap: Lap) -> np.ndarray:
    return np.maximum.accumulate(lap.data["dist"])


def _time_at(lap: Lap, d: float) -> float:
    return float(np.interp(d, _dist(lap), lap.data["t"]))


def _value_at(lap: Lap, name: str, d: float) -> float:
    return float(np.interp(d, _dist(lap), lap.data[name]))


def _clean(values):
    return np.array([v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))], dtype=float)


def _nanmedian(values) -> float:
    arr = _clean(values)
    return float(np.median(arr)) if len(arr) else math.nan


def _nanmean(values) -> float:
    arr = _clean(values)
    return float(arr.mean()) if len(arr) else math.nan


# ---------------------------------------------------------------------------
# Deteção de curvas
# ---------------------------------------------------------------------------

BRAKE_ON = 0.10
BRAKE_OFF = 0.05
MIN_BRAKE_S = 0.25
MIN_BRAKE_PEAK = 0.20  # abaixo disto é só um toque no pedal: não abre nem corta uma curva
MIN_SPEED_DROP = 2.5  # m/s
MATCH_TOL_M = 80.0


@dataclass
class Corner:
    b0: int  # início da travagem
    b1: int  # fim da travagem
    apex: int  # velocidade mínima
    exit: int  # acelerador a fundo (ou nova travagem)


def _runs(mask: np.ndarray):
    idx = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    return list(zip(idx[0::2], idx[1::2] - 1))


def detect_corners(lap: Lap) -> list[Corner]:
    d = lap.data
    t, brake, speed, thr = d["t"], d["brake"], d["speed"], d["throttle"]
    n = len(t)
    zones = []
    for a, b in _runs(brake > BRAKE_ON):
        # Mesma travagem se a pausa foi curta ou se o pedal nunca chegou a ser largado.
        if zones and (t[a] - t[zones[-1][1]] < 0.2 or brake[zones[-1][1]:a + 1].min() > BRAKE_OFF):
            zones[-1] = (zones[-1][0], b)
        else:
            zones.append((a, b))
    zones = [(a, b) for a, b in zones if t[b] - t[a] >= MIN_BRAKE_S and brake[a:b + 1].max() >= MIN_BRAKE_PEAK]
    corners = []
    for i, (a, b) in enumerate(zones):
        b0 = a
        while b0 > 0 and brake[b0 - 1] > BRAKE_OFF:
            b0 -= 1
        b1 = b
        while b1 < n - 1 and brake[b1 + 1] > BRAKE_OFF:
            b1 += 1
        nxt = zones[i + 1][0] if i + 1 < len(zones) else n - 1
        limit = max(int(min(nxt, np.searchsorted(t, t[b1] + 6.0))), b1 + 1)
        apex = b0 + int(np.argmin(speed[b0:limit]))
        if speed[b0] - speed[apex] < MIN_SPEED_DROP:
            continue
        ex_limit = int(min(nxt, np.searchsorted(t, t[apex] + 8.0), n - 1))
        full = np.flatnonzero(thr[apex:ex_limit + 1] >= 0.95)
        ex = apex + int(full[0]) if len(full) else ex_limit
        corners.append(Corner(b0, b1, apex, max(ex, apex)))
    return corners


# ---------------------------------------------------------------------------
# Rodas: bloqueio e patinagem
# ---------------------------------------------------------------------------


def wheel_ratios(lap: Lap) -> dict | None:
    """Velocidade de cada roda / velocidade do carro (1 = rola sem escorregar).

    O jogo não dá o raio das rodas: calibra-se nas zonas em que o carro rola
    sem travar nem acelerar a fundo.
    """
    d = lap.data
    if "wfl" not in d:
        return _rpm_ratios(lap)
    v = d["speed"]
    calm = (d["brake"] < 0.02) & (d["throttle"] < 0.7) & (v > 15) & (np.abs(d["steer"]) < 0.15)
    if calm.sum() < 20:
        calm = (d["brake"] < 0.02) & (v > 15)
    out = {}
    for k in WHEELS:
        w = d["w" + k]
        ok = calm & (w > 1)
        if ok.sum() < 10:
            return None
        radius = float(np.median(v[ok] / w[ok]))
        out[k] = np.where(v > 5, w * radius / np.maximum(v, 1e-3), 1.0)
    return out


def _rpm_ratios(lap: Lap) -> dict | None:
    """Sem velocidade das rodas (iRacing): compara as rotações do motor com a
    velocidade do carro em cada mudança. Se o motor sobe mais do que o carro,
    as rodas motrizes estão a patinar. Só serve para a patinagem: os bloqueios
    vêm da desaceleração (_decel_lock_mask)."""
    d = lap.data
    if "rpm" not in d or "gear" not in d:
        return None
    v, rpm, gear = d["speed"], d["rpm"], d["gear"].astype(int)
    calm = (d["brake"] < 0.02) & (d["throttle"] > 0.1) & (v > 12) & (np.abs(d["steer"]) < 0.15)
    ratio = np.ones(len(v))
    for g in np.unique(gear[gear > 0]):
        sel = calm & (gear == g) & (rpm < np.percentile(rpm, 99))
        if sel.sum() < 15:
            continue
        k = float(np.median(rpm[sel] / v[sel]))
        here = (gear == g) & (v > 5)
        ratio[here] = rpm[here] / (k * v[here])
    ones = np.ones(len(v))
    return {"fl": ones, "fr": ones, "rl": ratio, "rr": ratio, "_rpm": True}


def _decel_lock_mask(lap: Lap) -> np.ndarray | None:
    """Bloqueio estimado: com o pedal carregado, o carro desacelera menos do que
    é normal para esse pedal e essa velocidade nesta volta (pneu bloqueado trava menos)."""
    cached = getattr(lap, "_lock_mask", None)
    if cached is not None:
        return cached
    d = lap.data
    if "long_acc" not in d:
        return None
    brake, v, dec = d["brake"], d["speed"], -d["long_acc"]
    m = (brake > 0.5) & (v > 10)
    out = np.zeros(len(v), bool)
    if m.sum() >= 20:
        eff = np.where(m, dec / np.maximum(brake, 1e-3), np.nan)
        bins = (v // 8).astype(int)
        for b in np.unique(bins[m]):
            sel = m & (bins == b)
            if sel.sum() >= 10:
                out[sel] = eff[sel] < 0.88 * np.nanmedian(eff[sel])
    lap._lock_mask = out
    return out


def _sustained(mask: np.ndarray, n: int = 3) -> bool:
    return bool(mask.any()) and any(b - a + 1 >= n for a, b in _runs(mask))


# ---------------------------------------------------------------------------
# Métricas por curva
# ---------------------------------------------------------------------------


def _count_lifts(thr: np.ndarray, swing: float = 0.15) -> int:
    """Levantamentos depois de começar a acelerar. Uma descida do pedal conta uma
    vez só, por mais longa que seja; só volta a contar depois de o pedal subir."""
    lifts, ext, armed, falling = 0, 0.0, False, False
    for v in thr:
        if not armed:
            armed, ext = v > 0.3, v
        elif falling:
            ext = min(ext, v)
            if v > ext + swing:
                falling, ext = False, v
        else:
            ext = max(ext, v)
            if v < ext - swing:
                lifts, falling, ext = lifts + 1, True, v
    return lifts


def _count_corrections(steer: np.ndarray, min_swing: float = 0.015) -> int:
    """Inversões do volante além do movimento normal de uma curva (virar e endireitar)."""
    if len(steer) < 5:
        return 0
    s = np.convolve(steer, np.ones(5) / 5, mode="valid")
    turns, direction, ext = 0, 0, s[0]
    for v in s:
        if direction == 0:
            if abs(v - ext) >= min_swing:
                direction, ext = (1 if v > ext else -1), v
        elif direction == 1:
            if v > ext:
                ext = v
            elif ext - v >= min_swing:
                turns, direction, ext = turns + 1, -1, v
        else:
            if v < ext:
                ext = v
            elif v - ext >= min_swing:
                turns, direction, ext = turns + 1, 1, v
    return max(0, turns - 1)


def _same_side(steer: np.ndarray, at: int, a: int, b: int) -> slice:
    """Parte de [a, b] à volta de `at` com o volante virado para o mesmo lado
    (numa chicane, mudar de lado não é uma correção)."""
    side = np.sign(steer[at]) or 1.0
    other = steer * side < -0.01
    left = np.flatnonzero(other[a:at + 1])
    right = np.flatnonzero(other[at:b + 1])
    return slice(a + int(left[-1]) + 1 if len(left) else a, at + int(right[0]) if len(right) else b + 1)


def _turning(d: dict, win: slice, sl: slice, steer_max: float) -> np.ndarray:
    """Amostras da travagem em que o carro já está a curvar: pela aceleração lateral
    quando existe (o volante mexe pouco a alta velocidade), senão pelo volante."""
    if "lat_acc" in d:
        lat = np.abs(d["lat_acc"])
        top = float(lat[win].max())
        if top > 0.3 * G:
            return lat[sl] > 0.5 * top
    steer = np.abs(d["steer"])[sl]
    return steer > 0.5 * steer_max if steer_max > 0.02 else np.zeros(len(steer), bool)


def corner_metrics(lap: Lap, c: Corner, ratios: dict | None, exit_ref_dist: float | None = None) -> dict:
    d = lap.data
    t, speed = d["t"], d["speed"]
    dist = _dist(lap)
    brake, thr, steer = d["brake"], d["throttle"], np.abs(d["steer"])
    dt = np.gradient(t)
    sl = slice(c.b0, c.b1 + 1)
    b = brake[sl]
    peak = float(b.max())
    over = np.flatnonzero(b >= 0.9 * peak)
    t_peak = float(t[c.b0 + over[0]] - t[c.b0])
    release = float(t[c.b1] - t[c.b0 + over[-1]])

    win = slice(c.b0, c.exit + 1)
    steer_max = float(steer[win].max()) if c.exit > c.b0 else 0.0
    turning = _turning(d, win, sl, steer_max)
    trail = float(np.sum(turning * dt[sl]) / np.sum(dt[sl]))  # parte do tempo de travagem já a curvar

    after = np.flatnonzero(thr[c.b1:] > 0.2)
    on_thr = c.b1 + int(after[0]) if len(after) else c.exit
    gap = slice(c.b1, max(on_thr, c.b1))
    coast = float(np.sum(((brake[gap] < BRAKE_OFF) & (thr[gap] < 0.05)) * dt[gap]))
    reached_full = thr[c.exit] >= 0.95
    long_acc = d.get("long_acc")
    exit_sl = slice(c.apex, c.exit + 1)

    m = {
        "brake_point": float(dist[c.b0]),
        "brake_len": float(dist[c.b1] - dist[c.b0]),
        "apex_dist": float(dist[c.apex]),
        "entry_speed": float(speed[c.b0]),
        "peak": peak,
        "t_peak": t_peak,
        "release": release,
        "max_decel": float(-long_acc[sl].min() / G) if long_acc is not None else math.nan,
        "trail": trail,
        "coast": coast,
        "min_speed": float(speed[c.apex]),
        "gear_apex": int(d["gear"][c.apex]) if "gear" in d else 0,
        "thr_on_after_apex": float(dist[on_thr] - dist[c.apex]),
        "t_full": float(t[c.exit] - t[c.apex]) if reached_full else math.nan,
        "lifts": _count_lifts(thr[exit_sl]),
        "corrections": _count_corrections(d["steer"][_same_side(d["steer"], c.apex, c.b0, c.exit)], max(0.015, 0.12 * steer_max)),
        "exit_speed": float(np.interp(exit_ref_dist, dist, speed)) if exit_ref_dist is not None else float(speed[c.exit]),
    }

    if ratios is not None:
        fast = speed > 10
        lock_mask = np.zeros(len(t), bool)
        if not ratios.get("_rpm"):
            for k in WHEELS:
                lock_mask |= ratios[k] < 0.85
        else:
            dl = _decel_lock_mask(lap)
            if dl is not None:
                lock_mask |= dl
        if "abs_on" in d:
            lock_mask &= d["abs_on"] < 0.5  # com o ABS a trabalhar a roda não chega a bloquear
        m["lock"] = _sustained((lock_mask & fast & (brake > 0.2))[sl])
        spin_mask = ((ratios["rl"] > 1.08) | (ratios["rr"] > 1.08)) & (thr > 0.2) & fast
        m["spin"] = _sustained(spin_mask[exit_sl])
    if "abs_on" in d:
        braking = brake[sl] > 0.2
        m["abs"] = float(np.mean(d["abs_on"][sl][braking] > 0.5)) if braking.any() else 0.0
    elif "brk_f" in d:
        braking = brake[sl] > 0.2
        m["abs"] = float(np.mean(d["brk_f"][sl][braking] < brake[sl][braking] - 0.05)) if braking.any() else 0.0
    if "thr_f" in d:
        on = thr[exit_sl] > 0.2
        m["tc"] = float(np.mean(d["thr_f"][exit_sl][on] < thr[exit_sl][on] - 0.05)) if on.any() else 0.0
    if "vlat" in d and "vlong" in d:
        beta = np.degrees(np.arctan2(np.abs(d["vlat"][win]), np.maximum(d["vlong"][win], 1.0)))
        m["slip_max"] = float(beta.max())
        m["slide"] = _sustained((beta > 5.0) & (speed[win] > 10), 6)
    if "yaw_rate" in d:
        mid = slice(c.b1, c.exit + 1)
        s_mid = steer[mid]
        use = s_mid > 0.3 * max(steer_max, 1e-3)
        m["rotation"] = math.nan  # sempre presente: numa passagem pode não haver volante suficiente para medir
        if use.sum() >= 3:
            m["rotation"] = float(np.median(np.abs(d["yaw_rate"][mid][use]) / (np.maximum(speed[mid][use], 1) * s_mid[use])))
    return m


# ---------------------------------------------------------------------------
# Métricas por volta
# ---------------------------------------------------------------------------


def lap_metrics(lap: Lap, max_rpm: float) -> dict:
    d = lap.data
    t, dt = d["t"], np.gradient(d["t"])
    total = float(dt.sum())
    thr, brk = d["throttle"], d["brake"]
    m = {
        "lap_index": lap.meta["lap_index"],
        "lap_time": lap.lap_time,
        "valid": bool(lap.meta.get("valid", True)),
        "top_speed": float(d["speed"].max()),
        "full_throttle": float(np.sum((thr > 0.98) * dt) / total),
        "braking": float(np.sum((brk > BRAKE_OFF) * dt) / total),
        "coasting": float(np.sum(((thr < 0.05) & (brk < BRAKE_OFF)) * dt) / total),
        "fuel": lap.meta.get("fuel_used"),
    }
    if "sector" in d:
        sec = d["sector"]
        i2 = np.flatnonzero(sec == 2)
        i3 = np.flatnonzero(sec == 0)
        if len(i2) and len(i3):
            i3 = i3[i3 > i2[0]]
            if len(i3):
                s1 = float(t[i2[0]] - t[0])
                s2 = float(t[i3[0]] - t[i2[0]])
                m["sectors"] = [s1, s2, lap.lap_time - s1 - s2]
    if "gear" in d and "rpm" in d:
        g = d["gear"]
        ups = np.flatnonzero((np.diff(g) == 1) & (g[:-1] >= 1))
        top_rpm = float(lap.meta.get("shift_light_rpm") or 0.0) or max_rpm or float(d["rpm"].max())
        if len(ups) and top_rpm > 0:
            m["shift_rpm"] = float(np.median(d["rpm"][ups] / top_rpm))
    for k in WHEELS:
        if "t" + k in d:
            m["temp_" + k] = float(np.mean(d["t" + k]))
            m["press_" + k] = float(np.mean(d["p" + k]))
            m["btemp_" + k] = float(np.max(d["b" + k]))
    for k, v in (lap.meta.get("wear_lap") or {}).items():
        m["wear_" + k] = abs(float(v)) * 100
    return m


# ---------------------------------------------------------------------------
# Sessão = carro + pista
# ---------------------------------------------------------------------------


@dataclass
class CornerSummary:
    number: int
    apex_dist: float
    rows: list  # métricas por passagem (com seg_time)
    best: dict  # passagem mais rápida
    typical: dict  # mediana das outras passagens
    loss: float  # tempo perdido, em média, face à melhor passagem (s)
    tips: list = field(default_factory=list)


@dataclass
class Session:
    sim: str
    car: str
    car_class: str
    track: str
    track_length: float
    laps: list = field(default_factory=list)
    lap_rows: list = field(default_factory=list)
    corners: list = field(default_factory=list)
    best_lap: float = math.nan
    theoretical: float = math.nan
    raw: dict = field(default_factory=dict)
    scores: dict = field(default_factory=dict)
    habits: list = field(default_factory=list)
    traces: dict = field(default_factory=dict)
    car_stats: dict = field(default_factory=dict)
    recorded_at: str = ""
    aids: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        return f"{self.car} · {self.track}"


def _resample(lap: Lap, grid: np.ndarray, names) -> dict:
    dist = _dist(lap)
    return {n: np.interp(grid, dist, lap.data[n]).tolist() for n in names if n in lap.data}


def analyse_session(laps: list[Lap]) -> Session | None:
    laps = sorted(laps, key=lambda l: (l.meta["recorded_at"], l.meta["lap_index"]))
    valid = [l for l in laps if l.meta.get("valid", True)]
    if len(valid) < 3:
        return None
    best_time = min(l.lap_time for l in valid)
    clean = [l for l in valid if l.lap_time <= best_time * 1.07]
    m0 = clean[0].meta
    length = float(m0.get("track_length") or 0.0) or float(_dist(clean[0])[-1])
    max_rpm = float(m0.get("max_rpm") or 0.0)
    s = Session(m0["sim"], m0["car"], m0.get("car_class", ""), m0["track"], length)
    s.laps = clean
    s.best_lap = best_time
    s.recorded_at = laps[-1].meta["recorded_at"]
    s.lap_rows = [lap_metrics(l, max_rpm) for l in laps]
    s.aids = dict(m0.get("aids") or {})
    if any("abs_on" in l.data and float(np.max(l.data["abs_on"])) > 0.5 for l in clean):
        s.aids["abs"] = True

    ref = min(clean, key=lambda l: l.lap_time)
    ref_corners = detect_corners(ref)
    ref_dist = _dist(ref)
    ref_apex = [float(ref_dist[c.apex]) for c in ref_corners]
    ref_exit = [float(ref_dist[c.exit]) for c in ref_corners]
    # Troços: cada um começa 30 m antes do ponto de travagem de uma curva (volta de referência)
    seg_edges = [0.0] + [max(0.0, float(ref_dist[c.b0]) - 30.0) for c in ref_corners] + [length]

    per_corner: dict[int, list] = {i: [] for i in range(len(ref_corners))}
    seg_times = []
    for lap in clean:
        lap_end = float(_dist(lap)[-1])
        ts = [_time_at(lap, min(e, lap_end)) for e in seg_edges]
        ts[-1] = float(lap.data["t"][0]) + lap.lap_time
        seg = np.diff(ts)
        seg_times.append(seg)
        ratios = wheel_ratios(lap)
        dist = _dist(lap)
        for c in detect_corners(lap):
            if not ref_apex:
                break
            apex = float(dist[c.apex])
            k = min(range(len(ref_apex)), key=lambda i: abs(ref_apex[i] - apex))
            if abs(ref_apex[k] - apex) > MATCH_TOL_M:
                continue
            row = corner_metrics(lap, c, ratios, ref_exit[k])
            row["seg_time"] = float(seg[k + 1])  # o troço k+1 é o da curva k
            row["lap_index"] = lap.meta["lap_index"]
            # Uma volta conta uma só vez por curva: fica a travagem que mais reduziu a velocidade.
            prev = per_corner[k][-1] if per_corner[k] and per_corner[k][-1]["_lap"] == id(lap) else None
            row["_lap"] = id(lap)
            if prev is None:
                per_corner[k].append(row)
            elif row["entry_speed"] - row["min_speed"] > prev["entry_speed"] - prev["min_speed"]:
                per_corner[k][-1] = row
    for rows in per_corner.values():
        for r in rows:
            r.pop("_lap", None)
    s.theoretical = float(np.array(seg_times).min(axis=0).sum())

    for k, rows in per_corner.items():
        if len(rows) < 2:
            continue
        best = min(rows, key=lambda r: r["seg_time"])
        others = [r for r in rows if r is not best]
        typical = {}
        for key in best:
            vals = [r[key] for r in others]
            if isinstance(best[key], bool):
                typical[key] = float(np.mean(vals))
            elif key == "gear_apex":
                typical[key] = Counter(vals).most_common(1)[0][0]
            else:
                typical[key] = _nanmedian(vals)
        cs = CornerSummary(k + 1, ref_apex[k], rows, best, typical, typical["seg_time"] - best["seg_time"])
        cs.tips = corner_tips(cs)
        s.corners.append(cs)

    _session_scores(s)
    s.habits = find_habits(s)
    _traces(s, ref)
    _car_stats(s)
    return s


# ---------------------------------------------------------------------------
# Recomendações por curva
# ---------------------------------------------------------------------------


def _fmt(x: float, dec: int = 1) -> str:
    return f"{x:.{dec}f}".replace(".", ",")


def corner_tips(cs: CornerSummary) -> list[dict]:
    b, t = cs.best, cs.typical
    rate = lambda key: float(np.mean([bool(r.get(key, False)) for r in cs.rows]))  # noqa: E731
    tips = []

    def add(weight, area, text):
        tips.append({"peso": weight, "area": area, "texto": text})

    d_bp = t["brake_point"] - b["brake_point"]
    if d_bp < -5:
        add(abs(d_bp) / 5, "Travagem", f"Travas {abs(d_bp):.0f} m mais cedo do que na tua melhor passagem.")
    elif d_bp > 6:
        add(d_bp / 6, "Travagem", f"Travas {d_bp:.0f} m mais tarde do que na melhor passagem e comprometes o ápex.")
    d_v = (t["min_speed"] - b["min_speed"]) * 3.6
    if d_v < -2.5:
        add(abs(d_v) / 2, "Ápex", f"Passas o ápex {abs(d_v):.0f} km/h mais lento (na melhor: {b['min_speed'] * 3.6:.0f} km/h).")
    d_ex = (t["exit_speed"] - b["exit_speed"]) * 3.6
    if d_ex < -3:
        add(abs(d_ex) / 2.5, "Saída", f"Sais {abs(d_ex):.0f} km/h mais lento do que na melhor passagem.")
    if not math.isnan(t.get("t_full", math.nan)) and not math.isnan(b.get("t_full", math.nan)):
        d_full = t["t_full"] - b["t_full"]
        if d_full > 0.2:
            add(d_full / 0.15, "Saída", f"Chegas ao acelerador a fundo {_fmt(d_full, 2)} s mais tarde.")
    if t["coast"] > 0.3:
        add(t["coast"] / 0.25, "Transição", f"Ficas {_fmt(t['coast'], 2)} s sem pedais entre travar e acelerar.")
    if b["trail"] - t["trail"] > 0.1:
        add(2, "Entrada", "Na melhor passagem levaste o travão mais para dentro da curva (mais trail braking).")
    lock = rate("lock")
    if lock >= 0.25:
        add(lock * 6, "Travagem", f"Bloqueias rodas em {lock * 100:.0f}% das passagens: alivia o pico de travão ou recua o brake bias.")
    spin = rate("spin")
    if spin >= 0.25:
        add(spin * 6, "Tração", f"Patinas à saída em {spin * 100:.0f}% das passagens: acelera mais progressivamente.")
    if t.get("tc", 0) > 0.15:
        add(t["tc"] * 8, "Tração", f"O controlo de tração corta potência em {t['tc'] * 100:.0f}% da saída.")
    if t.get("abs", 0) > 0.3:
        add(t["abs"] * 4, "Travagem", f"O ABS atua em {t['abs'] * 100:.0f}% da travagem: tenta um pouco menos de pressão.")
    slide = rate("slide")
    if slide >= 0.25:
        add(slide * 5, "Equilíbrio", f"A traseira escorrega em {slide * 100:.0f}% das passagens (até {t.get('slip_max', 0):.0f}°).")
    if b.get("rotation", 0) > 0 and t.get("rotation", math.nan) < b["rotation"] * 0.88:
        add(2, "Equilíbrio", "O carro roda menos do que na tua melhor passagem: sinal de subviragem.")
    if t.get("gear_apex") and b.get("gear_apex") and t["gear_apex"] != b["gear_apex"]:
        add(1.5, "Mudanças", f"Na melhor passagem usaste a {b['gear_apex']}.ª no ápex (costumas usar a {int(t['gear_apex'])}.ª).")
    if t["corrections"] >= 1:
        add(t["corrections"], "Volante", "Fazes correções de volante a meio da curva.")
    tips.sort(key=lambda x: -x["peso"])
    return tips[:3]


# ---------------------------------------------------------------------------
# Competências (nesta sessão, neste carro)
# ---------------------------------------------------------------------------

COMPETENCIAS = [
    ("travagem", "Travagem", "Pressão máxima no pedal e rapidez a lá chegar"),
    ("bloqueios", "Controlo de bloqueios", "Travar sem bloquear rodas"),
    ("abs", "Travar sem depender do ABS", "Nas travagens fortes, pouco tempo com o ABS a atuar"),
    ("trail", "Trail braking", "Parte da travagem feita já com o volante virado"),
    ("transicao", "Transição travão-acelerador", "Pouco tempo sem pedais entre travar e acelerar"),
    ("vmin", "Velocidade mínima", "Repetir em cada volta a tua melhor velocidade no ápex"),
    ("tracao", "Tração à saída", "Sem patinar nem acionar o controlo de tração"),
    ("acelerador", "Uso do acelerador", "Sem levantar o pé e rápido a chegar a fundo"),
    ("traseira", "Controlo da traseira", "Curvas sem a traseira escorregar"),
    ("suavidade", "Suavidade ao volante", "Sem correções a meio das curvas"),
    ("consistencia", "Consistência", "Pontos de travagem e tempos por volta repetíveis"),
    ("mudancas", "Mudanças", "Passar de mudança perto do regime máximo"),
]

LIMIARES = {
    "peak": (0.50, 0.95),
    "t_peak": (0.60, 0.15),
    "lock_rate": (0.30, 0.0),
    "trail": (0.05, 0.40),
    "abs_heavy": (0.70, 0.10),
    "coast": (0.80, 0.05),
    "vmin_ratio": (0.90, 1.00),
    "spin_rate": (0.30, 0.0),
    "tc": (0.30, 0.0),
    "lifts": (1.5, 0.0),
    "t_full_loss": (1.00, 0.0),
    "slide_rate": (0.25, 0.0),
    "corrections": (3.0, 0.0),
    "bp_std": (20.0, 3.0),
    "lap_cv": (0.020, 0.003),
    "shift_rpm": (0.85, 0.97),
}


def _scale(value, key: str) -> float:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return math.nan
    lo, hi = LIMIARES[key]
    return float(np.clip((value - lo) / (hi - lo), 0.0, 1.0) * 100.0)


def _session_scores(s: Session):
    if not s.corners:
        return
    per = []
    for cs in s.corners:
        col = lambda name: np.array([float(r.get(name, math.nan)) for r in cs.rows], dtype=float)  # noqa: E731
        vmin = col("min_speed")
        tfull = col("t_full")
        tfull_ok = tfull[~np.isnan(tfull)]
        has = cs.rows[0]
        per.append({
            "peak": float(np.median(col("peak"))),
            "t_peak": float(np.median(col("t_peak"))),
            "trail": float(np.median(col("trail"))),
            "coast": float(np.median(col("coast"))),
            "vmin_ratio": float(np.median(vmin / vmin.max())),
            "lifts": float(np.mean(col("lifts"))),
            "t_full_loss": float(np.median(tfull_ok) - tfull_ok.min()) if len(tfull_ok) >= 2 else math.nan,
            "drop": float(np.median(col("entry_speed") - vmin)),
            "corrections": float(np.mean(col("corrections"))),
            "bp_std": float(np.std(col("brake_point"))),
            "lock_rate": float(np.mean(col("lock"))) if "lock" in has else math.nan,
            "spin_rate": float(np.mean(col("spin"))) if "spin" in has else math.nan,
            "slide_rate": float(np.mean(col("slide"))) if "slide" in has else math.nan,
            "tc": float(np.median(col("tc"))) if "tc" in has else math.nan,
            "abs": float(np.median(col("abs"))) if "abs" in has else math.nan,
            "max_decel": float(np.nanmedian(col("max_decel"))),
        })
    raw = {key: _nanmedian([p[key] for p in per]) for key in per[0]}
    for key in ("lock_rate", "spin_rate", "slide_rate", "lifts", "corrections", "tc", "abs", "bp_std", "t_full_loss"):
        raw[key] = _nanmean([p[key] for p in per])
    # Pressão e ABS só se avaliam nas travagens fortes: numa curva rápida não é suposto carregar a fundo.
    drop = raw.pop("drop")
    heavy = [p for p in per if p["drop"] >= 20.0] or [p for p in per if p["drop"] >= drop]
    for key in ("peak", "t_peak"):
        raw[key] = _nanmedian([p[key] for p in heavy])
    has_abs = bool(s.aids.get("abs"))
    raw["abs_heavy"] = _nanmean([p["abs"] for p in heavy]) if has_abs else math.nan
    times = np.array([l.lap_time for l in s.laps])
    raw["lap_cv"] = float(times.std() / times.mean())
    raw["shift_rpm"] = _nanmedian([r.get("shift_rpm") for r in s.lap_rows])
    s.raw = raw
    sc = lambda key: _scale(raw.get(key), key)  # noqa: E731
    s.scores = {
        "travagem": _nanmean([sc("peak"), sc("t_peak")]),
        # Com ABS as rodas não chegam a bloquear: a nota seria sempre 100. Avalia-se antes o uso do ABS.
        "bloqueios": math.nan if has_abs else sc("lock_rate"),
        "abs": sc("abs_heavy"),
        "trail": sc("trail"),
        "transicao": sc("coast"),
        "vmin": sc("vmin_ratio"),
        "tracao": _nanmean([sc("spin_rate"), sc("tc")]),
        "acelerador": _nanmean([sc("lifts"), sc("t_full_loss")]),
        "traseira": sc("slide_rate"),
        "suavidade": sc("corrections"),
        "consistencia": _nanmean([sc("bp_std")] * 3 + [sc("lap_cv")] * 2),
        "mudancas": sc("shift_rpm"),
    }


# ---------------------------------------------------------------------------
# Hábitos neste carro
# ---------------------------------------------------------------------------

HABITOS = [
    ("coast", lambda v: v > 0.30, lambda v: f"Ficas cerca de {_fmt(v, 2)} s sem pedal nenhum entre travar e acelerar.",
     "Começa a acelerar logo que o carro aponta para a saída, mesmo que só a 10–20%."),
    ("trail", lambda v: v < 0.17, lambda v: "Largas o travão antes de começar a virar: quase não fazes trail braking.",
     "Solta o travão de forma progressiva enquanto viras, para o carro rodar mais à entrada."),
    ("peak", lambda v: v < 0.75, lambda v: f"Não chegas à pressão máxima de travagem (ficas em {v * 100:.0f}%).",
     "Carrega mais forte no início da travagem, quando o carro tem mais apoio aerodinâmico."),
    ("t_peak", lambda v: v > 0.40, lambda v: f"Demoras {_fmt(v, 2)} s a chegar ao pico de travagem.",
     "Ataca o pedal mais depressa: o pico deve chegar em 0,2–0,3 s."),
    ("lock_rate", lambda v: v > 0.15, lambda v: f"Bloqueias rodas em {v * 100:.0f}% das travagens.",
     "Reduz um pouco o pico ou recua o brake bias 0,5–1%."),
    ("spin_rate", lambda v: v > 0.15, lambda v: f"Patinas à saída em {v * 100:.0f}% das curvas.",
     "Abre o acelerador mais progressivamente ou sobe um nível de TC."),
    ("lifts", lambda v: v > 0.6, lambda v: "Levantas o pé do acelerador a meio da saída das curvas.",
     "Acelera um pouco mais tarde mas de forma contínua, sem voltar atrás."),
    ("corrections", lambda v: v > 1.0, lambda v: "Fazes correções de volante a meio das curvas.",
     "Vira uma vez, de forma decidida, e mantém o volante até à saída."),
    ("bp_std", lambda v: v > 12, lambda v: f"Os teus pontos de travagem variam ~{v:.0f} m de volta para volta.",
     "Escolhe uma referência visual fixa para cada travagem (placa, marca no asfalto)."),
    ("shift_rpm", lambda v: v < 0.92, lambda v: f"Passas de mudança cedo, a {v * 100:.0f}% do regime ideal de mudança.",
     "Deixa subir mais a rotação antes de mudar: muda quando as luzes de mudança acendem todas."),
]


def find_habits(s: Session) -> list[dict]:
    out = []
    for metric, test, phrase, advice in HABITOS:
        v = s.raw.get(metric)
        if v is None or (isinstance(v, float) and math.isnan(v)) or not test(v):
            continue
        out.append({"metrica": metric, "frase": phrase(v), "conselho": advice})
    return out


# ---------------------------------------------------------------------------
# Traços para os gráficos e estatísticas do carro
# ---------------------------------------------------------------------------


def _traces(s: Session, ref: Lap):
    grid = np.arange(0, s.track_length, 5.0)
    others = sorted([l for l in s.laps if l is not ref], key=lambda l: l.lap_time)
    typical = others[len(others) // 2] if others else ref
    names = ["speed", "throttle", "brake", "gear"]
    t_best = np.interp(grid, _dist(ref), ref.data["t"] - ref.data["t"][0])
    t_typ = np.interp(grid, _dist(typical), typical.data["t"] - typical.data["t"][0])
    s.traces = {
        "grid": grid.tolist(),
        "best": _resample(ref, grid, names),
        "typical": _resample(typical, grid, names),
        "delta": (t_typ - t_best).tolist(),
        "best_lap": ref.lap_time,
        "typical_lap": typical.lap_time,
        "best_index": ref.meta["lap_index"],
        "typical_index": typical.meta["lap_index"],
    }
    if "x" in ref.data:
        mgrid = np.arange(0, s.track_length, 10.0)
        s.traces["map"] = {
            "x": np.interp(mgrid, _dist(ref), ref.data["x"]).tolist(),
            "z": np.interp(mgrid, _dist(ref), ref.data["z"]).tolist(),
            "corners": [{"n": cs.number, "x": _value_at(ref, "x", cs.apex_dist), "z": _value_at(ref, "z", cs.apex_dist)}
                        for cs in s.corners],
        }


def _car_stats(s: Session):
    rows = [r for r in s.lap_rows if r["valid"]]
    keys = ["top_speed", "full_throttle", "braking", "coasting", "fuel", "shift_rpm"]
    keys += [f"{p}_{k}" for p in ("temp", "press", "btemp", "wear") for k in WHEELS]
    stat = {}
    for key in keys:
        v = _nanmedian([r.get(key) for r in rows])
        if not math.isnan(v):
            stat[key] = v
    secs = [r["sectors"] for r in rows if "sectors" in r]
    if secs:
        stat["best_sectors"] = np.array(secs).min(axis=0).tolist()
    for key in ("abs", "tc", "max_decel"):
        if not math.isnan(s.raw.get(key, math.nan)):
            stat[key] = s.raw[key]
    s.car_stats = stat


# ---------------------------------------------------------------------------


def analyse(laps: list[Lap]) -> list[Session]:
    by_group: dict[tuple, list[Lap]] = {}
    for lap in laps:
        by_group.setdefault(lap.group, []).append(lap)
    sessions = [s for s in (analyse_session(v) for v in by_group.values()) if s is not None]
    sessions.sort(key=lambda s: s.recorded_at, reverse=True)  # a mais recente primeiro
    return sessions
