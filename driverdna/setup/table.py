"""Tabela de limites e saltos de cada parâmetro, por carro.

Duas fontes, por esta ordem de confiança:
1. O manual oficial do carro (ficheiro em cars/), quando diz o intervalo e o
   passo (barras 0-6, amortecedores 0-30 / 0-22 cliques, ABS e TC 0-11, ...).
2. O que a app vê o jogo fazer: sempre que um único parâmetro muda na
   garagem, a diferença entre o valor antigo e o novo fica registada como um
   clique. Assim aprende o salto real (por exemplo 0,5% na repartição ou
   29 lbs/in numa mola) sem nunca o inventar.

Quando o passo ainda não é conhecido, a sugestão diz só o número de cliques e
o sentido; o valor final é lido do jogo depois de aplicado.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path

from .params import Param, Value, parse_value

CARS_DIR = Path(__file__).resolve().parent / "cars"


def load_car_spec(car_name: str) -> dict:
    """Ficheiro do carro (manual). Se o carro ainda não tiver ficheiro, devolve um genérico."""
    name = (car_name or "").lower()
    for f in sorted(CARS_DIR.glob("*.json")):
        spec = json.loads(f.read_text(encoding="utf-8"))
        if any(m in name for m in spec.get("match", [])):
            return spec
    return {"id": re.sub(r"[^a-z0-9]+", "_", name).strip("_") or "carro", "name": car_name, "params": {},
            "targets": {}, "generic": True, "wheelbase_m": 2.7}


def _round(x: float, dec: int) -> float:
    return round(x + (1e-9 if x >= 0 else -1e-9), dec)


@dataclass
class StepInfo:
    step: float | None  # passo uniforme em unidades de ecrã
    source: str  # "manual", "aprendido", "provável", "por confirmar"
    n_obs: int = 0
    lo: float | None = None  # limite mínimo (manual) ou o menor valor visto
    hi: float | None = None
    lo_known: bool = False  # True se o limite vem do manual
    hi_known: bool = False
    options: list | None = None  # parâmetros de lista (caixa, pastilhas)
    neighbours: dict | None = None  # valores vizinhos conhecidos (molas com valores não uniformes)


# Mudam sozinhos quando se mexe noutra coisa (molas, cambagem, asa...): nunca são, por si, prova de um clique.
ARRASTADOS = ("ride_height", "bump_gap")

# Maior salto que um só clique pode dar. Acima disto o piloto deu vários cliques antes do Apply.
CLIQUE_MAX = {"wing": 1.0}

MIRROR = {"rf": "lf", "rr": "lr"}


def canon(pid: str) -> str:
    """Lados esquerdo e direito do mesmo eixo partilham passos e limites."""
    head, _, tail = pid.rpartition("_")
    return f"{head}_{MIRROR[tail]}" if head and tail in MIRROR else pid


def _junta(a: dict, b: dict) -> None:
    for k in ("values", "clicks", "texts"):
        for x in b.get(k, []):
            if x not in a.setdefault(k, []):
                a[k].append(x)
    if isinstance(a.get("values"), list) and all(isinstance(x, (int, float)) for x in a["values"]):
        a["values"].sort()


def _unidades_iguais(data: dict) -> dict:
    """Tabelas guardadas antes de a app saber que 'graus', '°' e 'cliques' são 'deg' e 'clicks':
    lê-as com a unidade de agora e junta as que eram a mesma unidade escrita de outra forma."""
    from .params import UNIDADES

    out: dict = {}
    for key, e in data.items():
        if not isinstance(e, dict) or "unit" not in e:
            out[key] = e
            continue
        e = {**e, "unit": UNIDADES.get(e["unit"], e["unit"])}
        base = key.split("@", 1)[0]
        alvo = base if base not in out or out[base].get("unit") == e["unit"] else f"{base}@{e['unit']}"
        if alvo in out:
            _junta(out[alvo], e)
        else:
            out[alvo] = e
    return out


class SetupTable:
    """Tabela aprendida de um carro, guardada em <dados>/setup/<carro>/tabela.json."""

    def __init__(self, root: Path, car_name: str):
        self.spec = load_car_spec(car_name)
        self.path = Path(root) / "setup" / self.spec["id"] / "tabela.json"
        self.data = {}
        if self.path.exists():
            self.data = _unidades_iguais(json.loads(self.path.read_text(encoding="utf-8")))
        self._last: dict[str, Param] | None = None
        self.evento: tuple[str, str] | None = None  # o que se viu na última leitura: ("aprendido" | "varios", texto)

    # -- aprendizagem ----------------------------------------------------
    def _entry(self, p: Param) -> dict:
        e = self.data.setdefault(canon(p.pid), {"unit": p.value.unit, "values": [], "clicks": [], "texts": []})
        if e.get("unit") != p.value.unit:  # o piloto mudou entre métrico e imperial: tabela à parte
            key = f"{canon(p.pid)}@{p.value.unit}"
            e = self.data.setdefault(key, {"unit": p.value.unit, "values": [], "clicks": [], "texts": []})
        return e

    def registar(self, params: dict[str, Param]):
        """Guarda só os valores vistos, sem tirar conclusões sobre cliques."""
        for p in params.values():
            if not p.adjustable or p.value is None:
                continue
            e = self._entry(p)
            if p.value.is_number:
                if p.value.num not in e["values"]:
                    e["values"].append(p.value.num)
                    e["values"].sort()
                e["dec"] = max(e.get("dec", 0), p.value.decimals)
            elif p.value.text and p.value.text not in e["texts"]:
                e["texts"].append(p.value.text)

    def observe(self, params: dict[str, Param]) -> list[str]:
        """Regista um setup lido do jogo. Devolve mensagens sobre passos aprendidos."""
        msgs = []
        self.evento = None
        self.registar(params)
        prev = self._last
        self._last = params
        if prev is not None:
            changed = [pid for pid, p in params.items() if p.adjustable and pid in prev
                       and p.value and prev[pid].value and p.value.raw != prev[pid].value.raw]
            # Só conta como clique se mudou um único parâmetro (carregar outro setup muda muitos).
            # Os dois lados do mesmo eixo contam como um; o que muda por arrasto não conta.
            grupos: dict[str, str] = {}
            for pid in changed:
                grupos.setdefault(canon(pid), pid)
            diretos = {c: pid for c, pid in grupos.items() if params[pid].base not in ARRASTADOS}
            # A cambagem pode arrastar a convergência da mesma roda: nesse caso só a cambagem conta.
            eixos = {canon(q)[-1:] for q in diretos.values() if params[q].base == "camber"}
            diretos = {c: q for c, q in diretos.items() if not (params[q].base in ("toe", "toe_front") and c[-1:] in eixos)}
            alvo = diretos or grupos
            if len(alvo) > 1 and diretos:
                self.evento = ("varios", ", ".join(f"{params[q].name} {prev[q].value.raw} → {params[q].value.raw}" for q in diretos.values()))
            if len(alvo) == 1:
                pid = next(iter(alvo.values()))
                a, b = prev[pid].value, params[pid].value
                if a.is_number and b.is_number and a.unit == b.unit:
                    e = self._entry(params[pid])
                    pair = [a.num, b.num]
                    e["clicks"].append(pair)
                    del e["clicks"][:-200]
                    d = abs(b.num - a.num)
                    self.evento = ("aprendido", f"{params[pid].name}: {a.raw} → {b.raw}")
                    msgs.append(f"{params[pid].name}: {a.raw} -> {b.raw} (salto de {d:g} {b.unit})")
        if msgs or prev is None:
            self.save()
        return msgs

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")

    # -- consulta --------------------------------------------------------
    def limites(self, p: Param) -> tuple[float | None, float | None]:
        """Mínimo e máximo do jogo para este parâmetro (ficheiro do carro), na unidade em que o jogo o mostra.

        Um limite com "unit" só vale nessa unidade (159 kPa não é 159 psi)."""
        spec = self.spec.get("params", {}).get(p.pid) or self.spec.get("params", {}).get(canon(p.pid)) or {}
        su = spec.get("unit")
        if su and (not p.value or p.value.unit != su):
            return None, None
        return spec.get("min"), spec.get("max")

    def info(self, p: Param) -> StepInfo:
        """Passo e limites. Os limites do ficheiro do carro valem sempre, também com passos aprendidos."""
        i = self._info(p)
        lo, hi = self.limites(p)
        if lo is not None:
            i.lo, i.lo_known = lo, True
        if hi is not None:
            i.hi, i.hi_known = hi, True
        return i

    def _info(self, p: Param) -> StepInfo:
        spec = self.spec.get("params", {}).get(p.pid, {})
        if spec.get("unit") and (not p.value or p.value.unit != spec["unit"]):
            spec = {}  # limites escritos noutra unidade não servem para este valor
        cp = canon(p.pid)
        unit = p.value.unit if p.value else ""
        key = cp if self.data.get(cp, {}).get("unit") == unit else f"{cp}@{unit}"
        e = self.data.get(key, {})
        if "options" in spec:
            return StepInfo(None, "manual", options=list(spec["options"]))
        vals = e.get("values", [])
        lo = spec.get("min", min(vals) if vals else None)
        hi = spec.get("max", max(vals) if vals else None)
        if spec.get("step") is not None:
            return StepInfo(float(spec["step"]), "manual", lo=lo, hi=hi, lo_known="min" in spec, hi_known="max" in spec)
        clicks = e.get("clicks", [])
        dec = e.get("dec", p.value.decimals if p.value else 0)
        tol = 0.6 * 10 ** (-dec)
        deltas = [abs(b - a) for a, b in clicks if abs(b - a) > tol / 2]
        # Vários cliques num só Apply parecem um salto grande: o passo tem de caber em todos os valores já vistos.
        if deltas and p.base != "spring" and p.base not in ARRASTADOS:
            q = 10 ** dec
            ints = sorted({round(v * q) for v in vals})
            g = math.gcd(*(b - a for a, b in zip(ints, ints[1:]))) if len(ints) > 1 else 0
            dmin = min(deltas)
            if dmin > CLIQUE_MAX.get(p.base, math.inf) + tol:
                return StepInfo(None, "por confirmar", lo=lo, hi=hi)
            if 0 < g / q < dmin - tol:
                return StepInfo(_round(g / q, dec), "provável", n_obs=len(vals), lo=lo, hi=hi)
            if g and abs(g / q - dmin) <= tol:  # o salto mais pequeno cabe em todos: é esse o passo
                return StepInfo(_round(g / q, dec), "aprendido", n_obs=len(deltas), lo=lo, hi=hi)
        if deltas:
            dmin = min(deltas)
            uniform = all(abs(d - dmin) <= tol for d in deltas)
            if uniform:
                # passo uniforme visto em todos os cliques
                step = _round(sum(deltas) / len(deltas), dec)
                return StepInfo(step, "aprendido", n_obs=len(deltas), lo=lo, hi=hi)
            # valores não uniformes (p.ex. molas): guarda vizinhos conhecidos
            nb = {}
            for a, b in clicks:
                lo_v, hi_v = min(a, b), max(a, b)
                nb.setdefault(str(lo_v), {})["up"] = hi_v
                nb.setdefault(str(hi_v), {})["down"] = lo_v
            return StepInfo(None, "aprendido", n_obs=len(deltas), lo=lo, hi=hi, neighbours=nb)
        # Sem cliques vistos: passo provável a partir dos valores que o jogo já mostrou (maior divisor comum
        # das diferenças). Ficam de fora as molas, que não saltam por igual, e o que muda por arrasto.
        if p.base != "spring" and p.base not in ARRASTADOS and len(vals) >= 4:
            q = 10 ** dec
            ints = [round(v * q) for v in vals]
            g = 0
            for a, b in zip(ints, ints[1:]):
                g = math.gcd(g, b - a)
            if g > 0:
                return StepInfo(_round(g / q, dec), "provável", n_obs=len(vals), lo=lo, hi=hi)
        return StepInfo(None, "por confirmar", lo=lo, hi=hi)

    def target(self, p: Param, clicks: int) -> tuple[Value | None, str]:
        """Valor depois de 'clicks' cliques (+ ou -). Devolve (valor ou None, nota)."""
        v = p.value
        info = self.info(p)
        if info.options:
            if not v.text and v.raw:
                cur = v.raw
            else:
                cur = v.text or v.raw
            opts = info.options
            idx = next((i for i, o in enumerate(opts) if o.lower() in cur.lower()), None)
            if idx is None:
                return None, "opção atual desconhecida"
            j = idx + clicks
            if not 0 <= j < len(opts):
                return None, "limite"
            return parse_value(opts[j]), "manual"
        if not v.is_number:
            return None, "não numérico"
        if (clicks < 0 and info.lo_known and info.lo is not None and v.num <= info.lo + 1e-9) or \
                (clicks > 0 and info.hi_known and info.hi is not None and v.num >= info.hi - 1e-9):
            return None, "limite"  # já no limite do jogo, mesmo sem saber o passo
        if info.step is not None:
            dec = max(v.decimals, len(str(info.step).split(".")[1]) if "." in str(info.step) and not float(info.step).is_integer() else 0)
            new = _round(v.num + clicks * info.step, dec)
            lo, hi = info.lo, info.hi
            if info.lo_known and lo is not None and new < lo - 1e-9:
                return None, "limite"
            if info.hi_known and hi is not None and new > hi + 1e-9:
                return None, "limite"
            txt = f"{new:+.{dec}f}" if v.raw.strip().startswith("+") else f"{new:.{dec}f}"
            unit = _unit_txt(v)
            return parse_value(f"{txt}{unit}"), info.source
        if info.neighbours:
            cur = v.num
            for _ in range(abs(clicks)):
                nb = info.neighbours.get(str(cur), {})
                nxt = nb.get("up" if clicks > 0 else "down")
                if nxt is None:
                    return None, "por confirmar"
                cur = nxt
            if (info.lo_known and info.lo is not None and cur < info.lo - 1e-9) or (info.hi_known and info.hi is not None and cur > info.hi + 1e-9):
                return None, "limite"
            dec = v.decimals
            return parse_value(f"{cur:.{dec}f}{_unit_txt(v)}"), "aprendido"
        return None, "por confirmar"


def _unit_txt(v: Value) -> str:
    """Repõe a unidade como o jogo a escreve ('54.0%' sem espaço, '599 lbs/in' com espaço)."""
    m = re.fullmatch(r"[+-]?\d+(?:\.\d+)?(\s*)(.*)", v.raw)
    return (m.group(1) + m.group(2)) if m else (" " + v.unit if v.unit else "")


def equivalencia(spec: dict) -> tuple[float, float] | None:
    """(mm à frente, mm atrás) que valem +1 grau de asa no equilíbrio deste carro; None se não se sabe (varia muito entre carros)."""
    eq = spec.get("targets", {}).get("wing_equivalence") or {}
    f, t = eq.get("front_rh_mm_per_wing"), eq.get("rear_rh_mm_per_wing")
    return (f, t) if f and t else None


def _mm(x: float) -> str:
    return f"{x:g}".replace(".", ",")


def compensa_menos_asa(spec: dict) -> str:
    """Como manter o equilíbrio com menos 1 grau de asa neste carro ('' se não se sabe)."""
    eq = equivalencia(spec)
    return f"sobe a frente {_mm(abs(eq[0]))} mm ou baixa a traseira {_mm(abs(eq[1]))} mm" if eq else ""


def clicks_for_amount(table: SetupTable, p: Param, amount_base: float) -> tuple[int | None, str]:
    """Quantos cliques dão uma variação em unidades base (p.ex. -1,5 mm de altura)."""
    info = table.info(p)
    if info.step is None or not p.value.is_number:
        return None, "por confirmar"
    k = p.value.base()[0] / p.value.num if p.value.num else None
    if not k:
        _, k2 = parse_value(f"1 {p.value.unit}").base()
        k = k2
    step_base = info.step * k
    n = amount_base / step_base
    return (int(math.copysign(max(1, round(abs(n))), n)), info.source)
