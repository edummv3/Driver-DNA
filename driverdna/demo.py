"""Gera voltas simuladas para testar o Driver DNA sem simulador.

Um "piloto virtual" com hábitos e fraquezas conhecidas conduz carros do
iRacing. Os frames têm só os canais que o SDK do iRacing dá em direto (sem
velocidade de cada roda nem temperaturas dos pneus). A análise deve reencontrar essas fraquezas curva a curva. Os dados
são inventados: servem só para testar e mostrar o relatório.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta
from pathlib import Path

from .storage import save_lap

DT = 1 / 60

# Pistas fictícias: (distância do ápex em m, velocidade no ápex em m/s, amplitude do volante, largura em m)
TRACKS = {
    "Demo Spa-like": (5000.0, [
        (420, 17, 0.55, 40), (1150, 42, -0.25, 90), (1700, 28, 0.35, 60), (2300, 22, -0.45, 50),
        (2900, 38, 0.30, 80), (3500, 19, -0.50, 45), (4100, 31, 0.33, 60), (4650, 15, -0.60, 35),
    ]),
    "Demo Le Mans-like": (6200.0, [
        (500, 20, 0.50, 45), (1400, 30, -0.35, 60), (2600, 23, 0.45, 50),
        (3700, 18, -0.55, 40), (4700, 34, 0.30, 70), (5700, 16, -0.60, 35),
    ]),
}

CARS = {
    "MX5": dict(decel=11.0, accel=4.2, vmax=58.0, corner_factor=0.80, abs=False, tc=False, bias=False, max_rpm=7200),
    "GT3": dict(decel=15.0, accel=7.0, vmax=78.0, corner_factor=1.0, abs=True, tc=True, bias=True, max_rpm=8500),
    "GTP": dict(decel=22.0, accel=9.0, vmax=92.0, corner_factor=1.12, abs=False, tc=True, bias=True, max_rpm=9000),
}

# Hábitos do piloto virtual
DRIVER = dict(
    peak=0.90,  # boa pressão de travagem
    t_ramp=0.20,  # ataque rápido ao pedal
    release=0.12,  # larga o travão depressa -> pouco trail braking
    coast=0.42,  # fica sem pedais antes de acelerar
    pickup=1.0,
    lift_prob=0.25,
    bp_noise=6.0,
    shift_at=0.88,  # muda de mudança cedo (88% do regime máximo)
    correction_prob=0.15,
)

# Fraquezas por curva (índice da curva): acontecem em parte das voltas
WEAK = {
    "Demo Spa-like": {2: dict(bp_extra=(25, 0.7)), 5: dict(lock=0.6), 3: dict(spin=0.55), 7: dict(slow=(0.05, 0.6))},
    "Demo Le Mans-like": {1: dict(bp_extra=(25, 0.7)), 3: dict(lock=0.5), 5: dict(spin=0.6), 2: dict(slow=(0.05, 0.6))},
}

GROUPS = [
    # sim, carro, classe, pista, tipo de carro, ajustes ao piloto neste carro, voltas
    ("iRacing", "Porsche 963 GTP", "GTP", "Demo Le Mans-like", "GTP", dict(correction_prob=0.1), 14),
    ("iRacing", "BMW M4 GT3", "GT3", "Demo Spa-like", "GT3", dict(correction_prob=0.6), 12),
    ("iRacing", "Global Mazda MX-5 Cup", "MX-5 Cup", "Demo Spa-like", "MX5", dict(correction_prob=0.15), 10),
]


def _pos(d: float, length: float):
    """Traçado fechado só para o desenho do mapa."""
    th = 2 * math.pi * d / length
    r = 900 * (1 + 0.18 * math.sin(3 * th) + 0.08 * math.cos(5 * th))
    return r * math.cos(th), 0.62 * r * math.sin(th)


def simulate_lap(track: str, car: dict, drv: dict, lap_n: int, rng: random.Random, fuel0: float):
    length, corners = TRACKS[track]
    cf = car["corner_factor"]
    adapt = 0.06 * math.exp(-lap_n / 2.5)  # mais lento nas primeiras voltas
    weak = WEAK.get(track, {})
    ev = {}
    for i in range(len(corners)):
        w = weak.get(i, {})
        ev[i] = dict(
            bp=(w["bp_extra"][0] if "bp_extra" in w and rng.random() < w["bp_extra"][1] else 0.0),
            lock=("lock" in w and rng.random() < w["lock"]),
            spin=("spin" in w and rng.random() < w["spin"]),
            slow=(w["slow"][0] if "slow" in w and rng.random() < w["slow"][1] else 0.0),
            bump=(rng.choice([-1, 1]) * rng.uniform(0.4, 0.8) if rng.random() < drv["correction_prob"] else 0.0),
            slide=rng.random() < 0.08,
            noise=rng.gauss(0, drv["bp_noise"]),
        )
    t, d, v = 0.0, 0.0, 55.0
    thr, brk, gear = 1.0, 0.0, 4
    phase, timer, ci = "accel", 0.0, 0
    lift_at = None
    lock_t = spin_t = slide_t = 0.0
    fuel = fuel0
    frames = []
    gear_top = [0, 14, 24, 34, 45, 57, 70, 200]  # velocidade (m/s) no regime máximo de cada mudança
    while d < length:
        if ci < len(corners):
            da, va0, amp, width = corners[ci]
            e = ev[ci]
            va = va0 * cf * (1 - adapt) * (1 - e["slow"])
        else:
            da, va, amp, width, e = length + 1e6, 999, 0, 1, None
        if phase == "accel":
            thr = min(1.0, thr + DT / 0.15)
            if lift_at is not None and abs(d - lift_at) < 2:
                thr, lift_at = 0.55, None
            if e is not None:
                need = ((v * v - va * va) / (2 * drv["peak"] * car["decel"] * 0.92) + v * drv["t_ramp"] * 0.5
                        + va * (drv["release"] + drv["coast"]) + 8 + e["noise"] + e["bp"] + adapt * 60)
                if da - d <= need and v > va:
                    phase, thr = "brake", 0.0
                    if e["lock"]:
                        lock_t = 0.35
        elif phase == "brake":
            brk = min(drv["peak"], brk + DT * drv["peak"] / drv["t_ramp"])
            if v <= va * 1.04:
                phase = "release"
        elif phase == "release":
            brk = max(0.0, brk - DT * drv["peak"] / drv["release"])
            if brk <= 0:
                phase, timer = "coast", 0.0
                if e is not None and e["slide"]:
                    slide_t = 0.6
        elif phase == "coast":
            timer += DT
            if timer >= drv["coast"] + rng.uniform(-0.05, 0.05):
                phase = "pickup"
                if e is not None and e["spin"]:
                    spin_t = 0.5
        elif phase == "pickup":
            thr = min(1.0, thr + DT / drv["pickup"])
            if thr >= 1.0:
                phase, ci = "accel", ci + 1
                lift_at = d + rng.uniform(5, 30) if rng.random() < drv["lift_prob"] else None

        # Bloqueio e patinagem custam tempo
        thr_f, brk_f = thr, brk
        spin_r, abs_on, eff = 1.0, 0.0, 1.0
        if lock_t > 0 and phase == "brake":
            lock_t -= DT
            if car["abs"]:
                abs_on, eff = 1.0, 0.93  # o ABS evita o bloqueio mas trava um pouco menos
            else:
                eff = 0.82  # roda bloqueada: trava menos
        if spin_t > 0 and phase == "pickup":
            spin_t -= DT
            spin_r = 1.11 if car["tc"] else 1.20
            if car["tc"]:
                thr_f = thr * 0.7
        eff_brk = brk_f * eff
        acc = thr_f * car["accel"] * (1 - (v / car["vmax"]) ** 2) / (1.3 if spin_r > 1 else 1) - eff_brk * car["decel"]
        if phase in ("coast", "release"):
            acc -= 1.2
        v = max(5.0, v + acc * DT)

        steer = 0.0
        for k in (ci - 1, ci):
            if 0 <= k < len(corners):
                ak, _, ampk, wk = corners[k]
                steer += ampk * math.exp(-((d - ak) / wk) ** 2)
                if ev[k]["bump"] and abs(d - ak) < wk:
                    steer += 0.10 * ev[k]["bump"] * math.sin((d - ak) / wk * 3 * math.pi)
        steer += rng.gauss(0, 0.003)

        beta = 0.012 * steer
        if slide_t > 0:
            slide_t -= DT
            beta += 0.11 * math.sin((0.6 - slide_t) / 0.6 * math.pi) * (1 if steer >= 0 else -1)

        while gear < 7 and v > gear_top[gear] * drv["shift_at"]:
            gear += 1
        while gear > 1 and v < gear_top[gear - 1] * 0.55:
            gear -= 1
        rpm = car["max_rpm"] * min(1.0, v / gear_top[gear]) * spin_r

        fuel -= (0.004 + 0.03 * thr_f) * DT
        x, z = _pos(d, length)
        frame = {
            "t": t, "lap": lap_n, "dist": d, "speed": v, "throttle": thr, "brake": brk,
            "thr_f": thr_f, "brk_f": brk_f, "steer": steer, "gear": gear, "rpm": rpm,
            "lat_acc": v * v * abs(steer) * 0.02, "long_acc": acc, "yaw_rate": v * steer * 0.01,
            "vlat": v * math.sin(beta), "vlong": v * math.cos(beta), "x": x, "z": z,
            "fuel": fuel, "sector": 1 if d < length / 3 else (2 if d < 2 * length / 3 else 0), "ok": True,
            "abs_on": abs_on,
        }
        frames.append(frame)
        d += v * DT
        t += DT
    return frames, t, fuel


def generate(root: Path, seed: int = 7) -> int:
    rng = random.Random(seed)
    start = datetime(2026, 12, 1, 20, 0, 0)
    count = 0
    for gi, (sim, car_name, car_class, track, car_kind, tweaks, n_laps) in enumerate(GROUPS):
        drv = dict(DRIVER, **tweaks)
        car = CARS[car_kind]
        stamp = (start + timedelta(days=gi)).strftime("%Y-%m-%dT%H:%M:%S")
        fuel = 90.0
        for n in range(n_laps):
            frames, lap_time, fuel_end = simulate_lap(track, car, drv, n, rng, fuel)
            meta = {
                "sim": sim, "car": car_name, "car_class": car_class, "track": track,
                "track_length": TRACKS[track][0], "max_rpm": car["max_rpm"], "lap_time": round(lap_time, 3),
                "shift_light_rpm": round(car["max_rpm"] * 0.96), "aids": {k: car[k] for k in ("abs", "tc", "bias")},
                "valid": rng.random() > 0.08, "lap_number": n + 2, "lap_index": n + 1,
                "recorded_at": stamp, "samples": len(frames), "demo": True,
                "fuel_used": round(fuel - fuel_end, 3),
            }
            fuel = fuel_end
            save_lap(root, meta, frames)
            count += 1
    return count
