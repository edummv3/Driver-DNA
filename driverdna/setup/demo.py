"""Carro e piloto virtuais para testar o módulo de setup sem o iRacing.

ATENÇÃO: dados inventados. Servem para verificar que a cadeia inteira funciona
(ler o setup, medir sub/sobreviragem a partir do volante e da rotação do
carro, separar o que é condução, sugerir cliques válidos e avaliar o teste),
não para provar que as sugestões são as melhores num carro real.

O Corvette virtual tem, com o setup base:
- subviragem no meio das curvas lentas,
- sobreviragem na saída das curvas lentas quando o piloto abre o acelerador
  de repente (só nalgumas voltas: é condução, não carro),
- pequena subviragem nas curvas rápidas.
As mudanças de setup alteram este equilíbrio com sensibilidades simples.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta
from pathlib import Path

from ..storage import save_lap

DT = 1 / 60
L = 2.718
RATIO = 13.6  # desmultiplicação real (a mesma do ficheiro do carro)
STEER_MAX = 4.71  # rad de volante
K_US = math.radians(0.9) / 9.81  # gradiente de subviragem linear: 0,9 graus/g

# (ápex em m, raio em m, sentido, comprimento do arco em m)
TRACK_LEN = 4800.0
CORNERS = [
    (380, 35, 1, 70), (900, 160, -1, 160), (1500, 45, -1, 80), (2150, 300, 1, 260),
    (2800, 40, 1, 75), (3350, 120, -1, 140), (3950, 55, -1, 90), (4450, 420, 1, 280),
]

BASE_SETUP_IMPERIAL = {
    "TiresAero": {
        "TireType": {"TireType": "Dry"},
        "LeftFront": {"StartingPressure": "24.0 psi", "LastHotPressure": "24.0 psi", "LastTempsOMI": "112F, 112F, 112F", "TreadRemaining": "100%, 100%, 100%"},
        "LeftRear": {"StartingPressure": "24.0 psi", "LastHotPressure": "24.0 psi", "LastTempsOMI": "112F, 112F, 112F", "TreadRemaining": "100%, 100%, 100%"},
        "RightFront": {"StartingPressure": "24.0 psi", "LastHotPressure": "24.0 psi", "LastTempsIMO": "112F, 112F, 112F", "TreadRemaining": "100%, 100%, 100%"},
        "RightRear": {"StartingPressure": "24.0 psi", "LastHotPressure": "24.0 psi", "LastTempsIMO": "112F, 112F, 112F", "TreadRemaining": "100%, 100%, 100%"},
        "AeroBalanceCalc": {"FrontRhAtSpeed": '1.693"', "RearRhAtSpeed": '1.772"', "RearWingAngle": "6.5 degrees", "FrontDownforce": "38.8%"},
    },
    "Chassis": {
        "FrontBrakes": {"ArbBlades": "4", "TotalToeIn": "-0.122 in", "BrakePedalRatio": "4.67", "BrakePads": "Medium friction"},
        "InCarAdjustments": {"BrakePressureBias": "54.0%", "AbsSetting": "3 (ABS)", "TractionControlSetting": "3 (T/C)", "DisplayPage": "Race", "CrossWeight": "50.0%"},
        "LeftFront": {"CornerWeight": "711 lbs", "RideHeight": "2.009 in", "BumpRubberGap": "0.383 in", "SpringRate": "599 lbs/in", "Camber": "-3.9 deg"},
        "RightFront": {"CornerWeight": "711 lbs", "RideHeight": "2.009 in", "BumpRubberGap": "0.383 in", "SpringRate": "599 lbs/in", "Camber": "-3.9 deg"},
        "LeftRear": {"CornerWeight": "893 lbs", "RideHeight": "2.417 in", "BumpRubberGap": "2.072 in", "SpringRate": "1142 lbs/in", "Camber": "-3.5 deg", "ToeIn": "+0.061 in"},
        "RightRear": {"CornerWeight": "893 lbs", "RideHeight": "2.417 in", "BumpRubberGap": "2.072 in", "SpringRate": "1142 lbs/in", "Camber": "-3.5 deg", "ToeIn": "+0.061 in"},
        "Rear": {"FuelLevel": "13.7 gal", "ArbBlades": "2", "RearWingAngle": "6.5 degrees"},
        "GearsDifferential": {"GearStack": "FIA", "FrictionFaces": "8", "DiffPreload": "74 ft-lbf"},
    },
    "Dampers": {
        "FrontDampers": {"LowSpeedCompressionDamping": "5 clicks", "HighSpeedCompressionDamping": "0 clicks", "LowSpeedReboundDamping": "5 clicks", "HighSpeedReboundDamping": "5 clicks"},
        "RearDampers": {"LowSpeedCompressionDamping": "5 clicks", "HighSpeedCompressionDamping": "0 clicks", "LowSpeedReboundDamping": "5 clicks", "HighSpeedReboundDamping": "7 clicks"},
    },
}


EXTRA_BALANCE: dict = {}  # só para testes: soma graus a zonas (fase, classe)


def balance_from_setup(setup: dict) -> dict:
    """Equilíbrio do carro virtual (graus, positivo = subviragem) por fase e classe."""
    ch = setup["Chassis"]
    arb_f = int(ch["FrontBrakes"]["ArbBlades"])
    arb_r = int(ch["Rear"]["ArbBlades"])
    bias = float(ch["InCarAdjustments"]["BrakePressureBias"].rstrip("%"))
    wing = float(ch["Rear"]["RearWingAngle"].split()[0])
    tc = int(ch["InCarAdjustments"]["TractionControlSetting"].split()[0])
    # Corvette: lâmina 6 = mais macia. Mais macia à frente = menos subviragem.
    d_f = (arb_f - 4)  # + = mais macia
    d_r = (arb_r - 2)
    b = {
        ("entrada", "lenta"): 0.1 + 0.15 * (bias - 54.0) - 0.1 * d_f + 0.1 * d_r,
        ("meio", "lenta"): 0.95 - 0.38 * d_f + 0.3 * d_r,
        ("saida", "lenta"): -0.25 - 0.2 * d_f + 0.3 * d_r + 0.08 * (tc - 3),
        ("entrada", "media"): 0.1 - 0.06 * d_f,
        ("meio", "media"): 0.25 - 0.25 * d_f + 0.2 * d_r,
        ("saida", "media"): 0.0 - 0.1 * d_f + 0.15 * d_r,
        ("entrada", "rapida"): 0.2 + 0.12 * (wing - 6.5),
        ("meio", "rapida"): 0.45 + 0.3 * (wing - 6.5) - 0.12 * d_f,
        ("saida", "rapida"): 0.2 + 0.2 * (wing - 6.5),
    }
    for k, v in EXTRA_BALANCE.items():
        b[k] = b[k] + v
    return b


def _curv(d):
    k = 0.0
    for apex, R, sgn, arc in CORNERS:
        x = (d - apex) / (arc / 2)
        if abs(x) < 1.6:
            k += sgn / R * math.exp(-x * x * 1.6)
    return k


def _cls(R):
    v = math.sqrt(1.55 * 9.81 * R * (1 + R / 900))
    return "lenta" if v < 120 / 3.6 else ("media" if v < 170 / 3.6 else "rapida")


def simulate_lap(setup, rng, lap_n, aggressive_corners=(3, 7), fuel0=50.0):
    bal = balance_from_setup(setup)
    wing = float(setup["Chassis"]["Rear"]["RearWingAngle"].split()[0])
    # plano de velocidades: ápex limitado pelo equilíbrio (subviragem e sobreviragem custam)
    plan = []
    events = []
    for ci, (apex, R, sgn, arc) in enumerate(CORNERS):
        cl = _cls(R)
        aero = 1 + R / 900 * (1 + 0.04 * (wing - 6.5))
        cost = 1 - 0.022 * abs(bal[("meio", cl)]) - 0.012 * abs(bal[("entrada", cl)])
        v_ap = math.sqrt(1.55 * 9.81 * R * aero) * cost * rng.uniform(0.985, 1.005)
        aggressive = (ci + 1) in aggressive_corners and rng.random() < 0.5
        thr_rate = rng.uniform(5.0, 7.0) if aggressive else rng.uniform(1.4, 2.0)
        plan.append((apex, v_ap, cl, sgn, R, arc, thr_rate, aggressive))
    vmax = 78.0 * (1 - 0.02 * (wing - 6.5))

    # perfil de velocidade: limite de travagem/aceleração para trás e para a frente
    n = int(TRACK_LEN / 2) + 1
    ds = TRACK_LEN / (n - 1)
    vlim = [vmax] * n
    for apex, v_ap, *_ in plan:
        i = int(apex / ds)
        half = max(8, int(arc / 4 / ds))
        for k in range(max(0, i - half), min(n, i + 3)):
            vlim[k] = min(vlim[k], v_ap)
    v = vlim[:]
    for i in range(1, n):  # aceleração
        a = 7.0 * (1 - (v[i - 1] / vmax) ** 2) + 0.3
        v[i] = min(v[i], math.sqrt(v[i - 1] ** 2 + 2 * a * ds))
    for i in range(n - 2, -1, -1):  # travagem
        v[i] = min(v[i], math.sqrt(v[i + 1] ** 2 + 2 * 15.5 * ds))
    v[0] = min(v[0], v[-1])

    frames = []
    t, d = 0.0, 0.0
    fuel = fuel0
    thr_prev = 1.0
    gear_top = [0, 18, 28, 38, 49, 61, 72, 200]
    gear = 4
    x = z = yaw = 0.0
    while d < TRACK_LEN:
        i = min(n - 1, int(d / ds))
        vi = v[i]
        vn = v[min(n - 1, i + 1)]
        acc = (vn * vn - vi * vi) / (2 * ds)
        kappa = _curv(d)
        # fase e corner mais próximo
        ci = min(range(len(plan)), key=lambda c: abs(plan[c][0] - d))
        apex, v_ap, cl, sgn, R, arc, thr_rate, aggressive = plan[ci]
        before = d < apex
        if acc < -1.0:
            brake, throttle = min(1.0, -acc / 15.5 * 0.92), 0.0
        elif (before and apex - d < arc / 2) or abs(d - apex) < 6:
            brake, throttle = 0.0, 0.15
        else:
            throttle = min(1.0, max(thr_prev, 0.15) + thr_rate * DT) if abs(d - apex) < arc else 1.0
            brake = 0.0
        if acc > -1.0 and (vi >= 0.99 * vmax or (acc > 0.5 and (before or thr_prev >= 1.0))):
            brake, throttle = 0.0, 1.0  # ainda a ganhar velocidade ou já à máxima: a curva faz-se a fundo
        thr_prev = throttle
        ay = vi * vi * kappa
        peak = v_ap * v_ap / R
        load = min(1.0, abs(ay) / max(peak, 1))
        phase = "entrada" if before and abs(d - apex) > 6 else ("meio" if (abs(d - apex) <= 6 or throttle < 0.3) else "saida")
        res = bal[(phase, cl)] if abs(kappa) > 1 / 900 else 0.0
        if phase == "saida" and aggressive:
            res -= 1.6  # piloto abre o acelerador de repente: traseira sai
        res_rad = math.radians(res) * load ** 2
        delta = L * kappa + K_US * ay + res_rad * (1 if kappa >= 0 else -1)
        swa = RATIO * delta + rng.gauss(0, 0.004)
        r = vi * kappa
        beta = 0.0
        if res < -0.5 and load > 0.6:
            beta = math.radians(-res * 3.0) * load * (1 if kappa > 0 else -1)
        thr_f = throttle * (0.75 if (aggressive and phase == "saida" and throttle > 0.3) else 1.0)
        while gear < 7 and vi > gear_top[gear] * 0.97:
            gear += 1
        while gear > 1 and vi < gear_top[gear - 1] * 0.6:
            gear -= 1
        rpm = 8000 * min(1.0, vi / gear_top[gear])
        abs_on = 1.0 if brake > 0.85 and rng.random() < 0.3 else 0.0
        yaw += r * DT
        x += vi * math.cos(yaw) * DT
        z += vi * math.sin(yaw) * DT
        fuel -= (0.003 + 0.028 * throttle) * DT
        frames.append({
            "t": t, "lap": lap_n, "dist": d, "speed": vi, "throttle": throttle, "brake": brake,
            "thr_f": thr_f, "brk_f": brake, "steer": swa / STEER_MAX, "gear": gear, "rpm": rpm,
            "lat_acc": ay, "long_acc": acc, "vert_acc": 9.81, "yaw_rate": r, "vlat": vi * math.sin(beta), "vlong": vi * math.cos(beta),
            "x": x, "z": z, "fuel": fuel, "sector": 1, "ok": True, "abs_on": abs_on,
        })
        d += max(vi, 5) * DT
        t += DT
    return frames, t, fuel


def _rival_rows(setup, seed, t0, t_end, idx):
    """Linha do tempo (tempo de sessão, carIdx, distância, superfície) de um carro virtual."""
    rng = random.Random(seed)
    rows, t = [], t0
    k = 0
    while t < t_end:
        frames, lt, _ = simulate_lap(setup, rng, k + 1, aggressive_corners=())
        for f in frames[::6]:
            rows.append((round(t + f["t"], 3), idx, round(f["dist"], 2), 3))
        t += lt
        k += 1
    return rows


RIVALS = [  # (carIdx, asa, desvio em s face a ti): 3 com menos asa (mais rápidos em reta), 1 igual a ti
    (3, "4.0 degrees", 28.0), (7, "4.0 degrees", 52.0), (11, "4.5 degrees", -31.0), (14, "6.5 degrees", 70.0),
]


def run_stint(root: Path, setup: dict, start: datetime, n_laps: int, seed: int, temps=None, session_t0: float = 0.0, rivals=True,
              cond=None):
    """Grava um stint com este setup no formato do gravador (com o setup em cada volta)."""
    from .params import read_setup, setup_hash, to_path_dict, to_raw_dict

    rng = random.Random(seed)
    params = read_setup(setup)
    raw = to_raw_dict(params)
    h = setup_hash(params)
    stamp = start.strftime("%Y-%m-%dT%H:%M:%S")
    fuel = 50.0
    T = session_t0
    riv_rows = []
    if rivals:
        for ci, wing, off in RIVALS:
            rs = set_value(BASE_SETUP_IMPERIAL, "Chassis.Rear.RearWingAngle", wing)
            riv_rows += _rival_rows(rs, seed * 100 + ci, T + off - 200, T + n_laps * 110 + 200, ci)
        riv_rows.sort()
    drivers = {str(ci): {"car": "Chevrolet Corvette Z06 GT3.R", "class": "GT3"} for ci, _, _ in RIVALS}
    for k in range(n_laps):
        frames, lt, fuel = simulate_lap(setup, rng, k + 1, fuel0=fuel)
        for f in frames:
            f["t"] += T
        meta = {"sim": "iRacing", "car": "Chevrolet Corvette Z06 GT3.R", "car_class": "GT3", "track": "Pista virtual (teste)",
                "track_length": TRACK_LEN, "max_rpm": 8000, "shift_light_rpm": 7700, "aids": {"abs": True, "tc": True, "bias": True},
                "lap_time": round(lt, 3), "valid": True, "lap_number": k + 2, "lap_index": k + 1, "recorded_at": stamp,
                "samples": len(frames), "demo": True, "setup": raw, "setup_hash": h, "setup_paths": to_path_dict(params),
                "steer_max": STEER_MAX, "cond": dict(cond or {"air_c": 22.0, "track_c": 31.0, "wetness": 1.0, "rain_pct": 0.0, "declared_wet": 0.0})}
        rows = [r for r in riv_rows if T <= r[0] < T + lt]
        if rows:
            meta["rivals"] = drivers
        save_lap(root, meta, frames, rivals=rows or None)
        T += lt
    return h


def set_value(setup: dict, path: str, value: str) -> dict:
    import copy
    s = copy.deepcopy(setup)
    node = s
    keys = path.split(".")
    for k in keys[:-1]:
        node = node[k]
    node[keys[-1]] = value
    return s


def generate(root: Path) -> list[str]:
    """Stint 1 com o setup base; stint 2 com a barra dianteira 1 clique mais macia (4 -> 5)."""
    start = datetime(2026, 12, 20, 21, 0, 0)
    h1 = run_stint(root, BASE_SETUP_IMPERIAL, start, 10, 11)
    s2 = set_value(BASE_SETUP_IMPERIAL, "Chassis.FrontBrakes.ArbBlades", "5")
    h2 = run_stint(root, s2, start + timedelta(minutes=25), 10, 12, session_t0=1500.0,
                   cond={"air_c": 22.5, "track_c": 33.0, "wetness": 1.0, "rain_pct": 0.0, "declared_wet": 0.0})
    return [h1, h2]
