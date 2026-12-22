"""Leitura do setup do iRacing (secção CarSetup da informação de sessão do SDK).

O iRacing escreve o setup como texto, já com as unidades que o piloto escolheu
na garagem (métrico ou imperial), por exemplo:

    Chassis:
      LeftFront:
        SpringRate: 599 lbs/in
        Camber: -3.9 deg
      InCarDials:
        BrakePressureBias: 54.0%
        AbsSetting: 3 (ABS)

Aqui: 1) achatar a árvore em caminhos ("Chassis.LeftFront.SpringRate");
2) separar número e unidade; 3) reconhecer cada parâmetro (mola dianteira
esquerda, barra traseira, ...) pelo nome e pela posição, para funcionar com os
nomes que o iRacing usa nos vários GT3 sem depender de um único carro.

Os valores guardam-se sempre como o jogo os mostra (número + unidade de
ecrã). Os passos entre cliques aprendem-se nessas mesmas unidades, por isso
a app nunca tem de adivinhar arredondamentos de conversões.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

# Conversão para unidades base (só para cálculos físicos e comparações com
# alvos do manual; as sugestões mostram sempre a unidade do ecrã).
TO_BASE = {
    "mm": ("mm", 1.0), "in": ("mm", 25.4), '"': ("mm", 25.4), "cm": ("mm", 10.0),
    "kpa": ("kPa", 1.0), "psi": ("kPa", 6.894757), "bar": ("kPa", 100.0),
    "n/mm": ("N/mm", 1.0), "lbs/in": ("N/mm", 0.1751268), "lb/in": ("N/mm", 0.1751268),
    "nm": ("Nm", 1.0), "n-m": ("Nm", 1.0), "ft-lbf": ("Nm", 1.355818), "ft-lbs": ("Nm", 1.355818), "ft-lb": ("Nm", 1.355818),
    "l": ("L", 1.0), "gal": ("L", 3.785412),
    "n": ("N", 1.0), "lbs": ("N", 4.448222), "lb": ("N", 4.448222), "kg": ("N", 9.80665),
    "deg": ("deg", 1.0), "degrees": ("deg", 1.0), "°": ("deg", 1.0),
    "%": ("%", 1.0), "clicks": ("clicks", 1.0), "click": ("clicks", 1.0),
    "c": ("C", 1.0), "f": ("C", None),  # Fahrenheit tem desvio, tratado à parte
}

# O jogo escreve a mesma unidade de formas diferentes conforme a língua.
UNIDADES = {"degrees": "deg", "°": "deg", "graus": "deg", "grau": "deg", "cliques": "clicks", "clique": "clicks", "click": "clicks"}

_NUM = r"[+-]?\d+(?:\.\d+)?"


@dataclass
class Value:
    raw: str
    num: float | None = None
    unit: str = ""  # unidade de ecrã, normalizada em minúsculas ("lbs/in", "mm", "%")
    text: str = ""  # para opções de lista ("FIA", "Medium friction", "Dry")
    nums: list = field(default_factory=list)  # para listas como "112F, 112F, 112F"
    decimals: int = 0  # casas decimais mostradas no ecrã

    @property
    def is_number(self) -> bool:
        return self.num is not None

    def base(self) -> tuple[float | None, str]:
        """Valor em unidade base (mm, kPa, N/mm, Nm, L, N, deg, %, C)."""
        if self.num is None:
            return None, ""
        if self.unit == "f":
            return (self.num - 32.0) * 5.0 / 9.0, "C"
        base, k = TO_BASE.get(self.unit, (self.unit, 1.0))
        return self.num * k, base


def parse_value(raw) -> Value:
    """'599 lbs/in' -> 599 lbs/in; '3 (ABS)' -> 3; '112F, 112F, 112F' -> [112,112,112] f; 'FIA' -> texto."""
    s = str(raw).strip()
    v = Value(raw=s)
    parts = [p.strip() for p in s.split(",")]
    if len(parts) > 1 and all(re.fullmatch(rf"{_NUM}\s*[A-Za-z%°]*", p) for p in parts):
        nums, units = [], set()
        for p in parts:
            m = re.fullmatch(rf"({_NUM})\s*([A-Za-z%°]*)", p)
            nums.append(float(m.group(1)))
            units.add(m.group(2).lower())
        v.nums = nums
        v.unit = units.pop() if len(units) == 1 else ""
        return v
    m = re.fullmatch(rf"({_NUM})\s*(\"|[A-Za-z%°/\-]+)?\s*(\(.*\))?", s)
    if m:
        v.num = float(m.group(1))
        v.unit = (m.group(2) or "").lower()
        v.unit = UNIDADES.get(v.unit, v.unit)
        v.decimals = len(m.group(1).split(".")[1]) if "." in m.group(1) else 0
        if m.group(3):
            v.text = m.group(3).strip("() ")
        return v
    v.text = s
    return v


def flatten(tree, prefix="") -> dict:
    """{'Chassis': {'Front': {'ArbBlades': 4}}} -> {'Chassis.Front.ArbBlades': '4'}"""
    out = {}
    if isinstance(tree, dict):
        for k, val in tree.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            out.update(flatten(val, path))
    elif isinstance(tree, list):
        for i, val in enumerate(tree):
            out.update(flatten(val, f"{prefix}[{i}]"))
    else:
        out[prefix] = "" if tree is None else str(tree)
    return out


# ---------------------------------------------------------------------------
# Catálogo de parâmetros
# ---------------------------------------------------------------------------

CORNERS = {"leftfront": "lf", "rightfront": "rf", "leftrear": "lr", "rightrear": "rr"}
CORNER_PT = {"lf": "frente esq.", "rf": "frente dir.", "lr": "trás esq.", "rr": "trás dir."}
AXLE_PT = {"f": "frente", "r": "trás"}

# (id base, regex do nome da folha, onde vive: corner|axle|car, ajustável, tema, rótulo)
CATALOGUE = [
    ("pressure", r"(starting|cold)pressure", "corner", True, "Pneus", "Pressão a frio"),
    ("hot_pressure", r"lasthotpressure", "corner", False, "Pneus", "Última pressão a quente"),
    ("temps", r"lasttemps(omi|imo)", "corner", False, "Pneus", "Últimas temperaturas"),
    ("tread", r"treadremaining", "corner", False, "Pneus", "Piso restante"),
    ("tyre_type", r"tiretype", "car", True, "Pneus", "Tipo de pneu"),
    ("wing", r"(rear)?wing(angle|setting)", "car", True, "Aerodinâmica", "Asa traseira"),
    ("aero_front_rh", r"frontrhatspeed", "car", False, "Aerodinâmica", "Calculadora: altura dianteira em reta"),
    ("aero_rear_rh", r"rearrhatspeed", "car", False, "Aerodinâmica", "Calculadora: altura traseira em reta"),
    ("aero_balance", r"(pct)?frontdownforce", "car", False, "Aerodinâmica", "Calculadora: % de apoio à frente"),
    ("arb", r"arb(blades|setting|size|stiffness)?|antirollbar", "axle", True, "Suspensão", "Barra estabilizadora"),
    ("toe_front", r"totaltoein", "axle", True, "Geometria", "Convergência total"),
    ("toe", r"toein", "corner", True, "Geometria", "Convergência"),
    ("pedal_ratio", r"brakepedalratio", "car", True, "Travões", "Relação do pedal de travão"),
    ("pads", r"brakepads?", "car", True, "Travões", "Pastilhas"),
    ("bias", r"brake(pressure)?bias", "car", True, "Travões", "Repartição de travagem"),
    ("abs", r"abs(setting)?", "car", True, "Eletrónica", "ABS"),
    ("tc", r"tractioncontrol(setting)?|tcsetting", "car", True, "Eletrónica", "Controlo de tração"),
    ("cross_weight", r"crossweight", "car", False, "Pesos", "Peso cruzado"),
    ("corner_weight", r"cornerweight", "corner", False, "Pesos", "Peso na roda"),
    ("ride_height", r"rideheight", "corner", True, "Alturas", "Altura ao solo"),
    ("bump_gap", r"bumprubbergap", "corner", True, "Suspensão", "Folga do batente"),
    ("spring", r"springrate", "corner", True, "Suspensão", "Mola"),
    ("camber", r"camber", "corner", True, "Geometria", "Cambagem"),
    ("fuel", r"fuellevel", "car", True, "Combustível", "Combustível"),
    ("gear_stack", r"gearstack", "car", True, "Caixa e diferencial", "Escalonamento da caixa"),
    ("diff_faces", r"frictionfaces", "car", True, "Caixa e diferencial", "Discos de fricção"),
    ("diff_preload", r"diffpreload|preload", "car", True, "Caixa e diferencial", "Pré-carga do diferencial"),
    ("lsc", r"lowspeedcompression(damping)?", "axle", True, "Amortecedores", "Compressão lenta"),
    ("hsc", r"highspeedcompression(damping)?", "axle", True, "Amortecedores", "Compressão rápida"),
    ("lsr", r"lowspeedrebound(damping)?", "axle", True, "Amortecedores", "Extensão lenta"),
    ("hsr", r"highspeedrebound(damping)?", "axle", True, "Amortecedores", "Extensão rápida"),
    # Ajustes que outros carros têm (monolugares, protótipos, carros de base)
    ("front_flap", r"front(flap|wing)(angle|setting)|frontflap", "car", True, "Aerodinâmica", "Asa dianteira"),
    ("gurney", r".*(gurney|wicker).*", "car", True, "Aerodinâmica", "Gurney"),
    ("perch", r"springperchoffset", "corner", True, "Suspensão", "Posição do prato da mola"),
    ("pushrod", r"pushrodlength(offset)?", "axle", True, "Alturas", "Comprimento do pushrod"),
    ("third_spring", r"(heave|third)spring(rate)?", "axle", True, "Suspensão", "Terceira mola"),
    ("torsion_od", r"torsionbar(od|diameter)", "corner", True, "Suspensão", "Diâmetro da barra de torção"),
    ("torsion_turns", r"torsionbarturns", "corner", True, "Suspensão", "Voltas da barra de torção"),
    ("caster", r"caster", "corner", True, "Geometria", "Caster"),
    ("bump_stiff", r"(bump|comp(ression)?)(stiffness|damping|setting)?", "axle", True, "Amortecedores", "Compressão"),
    ("rebound", r"rebound(stiffness|damping|setting)?", "axle", True, "Amortecedores", "Extensão"),
]
# O que a garagem mostra e não se ajusta (contas do jogo e leituras).
LEITURA = re.compile(r"defl|weight|downforce|balance|atspeed|temps|hot|tread|^ld$|ratio$|speed(in|at)", re.I)
IGNORE = re.compile(r"updatecount|displaypage|weightpenalty|poweradjust|notes?$|lasttemps?$", re.I)


@dataclass
class Param:
    pid: str  # id único: "spring_lf", "arb_f", "bias"
    base: str  # "spring"
    path: str  # caminho no YAML
    label: str
    theme: str
    adjustable: bool
    loc: str = ""  # lf/rf/lr/rr, f/r ou ""
    value: Value | None = None

    @property
    def name(self) -> str:
        if self.loc in CORNER_PT:
            return f"{self.label} ({CORNER_PT[self.loc]})"
        if self.loc in AXLE_PT:
            return f"{self.label} ({AXLE_PT[self.loc]})"
        return self.label


def _location(tokens: list[str]) -> tuple[str, str]:
    """Devolve ('corner', 'lf') ou ('axle', 'f') a partir das secções do caminho."""
    for t in reversed(tokens):
        tl = t.lower()
        for k, c in CORNERS.items():
            if k in tl:
                return "corner", c
    for t in reversed(tokens):
        tl = t.lower()
        if tl.startswith("front") or tl.endswith("front") or "frontdamper" in tl:
            return "axle", "f"
        if tl.startswith("rear") or tl.endswith("rear") or "reardamper" in tl:
            return "axle", "r"
    return "car", ""


def identify(flat: dict) -> dict[str, Param]:
    """Reconhece os parâmetros do setup. Devolve {pid: Param}."""
    out: dict[str, Param] = {}
    for path, raw in flat.items():
        tokens = path.split(".")
        if tokens and tokens[0] == "CarSetup":
            tokens = tokens[1:]
        if not tokens:
            continue
        leaf = re.sub(r"[^a-z]", "", tokens[-1].lower())
        if IGNORE.search(leaf):
            continue
        sect_kind, loc = _location(tokens[:-1])
        achou = False
        for base, rx, where, adj, theme, label in CATALOGUE:
            if not re.fullmatch(rx, leaf):
                continue
            if base == "toe_front":
                loc_use = "f"
            elif where == "corner":
                if sect_kind != "corner":
                    continue
                loc_use = loc
            elif where == "axle":
                if sect_kind == "corner":  # amortecedores por roda nalguns carros
                    loc_use = loc
                elif sect_kind == "axle":
                    loc_use = loc
                else:
                    continue
            else:
                loc_use = ""
            achou = True
            pid = f"{base}_{loc_use}" if loc_use else base
            if pid in out:  # p.ex. asa repetida na calculadora aerodinâmica: fica a do chassis
                if not ("aero" in out[pid].path.lower() and "aero" not in path.lower()):
                    break
            out[pid] = Param(pid=pid, base=base, path=path, label=label, theme=theme,
                             adjustable=adj, loc=loc_use, value=parse_value(raw))
            break
        if not achou and str(raw).strip() and not LEITURA.search(leaf):
            # Ajuste que a app não conhece: aparece na folha, mas não entra em contas nem na impressão digital do setup.
            pid = EXTRA + ".".join(tokens)
            out[pid] = _extra(pid, path, raw)
    return out


EXTRA = "extra:"


def _extra(pid: str, path: str, raw) -> Param:
    nome = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", pid[len(EXTRA):].split(".")[-1])
    loc = _location(pid[len(EXTRA):].split(".")[:-1])[1]
    return Param(pid=pid, base="extra", path=path, label=nome, theme="Outros", adjustable=False, loc=loc, value=parse_value(raw))


def read_setup(car_setup_yaml: dict) -> dict[str, Param]:
    """A partir do dicionário CarSetup do SDK (pyirsdk: ir['CarSetup'])."""
    return identify(flatten(car_setup_yaml or {}))


def setup_hash(params: dict[str, Param]) -> str:
    """Impressão digital só dos valores ajustáveis (ignora temperaturas e pressões a quente)."""
    items = sorted((p.pid, p.value.raw) for p in params.values() if p.adjustable and p.value)
    return hashlib.sha1(json.dumps(items).encode()).hexdigest()[:12]


def to_raw_dict(params: dict[str, Param]) -> dict:
    """Formato compacto para guardar com cada volta: {pid: texto do ecrã}."""
    return {p.pid: p.value.raw for p in params.values() if p.value is not None}


def to_path_dict(params: dict[str, Param]) -> dict:
    return {p.pid: p.path for p in params.values()}


SEPARADOR_PT = {"TiresAero": "Pneus/Aero", "Chassis": "Chassis", "Dampers": "Amortecedores"}
SECCAO_PT = {"FrontBrakes": "Frente", "Front": "Frente", "Rear": "Trás", "LeftFront": "Frente esq.", "RightFront": "Frente dir.",
             "LeftRear": "Trás esq.", "RightRear": "Trás dir.", "GearsDifferential": "Caixa e diferencial",
             "InCarAdjustments": "Ajustes no carro", "AeroSettings": "Aero", "AeroBalanceCalc": "Aero"}


def onde_pt(params: dict, pids: list) -> str:
    """Separador e secção da garagem, em português: 'Chassis › Frente esq. e Frente dir.' (para quem tem o jogo em português)."""
    caminhos = [p.path.split(".") for p in (params.get(x) for x in pids) if p is not None and getattr(p, "path", "")]
    caminhos = [[t for t in c if t != "CarSetup"] for c in caminhos]
    if not caminhos or len(caminhos[0]) < 2:
        return ""
    sep = SEPARADOR_PT.get(caminhos[0][0], caminhos[0][0])
    secs = list(dict.fromkeys(SECCAO_PT.get(c[1], c[1]) for c in caminhos if len(c) > 2))
    if len(secs) == 4 and all(" esq." in s or " dir." in s for s in secs):
        secs = ["as 4 rodas"]
    return " › ".join([sep, " e ".join(secs)]) if secs else sep


def garage_location(path: str) -> str:
    """'Chassis.FrontBrakes.ArbBlades' -> 'Chassis › Front Brakes › ARB Blades' (como no ecrã da garagem)."""
    page = {"TiresAero": "Tires/Aero", "Chassis": "Chassis", "Dampers": "Dampers"}
    toks = [t for t in path.split(".") if t != "CarSetup"]
    if len(toks) < 2:
        return ""
    words = []
    for i, t in enumerate(toks):
        if i == 0 and t in page:
            words.append(page[t])
            continue
        w = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t)
        w = re.sub(r"\b(Arb|Abs|Rh|Tc)\b", lambda m: m.group(1).upper(), w)
        words.append(w)
    return " › ".join(words)


def from_raw_dict(raw: dict, paths: dict | None = None) -> dict[str, Param]:
    """Reconstrói os Param a partir do formato guardado nas voltas."""
    out = {}
    for pid, txt in (raw or {}).items():
        if pid.startswith(EXTRA):
            out[pid] = _extra(pid, (paths or {}).get(pid, pid[len(EXTRA):]), txt)
            continue
        head, _, tail = pid.rpartition("_")
        base, loc = (head, tail) if head and tail in ("lf", "rf", "lr", "rr", "f", "r") else (pid, "")
        entry = next((c for c in CATALOGUE if c[0] == base), None)
        if entry is None:
            continue
        out[pid] = Param(pid=pid, base=base, path=(paths or {}).get(pid, pid), label=entry[5], theme=entry[4], adjustable=entry[3],
                         loc=loc, value=parse_value(txt))
    return out


def diff(a: dict[str, Param], b: dict[str, Param]) -> list[tuple[str, str, str]]:
    """Parâmetros ajustáveis que mudaram de a para b: [(pid, antes, depois)]."""
    out = []
    for pid in sorted(set(a) | set(b)):
        pa, pb = a.get(pid), b.get(pid)
        p = pa or pb
        if not p.adjustable:
            continue
        ra = pa.value.raw if pa and pa.value else None
        rb = pb.value.raw if pb and pb.value else None
        if ra != rb:
            out.append((pid, ra, rb))
    return out
