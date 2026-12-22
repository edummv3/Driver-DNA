"""Diagnóstico do comportamento do carro a partir da telemetria de um stint.

Ideia central: separar o que o CARRO faz do que o PILOTO faz.

1. Comportamento do carro (subviragem / sobreviragem)
   Para cada instante calcula-se o ângulo de subviragem, a medida clássica da
   dinâmica do veículo:

       ângulo de subviragem = ângulo das rodas dado pelo volante
                              - ângulo que bastaria para a curva (distância entre eixos x curvatura)

   A curvatura real vem do próprio carro: velocidade de rotação (YawRate) a
   dividir pela velocidade. A desmultiplicação da direção não vem no SDK, por
   isso é estimada pelos próprios dados (regressão nas zonas de curva estável,
   onde o carro está longe do limite). Com isso obtém-se:
     - o gradiente de subviragem do carro (graus por g), e
     - o resíduo perto do limite: positivo = a frente satura primeiro
       (subviragem), negativo = a traseira satura primeiro (sobreviragem).
   O resíduo é medido por curva e por fase (entrada, meio, saída) e separado
   por curvas lentas, médias e rápidas, porque cada zona responde a ajustes
   diferentes (mecânico vs aerodinâmico).

2. Condução do piloto
   Em cada passagem medem-se as entradas do piloto que podem causar o mesmo
   sintoma: velocidade de entrada acima da tua melhor passagem, travão ainda
   aplicado a virar (trail braking), rapidez a abrir o acelerador, acelerador
   no ápex. Se o sintoma acompanha uma destas entradas de volta para volta, a
   causa é sobretudo a condução e a app diz-to em vez de mexer no setup.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..pistas import nome

G = 9.81
TROCA_S = 0.4  # antes de a rotação trocar de lado, o volante já vai para a curva seguinte (chicanes)
AQUECE = 2  # primeiras voltas de cada saída das boxes, com os pneus ainda frios (decisão do Eduardo, 20/12/2026)
PHASES = ("entrada", "meio", "saida")
CLASSES = ("lenta", "media", "rapida")
CLASS_PT = {"lenta": "curvas lentas (<120 km/h)", "media": "curvas médias (120-170 km/h)", "rapida": "curvas rápidas (>170 km/h)"}
PHASE_PT = {"entrada": "entrada", "meio": "meio da curva", "saida": "saída"}
V_LOW, V_HIGH = 120 / 3.6, 170 / 3.6

# Limiares provisórios (graus de ângulo na roda). A afinar com voltas reais.
THR = dict(
    resid=0.35,  # resíduo médio que conta como sintoma
    consist=0.5,  # fração de passagens com o sintoma
    os_event_rate=0.25,  # fração de passagens com contra-brecagem / deriva
    beta_os=4.5,  # graus de deriva que contam como traseira a sair
    counter=0.25,  # graus na roda de contra-brecagem
)


PISO_GRAUS, PISO_TAXA = 0.05, 0.1  # variação mínima entre voltas: duas iguais por acaso não são certeza


def t975(gl: int) -> float:
    """t de Student a 97,5%: quanto se alarga a dúvida quando há poucas voltas."""
    tab = (12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23)
    return math.inf if gl < 1 else tab[gl - 1] if gl <= len(tab) else 1.96 + 2.6 / gl


def duvida(por_volta, piso: float) -> tuple[float, float]:
    """(média, dúvida para cada lado) de um valor medido volta a volta. É isto que substitui um número fixo de voltas:
    um efeito grande que se repete prova-se depressa; um pequeno ou irregular precisa de mais voltas."""
    x = np.asarray([v for v in por_volta if math.isfinite(v)], float)
    if len(x) < 2:
        return (float(x[0]) if len(x) else math.nan), math.inf
    return float(x.mean()), t975(len(x) - 1) * max(float(x.std(ddof=1)), piso) / math.sqrt(len(x))


def _por_volta(passes, f) -> list[float]:
    """Mediana (ou média, nos sim/não) de f em cada volta."""
    voltas: dict = {}
    for p in passes:
        v = f(p)
        if v is not None and math.isfinite(v):
            voltas.setdefault(p.lap, []).append(v)
    return [float(np.mean(v) if set(v) <= {0.0, 1.0} else np.median(v)) for v in voltas.values()]


def _smooth(x: np.ndarray, n: int) -> np.ndarray:
    if n <= 1 or len(x) < n:
        return x
    k = np.ones(n) / n
    return np.convolve(x, k, mode="same")


def _spearman(a, b) -> float:
    a, b = np.asarray(a, float), np.asarray(b, float)
    ok = np.isfinite(a) & np.isfinite(b)
    a, b = a[ok], b[ok]
    if len(a) < 6 or np.std(a) == 0 or np.std(b) == 0:
        return math.nan
    ra = np.argsort(np.argsort(a))
    rb = np.argsort(np.argsort(b))
    return float(np.corrcoef(ra, rb)[0, 1])


@dataclass
class SteerModel:
    a: float  # unidades de volante por radiano de ângulo na roda (inclui o sinal)
    b: float
    c: float  # desvio do zero do volante
    r2: float
    n: int

    @property
    def ok(self) -> bool:
        return self.n >= 200 and self.r2 >= 0.6 and abs(self.a) > 1e-6

    @property
    def gradient_deg_per_g(self) -> float:
        return math.degrees(self.b / self.a * G) if self.ok else math.nan


def fit_steer(laps, L: float, ratio: float | None = None) -> SteerModel:
    """Modelo da direção. 'ratio' é a desmultiplicação, se for conhecida para o carro.

    Em pista, curvatura e aceleração lateral andam juntas e a regressão não separa bem
    a desmultiplicação do gradiente: sem 'ratio' o resultado salta de stint para stint.
    """
    smax = float(laps[0].meta.get("steer_max") or 0.0) if laps else 0.0
    a_fixo = ratio / smax if ratio and smax > 0 else None
    X, y = [], []
    for lap in laps:
        d = lap.data
        v = d["speed"]
        r = d["yaw_rate"]
        st = d["steer"]
        ay = v * r
        dt = np.gradient(d["t"])
        day = np.gradient(_smooth(ay, 5)) / np.maximum(dt, 1e-3)
        m = (v > 15) & (np.abs(ay) > 2.5) & (np.abs(ay) < 0.5 * np.nanpercentile(np.abs(ay), 99)) & (np.abs(day) < 8)
        m &= d["brake"] < 0.05
        kappa = r / np.maximum(v, 5)
        X.append(np.column_stack([L * kappa[m], ay[m], np.ones(m.sum())]))
        y.append(st[m])
    if not X:
        return SteerModel(0, 0, 0, 0, 0)
    X = np.vstack(X)
    y = np.concatenate(y)
    if len(y) < 50:
        return SteerModel(0, 0, 0, 0, len(y))
    keep = np.ones(len(y), bool)
    for _ in range(2):
        if a_fixo is not None:
            bc, *_ = np.linalg.lstsq(X[keep][:, 1:], y[keep] - a_fixo * X[keep][:, 0], rcond=None)
            coef = np.array([a_fixo, *bc])
        else:
            coef, *_ = np.linalg.lstsq(X[keep], y[keep], rcond=None)
        res = y - X @ coef
        s = np.std(res[keep]) or 1e-9
        keep = np.abs(res) < 3 * s
    pred = X[keep] @ coef
    ss = np.sum((y[keep] - y[keep].mean()) ** 2) or 1e-9
    r2 = 1 - np.sum((y[keep] - pred) ** 2) / ss
    return SteerModel(float(coef[0]), float(coef[1]), float(coef[2]), float(r2), int(keep.sum()))


@dataclass
class Pass:
    corner: int
    lap: int
    cls: str
    apex_speed: float
    apex_dist: float = math.nan
    resid: dict = field(default_factory=dict)  # fase -> graus (positivo = subviragem)
    os_event: dict = field(default_factory=dict)  # fase -> bool
    beta_max: dict = field(default_factory=dict)
    entry_speed: float = math.nan
    speed_excess: float = math.nan  # m/s acima da melhor passagem nesta curva
    trail: float = math.nan  # pressão de travão no início da viragem (0-1)
    brake_peak: float = math.nan
    abs_share: float = math.nan
    thr_rate: float = math.nan  # 1/s
    thr_apex: float = math.nan
    tc_share: float = math.nan
    seg_time: float = math.nan
    kerb: float = math.nan  # pico de velocidade de amortecedor (m/s), se houver
    corrections: int = 0


@dataclass
class Symptom:
    key: str  # "US_meio_lenta"
    kind: str  # "US" / "OS"
    phase: str
    cls: str
    severity: float  # graus (sempre positivo)
    consistency: float  # 0-1
    n: int
    corners: list
    driver_share: float  # 0-1: quanto se explica pela condução
    driver_cause: str = ""  # texto curto
    corr: float = math.nan

    @property
    def label(self) -> str:
        what = "Subviragem" if self.kind == "US" else "Sobreviragem"
        where = {"entrada": "na entrada", "meio": "no meio", "saida": "na saída"}[self.phase]
        return f"{what} {where} das {CLASS_PT[self.cls]}"


@dataclass
class Diagnosis:
    car: str
    track: str
    laps_used: int
    steer: SteerModel
    passes: list
    balance: dict  # (fase, classe) -> resíduo mediano (graus), positivo = subviragem
    os_rate: dict  # (fase, classe) -> fração de passagens com evento de sobreviragem
    counts: dict
    symptoms: list
    style: dict
    braking: dict
    traction: dict
    kerbs: dict
    speed: dict
    aero: dict
    corners: list  # resumo por curva
    warnings: list
    nomes: dict = field(default_factory=dict)  # número da curva -> nome
    fugas: list = field(default_factory=list)  # vezes em que a traseira se foi (despistes)
    anuladas: list = field(default_factory=list)  # o que correu mal nas voltas anuladas
    por_confirmar: list = field(default_factory=list)  # sintomas vistos que ainda não se repetem o suficiente: não mudam o setup
    por_medir: list = field(default_factory=list)  # (fase, tipo de curva) com dúvida a mais para dizer se está bem ou mal
    repete: dict = field(default_factory=dict)  # se a tração, a travagem e os corretores se repetem de volta para volta

    def onde(self, cs) -> str:
        """'na 1.ª chicane e na Roggia' em texto simples, ou os números se a pista não tiver nomes."""
        cs = list(cs)
        xs = list(dict.fromkeys(self.nomes.get(c) or f"curva {c}" for c in cs))[:6]
        return xs[0] if len(xs) == 1 else (", ".join(xs[:-1]) + f" e {xs[-1]}" if xs else "")


def voltas_usadas(laps) -> list:
    """Voltas limpas que contam para o tempo e para o equilíbrio: sem as de aquecer pneus, se sobrarem 2."""
    ok = sorted((l for l in laps if l.meta.get("valid", True)), key=lambda l: (l.meta.get("recorded_at", ""), l.meta.get("lap_index", 0)))
    # 'volta_stint' conta desde a saída das boxes; as voltas antigas só têm 'lap_index' (desde que o gravador abriu)
    q = quentes(ok)
    return q if len(q) >= 2 else ok


def quentes(laps) -> list:
    return [l for l in laps if l.meta.get("volta_stint", l.meta.get("lap_index", AQUECE + 1)) > AQUECE]


def centros(laps) -> list[float]:
    """Posição das curvas (m), comum a todos os stints que se comparam."""
    pos = []
    for l in laps:
        d = l.data
        kap = _smooth(np.abs(d["yaw_rate"]) / np.maximum(d["speed"], 5), 9)
        pos.append([float(d["dist"][i + int(np.argmax(kap[i:j + 1]))]) for i, j in _corner_segments(d)])
    return _cluster_apexes(pos)


DESPISTE_BETA = 10.0  # graus de deriva: a traseira foi-se mesmo, não é uma correção pequena


def despistes(laps) -> list[dict]:
    """Vezes em que a traseira se foi, em TODAS as voltas: as que acabam em pião são inválidas e o resto da análise não as vê."""
    out = []
    for l in laps:
        d = l.data
        if "vlat" not in d or "vlong" not in d:
            continue
        beta = np.abs(np.degrees(np.arctan2(d["vlat"], np.maximum(np.abs(d["vlong"]), 1))))
        q = np.flatnonzero((beta > DESPISTE_BETA) & (d["speed"] > 12))
        if not len(q):
            continue
        for p in np.split(q, np.flatnonzero(np.diff(d["t"][q]) > 5.0) + 1):
            # o pé no pedal antes de começar a fugir diz a fase; depois o piloto já está a tentar salvar
            i = p[0]
            a = max(0, int(np.searchsorted(d["t"], d["t"][i] - 0.5)))
            kmh = float(d["speed"][i]) * 3.6
            fase = "entrada" if d["brake"][a] > 0.05 else "saida" if d["throttle"][a] > 0.3 else "meio"
            out.append({"m": float(d["dist"][i]), "kmh": kmh, "fase": fase, "cls": "lenta" if kmh < 120 else "rapida" if kmh > 170 else "media",
                        "beta": float(beta[p].max())})
    return out


def junta_despistes(diag: Diagnosis, fugas: list[dict], n_voltas: int) -> None:
    """Com 2 ou mais, a traseira solta manda: entra no diagnóstico e tapa o 'sai de frente' das mesmas curvas."""
    if len(fugas) < 2 or diag is None:
        return
    zonas: dict = {}
    for f in fugas:
        zonas.setdefault((f["fase"], f["cls"]), []).append(f)
    cls = {c for _, c in zonas}
    diag.symptoms = [s for s in diag.symptoms if s.cls not in cls]
    novos = []
    for (ph, cl), fs in zonas.items():
        perto = {min(diag.corners, key=lambda c: abs(c["apex_m"] - f["m"]))["n"] for f in fs} if diag.corners else set()
        novos.append(Symptom(key=f"OS_{ph}_{cl}", kind="OS", phase=ph, cls=cl, severity=min(15.0, float(np.median([f["beta"] for f in fs]))),
                             consistency=min(1.0, len(fs) / max(1, n_voltas)), n=len(fs), corners=sorted(perto), driver_share=0.0))
        diag.balance[(ph, cl)] = -1.0
    diag.symptoms = sorted(novos, key=lambda s: -s.severity * s.consistency) + diag.symptoms
    diag.fugas = fugas
    diag.warnings.append(f"A traseira fugiu {len(fugas)} vezes em {n_voltas} voltas. Primeiro prende-se a traseira; a velocidade vem depois.")


def anuladas(laps, track: str = "", track_length: float = 0.0) -> list[dict]:
    """O que correu mal nas voltas anuladas, comparando com as limpas do mesmo stint, metro a metro.

    Onde a volta começa a perder velocidade (mais de 10 km/h abaixo das limpas) e o que o carro fazia nos 200 m antes:
    'traseira' (o carro de lado mais do que nas limpas), 'frente' (mais volante e menos aderência lateral: sai de frente),
    'limites' (anulada sem perder velocidade: passou os limites da pista) ou 'outro'. Os tempos destas voltas não contam."""
    from ..pistas import nome

    limpas = [l for l in laps if l.meta.get("valid", True) and "vlat" in l.data]
    if len(limpas) < 2:
        return []
    TL = track_length or float(limpas[0].meta.get("track_length") or max(float(l.data["dist"].max()) for l in limpas))
    grid = np.arange(0.0, TL, 5.0)

    def em(l, y):
        o = np.argsort(l.data["dist"])
        return np.interp(grid, l.data["dist"][o], np.asarray(y, float)[o])

    def beta(l):
        return np.degrees(np.arctan2(l.data["vlat"], np.maximum(np.abs(l.data["vlong"]), 1)))

    ref = {k: np.median([em(l, l.data[k]) for l in limpas], axis=0) for k in ("speed", "steer", "lat_acc")}
    bref = np.median([em(l, beta(l)) for l in limpas], axis=0)
    out = []
    for l in laps:
        if l.meta.get("valid", True) or l.meta.get("motivo") == "boxes" or "vlat" not in l.data:
            continue
        v = em(l, l.data["speed"])
        q = np.flatnonzero((ref["speed"] - v) * 3.6 > 10)
        if not len(q):
            out.append({"volta": l.meta.get("lap_number"), "motivo": l.meta.get("motivo"), "tipo": "limites", "m": None, "curva": "", "kmh": None})
            continue
        i0 = int(q[0])
        seg = slice(max(0, i0 - 40), i0 + 1)
        db = float(np.max(np.abs(em(l, beta(l))[seg]) - np.abs(bref[seg])))
        dst = float(np.max(np.abs(em(l, l.data["steer"])[seg]) - np.abs(ref["steer"][seg])))
        dla = float(np.min(np.abs(em(l, l.data["lat_acc"])[seg]) - np.abs(ref["lat_acc"][seg])))
        tipo = "traseira" if db > 4 else "frente" if dst > 0.08 and dla < -1 else "outro"
        m = float(grid[i0])
        out.append({"volta": l.meta.get("lap_number"), "motivo": l.meta.get("motivo"), "tipo": tipo, "m": m,
                    "curva": nome(track, TL, m) if track else "", "kmh": float(v[i0] * 3.6)})
    return out


def junta_anuladas(diag: Diagnosis, eps: list[dict]) -> None:
    """Põe no diagnóstico o que as voltas anuladas mostram (sem mexer nos tempos)."""
    if diag is None or not eps:
        return
    diag.anuladas = eps
    txt = {"traseira": "a traseira fugiu", "frente": "o carro saiu de frente", "outro": "perdeste tempo"}
    por = {}
    for e in eps:
        if e["tipo"] != "limites":
            por.setdefault((e["tipo"], e["curva"] or f"{e['m']:.0f} m"), []).append(e)
    partes = [f"{txt[t]} {'na ' + c if not c.endswith(' m') else 'aos ' + c} ({len(es)}x, a ~{np.median([e['kmh'] for e in es]):.0f} km/h)"
              for (t, c), es in sorted(por.items(), key=lambda kv: -len(kv[1]))]
    lim = sum(e["tipo"] == "limites" for e in eps)
    if partes:
        diag.warnings.append("Nas voltas anuladas: " + "; ".join(partes) + ".")
    if lim:
        diag.warnings.append(f"{lim} volta{'s' if lim > 1 else ''} anulada{'s' if lim > 1 else ''} sem perder tempo: passaste os limites da pista. Isso é traçado, não setup.")


def _corner_segments(d: dict, ay_thr: float = 4.0, min_s: float = 0.6):
    """Zonas de curva pela aceleração lateral cinemática (velocidade x rotação)."""
    t = d["t"]
    ay = _smooth(d["speed"] * d["yaw_rate"], 9)
    sgn = np.sign(ay)
    m = np.abs(ay) > ay_thr
    segs = []
    i, n = 0, len(t)
    while i < n:
        if not m[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and m[j + 1] and sgn[j + 1] == sgn[i]:
            j += 1
        if t[j] - t[i] >= min_s:
            segs.append((i, j))
        i = j + 1
    # junta pedaços da mesma curva separados por pouco tempo
    merged = []
    for s in segs:
        if merged and t[s[0]] - t[merged[-1][1]] < 0.35 and sgn[s[0]] == sgn[merged[-1][0]]:
            merged[-1] = (merged[-1][0], s[1])
        else:
            merged.append(s)
    return merged


def _cluster_apexes(apex_lists, tol=60.0):
    allp = sorted(a for lst in apex_lists for a in lst)
    if not allp:
        return []
    groups = [[allp[0]]]
    for a in allp[1:]:
        if a - groups[-1][-1] < tol:
            groups[-1].append(a)
        else:
            groups.append([a])
    n_laps = len(apex_lists)
    return [float(np.median(g)) for g in groups if len(g) >= max(2, 0.5 * n_laps)]


def analyse_stint(laps, L: float = 2.7, max_rpm: float = 0.0, steer: SteerModel | None = None,
                  centres: list | None = None) -> Diagnosis | None:
    """laps: voltas válidas do mesmo carro, pista e setup.

    'steer' é o modelo da direção comum a todos os stints que se vão comparar: com uma
    referência por stint, a diferença entre referências parece uma mudança do carro.
    """
    laps = [l for l in laps if l.meta.get("valid", True)]
    warnings = []
    if len(laps) < 2:  # com uma só não se sabe se alguma coisa se repete
        return None
    laps = voltas_usadas(laps)
    frio = len(quentes(laps)) < 2  # só voltas de aquecimento: vê-se, mas não prova nada
    meta = laps[0].meta
    sm = steer if steer is not None else fit_steer(laps, L)
    if not sm.ok:
        warnings.append("Não foi possível estimar a direção com confiança (poucas curvas estáveis). O equilíbrio é indicativo.")

    seg_info = []
    for lap in laps:
        d = lap.data
        segs = _corner_segments(d)
        apexes = []
        kap = _smooth(np.abs(d["yaw_rate"]) / np.maximum(d["speed"], 5), 9)
        for i, j in segs:
            # ápex = ponto de maior curvatura (mais robusto do que a velocidade mínima,
            # que em curvas longas é um patamar)
            k = i + int(np.argmax(kap[i:j + 1]))
            apexes.append((float(d["dist"][k]), i, j, k))
        seg_info.append(apexes)
    centres = centres or _cluster_apexes([[a[0] for a in s] for s in seg_info])

    passes: list[Pass] = []
    for li, (lap, apexes) in enumerate(zip(laps, seg_info)):
        d = lap.data
        t, v, r, st = d["t"], d["speed"], d["yaw_rate"], d["steer"]
        brk, thr = d["brake"], d["throttle"]
        thr_f = d.get("thr_f", thr)
        kappa = r / np.maximum(v, 5)
        ay = v * r
        if sm.ok:
            rw = (st - sm.c) / sm.a  # ângulo nas rodas (rad)
            ua = (rw - L * kappa) * np.sign(kappa)  # positivo = subviragem
            resid = np.degrees(ua - (sm.b / sm.a) * np.abs(ay))
            counter = np.degrees(rw * np.sign(kappa))  # negativo = volante ao contrário da curva
        else:
            resid = np.full(len(t), math.nan)
            counter = np.zeros(len(t))
        beta = np.degrees(np.arctan2(d["vlat"], np.maximum(np.abs(d["vlong"]), 1.0)))
        shock = None
        sv = [d[k] for k in ("lf_shock_vel", "rf_shock_vel", "lr_shock_vel", "rr_shock_vel") if k in d]
        if sv:
            shock = np.max(np.abs(np.vstack(sv)), axis=0)
        for dist_apex, i, j, k in apexes:
            cn = next((ci + 1 for ci, c in enumerate(centres) if abs(c - dist_apex) < 60), None)
            if cn is None:
                continue
            # zona de travagem antes da viragem
            b0 = i
            while b0 > 0 and (brk[b0 - 1] > 0.05 or t[i] - t[b0 - 1] < 0.15) and t[i] - t[b0 - 1] < 5:
                b0 -= 1
            vapex = float(v[k])
            cls = "lenta" if vapex < V_LOW else ("media" if vapex < V_HIGH else "rapida")
            p = Pass(corner=cn, lap=li, cls=cls, apex_speed=vapex, apex_dist=float(dist_apex))
            p.entry_speed = float(v[i])
            p.seg_time = float(t[j] - t[b0])
            idx = np.arange(i, j + 1)
            near_apex = np.abs(t[idx] - t[k]) < 0.35
            phase = np.where(idx < k, 0, 2)
            phase = np.where(near_apex, 1, phase)
            phase = np.where((idx >= k) & (thr[idx] < 0.3), 1, phase)
            peak = np.max(np.abs(ay[idx])) or 1.0
            hi = np.abs(ay[idx]) >= 0.6 * peak
            # Numa chicane o volante troca de lado antes do carro: isso não é a traseira a fugir.
            troca = np.flatnonzero(np.sign(r[k:]) != np.sign(r[k]))
            antes = t[idx] < t[k + troca[0]] - TROCA_S if len(troca) else np.ones(len(idx), bool)
            for pi, ph in enumerate(PHASES):
                sel = (phase == pi) & hi & (antes | (pi < 2))
                if sel.sum() >= 3:
                    p.resid[ph] = float(np.nanmean(resid[idx][sel]))
                selp = (phase == pi) & antes
                if selp.sum() >= 3:
                    bm = float(np.max(np.abs(beta[idx][selp])))
                    p.beta_max[ph] = bm
                    cs = float(np.min(counter[idx][selp]))
                    p.os_event[ph] = bool(cs < -THR["counter"] or (bm > THR["beta_os"] and p.resid.get(ph, 0) < -THR["resid"]))
            # entradas do piloto
            p.trail = float(brk[i])
            bz = slice(b0, i + 1)
            p.brake_peak = float(np.max(brk[bz])) if i > b0 else 0.0
            if "abs_on" in d and i > b0:
                on = brk[bz] > 0.05
                p.abs_share = float(np.mean(d["abs_on"][bz][on])) if on.any() else 0.0
            p.thr_apex = float(thr[k])
            after = np.arange(k, min(len(t), j + 60))
            if len(after) > 5:
                dthr = np.gradient(_smooth(thr[after], 5)) / np.maximum(np.gradient(t[after]), 1e-3)
                p.thr_rate = float(np.max(dthr))
                ex = after[thr[after] > 0.2]
                if len(ex):
                    p.tc_share = float(np.mean((thr[ex] - thr_f[ex]) > 0.05))
            sts = st[idx][phase == 1]
            if len(sts) > 4:
                ds = np.diff(_smooth(sts, 3))
                p.corrections = int(np.sum(np.diff(np.sign(ds[np.abs(ds) > 1e-4])) != 0) // 2)
            if shock is not None:
                p.kerb = float(np.max(shock[idx]))
            passes.append(p)

    # velocidade de entrada face à melhor passagem por curva
    by_c: dict[int, list[Pass]] = {}
    for p in passes:
        by_c.setdefault(p.corner, []).append(p)
    for cn, ps in by_c.items():
        best = min(ps, key=lambda q: q.seg_time)
        for q in ps:
            q.speed_excess = q.entry_speed - best.entry_speed

    balance, os_rate, counts = {}, {}, {}
    for ph in PHASES:
        for cl in CLASSES:
            vals = [p.resid[ph] for p in passes if p.cls == cl and ph in p.resid and math.isfinite(p.resid[ph])]
            ev = [p.os_event[ph] for p in passes if p.cls == cl and ph in p.os_event]
            counts[(ph, cl)] = len(vals)
            balance[(ph, cl)] = float(np.median(vals)) if len(vals) >= 3 else math.nan
            os_rate[(ph, cl)] = float(np.mean(ev)) if len(ev) >= 3 else math.nan

    symptoms = _symptoms(passes, balance, os_rate, counts)
    por_confirmar = [s for s in symptoms if frio or not _provado(s, passes)]
    symptoms = [s for s in symptoms if s not in por_confirmar]
    por_medir = _por_medir(passes, counts, symptoms, frio)
    repete = {"tracao": not frio and _repete(passes, lambda p: p.tc_share), "travagem": not frio and _repete(passes, lambda p: float(p.os_event.get("entrada", False)) if p.brake_peak and p.brake_peak > 0.2 else None),
              "corretores": not frio and _repete([p for p in passes if math.isfinite(p.kerb)], lambda p: float(any(p.os_event.values())))}
    style = _style(passes)
    braking = _braking(passes, laps)
    traction = _traction(passes)
    kerbs = _kerbs(passes)
    speed = _speed(laps, max_rpm)
    aero = _aero(laps)
    corners = []
    for cn in sorted(by_c):
        ps = by_c[cn]
        row = {"n": cn, "cls": _mode([p.cls for p in ps]), "apex_kmh": float(np.median([p.apex_speed for p in ps])) * 3.6, "passes": len(ps),
               "apex_m": float(np.median([p.apex_dist for p in ps]))}
        for ph in PHASES:
            vals = [p.resid[ph] for p in ps if ph in p.resid and math.isfinite(p.resid[ph])]
            row[ph] = float(np.median(vals)) if vals else math.nan
            ev = [p.os_event[ph] for p in ps if ph in p.os_event]
            row["os_" + ph] = float(np.mean(ev)) if ev else math.nan
        corners.append(row)
    return Diagnosis(car=meta.get("car", "?"), track=meta.get("track", "?"), laps_used=len(laps), steer=sm,
                     passes=passes, balance=balance, os_rate=os_rate, counts=counts, symptoms=symptoms, style=style,
                     braking=braking, traction=traction, kerbs=kerbs, speed=speed, aero=aero, corners=corners,
                     warnings=warnings, por_confirmar=por_confirmar, por_medir=por_medir, repete=repete,
                     nomes={c["n"]: nome(meta.get("track", ""), meta.get("track_length", 0), c["apex_m"]) for c in corners})


def _mode(xs):
    return max(set(xs), key=xs.count) if xs else ""


# Que entrada do piloto pode causar cada sintoma (fase, tipo) e em que sentido.
DRIVER_CAUSES = {
    ("entrada", "US"): ("speed_excess", +1, "entras mais depressa do que na tua melhor passagem e a frente não aguenta"),
    ("meio", "US"): ("speed_excess", +1, "chegas ao meio da curva com velocidade a mais (entrada demasiado rápida)"),
    ("saida", "US"): ("thr_apex", +1, "abres o acelerador cedo demais com o volante ainda muito virado"),
    ("entrada", "OS"): ("trail", +1, "chegas à viragem com muito travão aplicado e a traseira alivia"),
    ("meio", "OS"): ("speed_excess", +1, "entras com velocidade a mais e a traseira escorrega a meio"),
    ("saida", "OS"): ("thr_rate", +1, "abres o acelerador muito de repente"),
}


def _symptoms(passes, balance, os_rate, counts) -> list[Symptom]:
    out = []
    for (ph, cl), med in balance.items():
        n = counts[(ph, cl)]
        if n < 3:
            continue
        sel = [p for p in passes if p.cls == cl and ph in p.resid and math.isfinite(p.resid[ph])]
        vals = np.array([p.resid[ph] for p in sel])
        osr = os_rate.get((ph, cl), math.nan)
        kind = None
        if med > THR["resid"] and np.mean(vals > THR["resid"]) >= THR["consist"]:
            kind, sev, cons = "US", med, float(np.mean(vals > THR["resid"]))
        elif (med < -THR["resid"] and np.mean(vals < -THR["resid"]) >= THR["consist"]) or (math.isfinite(osr) and osr >= THR["os_event_rate"]):
            cons = max(float(np.mean(vals < -THR["resid"])), osr if math.isfinite(osr) else 0)
            sev = max(-med, THR["resid"] * (1 + osr) if math.isfinite(osr) else 0)
            kind = "OS"
        if kind is None:
            continue
        feat, sign, why = DRIVER_CAUSES[(ph, kind)]
        mag = vals if kind == "US" else -vals
        # Comparação dentro de cada curva (cada curva tem o seu nível próprio)
        feat_v = np.array([getattr(p, feat) * sign for p in sel], float)
        cn = np.array([p.corner for p in sel])
        mag_c, feat_c = mag.copy(), feat_v.copy()
        for c in set(cn):
            m = cn == c
            mag_c[m] -= np.nanmedian(mag[m])
            feat_c[m] -= np.nanmedian(feat_v[m])
        rho = _spearman(mag_c, feat_c)
        share = 0.0
        if math.isfinite(rho) and rho > 0.3:
            clean = feat_c <= 0  # passagens em que o piloto NÃO fez a tal entrada
            pos_all = float(np.mean(np.clip(mag, 0, None)))
            pos_clean = float(np.mean(np.clip(mag[clean], 0, None))) if clean.any() else pos_all
            share = float(np.clip(1 - pos_clean / max(pos_all, 1e-6), 0, 1))
            car_alone = clean.any() and float(np.median(mag[clean])) > THR["resid"]
            if kind == "OS" and not car_alone:
                ev = np.array([p.os_event.get(ph, False) for p in sel], float)
                if ev.mean() > 0 and clean.any():
                    share = max(share, float(np.clip(1 - ev[clean].mean() / ev.mean(), 0, 1)))
        if kind == "US":
            corners = sorted({int(c) for c in set(cn) if np.nanmedian(vals[cn == c]) > THR["resid"]})
        else:
            corners = sorted({p.corner for p in sel if p.os_event.get(ph) or p.resid[ph] < -THR["resid"]})
        out.append(Symptom(key=f"{kind}_{ph}_{cl}", kind=kind, phase=ph, cls=cl, severity=float(abs(sev)),
                           consistency=cons, n=n, corners=corners or sorted(set(int(c) for c in cn)),
                           driver_share=share, driver_cause=why if share > 0 else "", corr=rho))
    out.sort(key=lambda s: -s.severity * s.consistency * (1 - 0.7 * s.driver_share))
    return out


def _provado(s: Symptom, passes) -> bool:
    """O sintoma repete-se de volta para volta e é maior do que a variação normal do piloto."""
    ps = [p for p in passes if p.cls == s.cls]
    sinal = 1 if s.kind == "US" else -1
    m, d = duvida(_por_volta(ps, lambda p: sinal * p.resid[s.phase] if s.phase in p.resid else None), PISO_GRAUS)
    if m - d > 0:
        return True
    return s.kind == "OS" and _repete(ps, lambda p: float(p.os_event[s.phase]) if s.phase in p.os_event else None)


def _repete(passes, f) -> bool:
    m, d = duvida(_por_volta(passes, f), PISO_TAXA)
    return m - d > 0


def _por_medir(passes, counts, provados, frio) -> list:
    """Zonas (fase, tipo de curva) onde a dúvida ainda é maior do que um sintoma: aí não se diz nem que está bem nem que está mal."""
    certas = {(s.phase, s.cls) for s in provados}
    zonas = [z for z, n in counts.items() if n and z not in certas]
    if not zonas and not certas:
        return [("meio", c) for c in CLASSES]
    return [(ph, cl) for ph, cl in zonas
            if frio or duvida(_por_volta([p for p in passes if p.cls == cl], lambda p: p.resid.get(ph)), PISO_GRAUS)[1] > THR["resid"]]


def _med(xs):
    xs = [x for x in xs if x is not None and math.isfinite(x)]
    return float(np.median(xs)) if xs else math.nan


def _style(passes) -> dict:
    """Estilo do piloto neste carro (para personalizar as sugestões)."""
    trail = _med([p.trail for p in passes if p.brake_peak and p.brake_peak > 0.2])
    rate = _med([p.thr_rate for p in passes])
    peak = _med([p.brake_peak for p in passes if p.brake_peak and p.brake_peak > 0.2])
    absr = _med([p.abs_share for p in passes])
    corr = _med([p.corrections for p in passes])
    return {
        "trail": trail,
        "trail_braker": bool(math.isfinite(trail) and trail > 0.25),
        "thr_rate": rate,
        "aggressive_throttle": bool(math.isfinite(rate) and rate > 2.5),
        "brake_peak": peak,
        "abs_share": absr,
        "corrections": corr,
    }


def _braking(passes, laps) -> dict:
    zones = [p for p in passes if p.brake_peak and p.brake_peak > 0.2]
    return {
        "zones": len(zones),
        "peak_median": _med([p.brake_peak for p in zones]),
        "abs_median": _med([p.abs_share for p in zones]),
        "abs_heavy": [p.corner for p in zones if p.abs_share and p.abs_share > 0.45],
        "entry_os_rate": float(np.mean([float(p.os_event.get("entrada", False)) for p in zones])) if zones else math.nan,
    }


def _traction(passes) -> dict:
    ex = [p for p in passes if math.isfinite(p.tc_share)]
    return {
        "tc_median": float(np.mean([p.tc_share for p in ex])) if ex else math.nan,
        "tc_heavy_corners": sorted({p.corner for p in ex if p.tc_share > 0.35}),
        "exit_os_rate": float(np.mean([float(p.os_event.get("saida", False)) for p in ex])) if ex else math.nan,
        "thr_rate": _med([p.thr_rate for p in ex]),
    }


def _kerbs(passes) -> dict:
    ks = [p for p in passes if math.isfinite(p.kerb)]
    if not ks:
        return {"available": False}
    lim = np.percentile([p.kerb for p in ks], 90)
    hits = [p for p in ks if p.kerb >= max(lim, 0.25)]
    upset = [p for p in hits if any(p.os_event.values())]
    return {"available": True, "hits": len(hits), "upset_rate": len(upset) / len(hits) if hits else 0.0,
            "corners": sorted({p.corner for p in upset})}


def _speed(laps, max_rpm) -> dict:
    vmax = max(float(np.max(l.data["speed"])) for l in laps) * 3.6
    top_gear = max(int(np.max(l.data["gear"])) for l in laps)
    lim_t = []
    top_rpm = []
    for l in laps:
        d = l.data
        dt = np.gradient(d["t"])
        tg = d["gear"] == top_gear
        if max_rpm:
            lim_t.append(float(np.sum(dt[tg & (d["rpm"] >= 0.985 * max_rpm) & (d["throttle"] > 0.95)])))
        if tg.any():
            top_rpm.append(float(np.max(d["rpm"][tg])))
    return {"vmax_kmh": vmax, "top_gear": top_gear, "limiter_s_per_lap": _med(lim_t), "top_gear_max_rpm": _med(top_rpm)}


def _aero(laps) -> dict:
    """Alturas dinâmicas em reta, se a gravação tiver os canais de altura ao solo."""
    keys = ("lf_rh", "rf_rh", "lr_rh", "rr_rh")
    if not all(k in laps[0].data for k in keys):
        return {"available": False}
    f, r, fb, rb = [], [], [], []
    for l in laps:
        d = l.data
        fast = (d["speed"] > 200 / 3.6) & (np.abs(d["speed"] * d["yaw_rate"]) < 2) & (d["brake"] < 0.05)
        brk = (d["brake"] > 0.5) & (d["speed"] > 150 / 3.6)
        if fast.sum() > 10:
            f.append(float(np.mean((d["lf_rh"] + d["rf_rh"])[fast] / 2)) * 1000)
            r.append(float(np.mean((d["lr_rh"] + d["rr_rh"])[fast] / 2)) * 1000)
        if brk.sum() > 5:
            fb.append(float(np.min((d["lf_rh"] + d["rf_rh"])[brk] / 2)) * 1000)
            rb.append(float(np.max((d["lr_rh"] + d["rr_rh"])[brk] / 2)) * 1000)
    return {"available": bool(f), "front_mm": _med(f), "rear_mm": _med(r), "front_brake_min_mm": _med(fb),
            "rear_brake_max_mm": _med(rb)}
