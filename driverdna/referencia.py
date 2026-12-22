"""Volta de referência de outro piloto (CSV da Garage 61) face à melhor volta do piloto, curva a curva.

A referência trabalha por trás: separa o erro do piloto do defeito do carro (aplica) e dá pistas para o setup
(sinais_setup). Sozinha nunca muda a folha: numa volta de outro piloto não se sabe se ia no vácuo nem com que setup. As mudanças continuam a
precisar da confirmação das voltas do próprio piloto.

O CSV traz a posição na volta (0 a 1), a velocidade e os pedais, e pode não trazer o tempo.
Sem ele, usa-se o ritmo da telemetria do iRacing (60 amostras por segundo) quando bate certo
com a distância e a velocidade; se não bater, o tempo sai da distância e da velocidade.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from .storage import _slug, correcoes

PASTA = "referencias"
MAX_BYTES = 30_000_000
HZ = 60.0
PASSO = 2.0  # m entre pontos da comparação
QUEDA = 2.5  # m/s: só é curva se a velocidade cair e voltar a subir pelo menos isto
JUNTA_M = 80.0  # o ponto mais lento dos dois na mesma curva
SEMELHANCA = 0.8  # correlação mínima entre as duas velocidades: abaixo disto não é a mesma pista
OUTRO_TRACADO = 0.05  # distância ou tempo da volta a mais de 5% do esperado: é outra variante da pista

NOMES = {"pct": ("lapdistpct",), "v": ("speed",), "brake": ("brake",), "throttle": ("throttle",),
         "t": ("laptime", "time", "sessiontime", "lapcurrentlaptime")}


class ErroReferencia(ValueError):
    """O ficheiro não serve; a mensagem é para mostrar ao piloto."""


@dataclass
class Volta:
    """Uma volta por distância: todos os canais nos mesmos pontos d (m), de 0 ao fim da pista."""
    d: np.ndarray
    t: np.ndarray
    v: np.ndarray  # m/s
    brake: np.ndarray | None
    throttle: np.ndarray | None

    @property
    def tempo(self) -> float:
        return float(self.t[-1])


# -- ler -----------------------------------------------------------------------
def ler_csv(texto: str) -> dict:
    """{canal: valores} de uma volta completa, em m/s e de 0 a 1."""
    primeira = texto.lstrip("\ufeff").split("\n", 1)[0]
    sep = max(",;\t", key=primeira.count)
    linhas = [r for r in csv.reader(io.StringIO(texto.lstrip("\ufeff")), delimiter=sep) if r]
    if len(linhas) < 100:
        raise ErroReferencia("O ficheiro não tem uma volta completa.")
    cab = [re.sub(r"[^a-z0-9]", "", re.sub(r"[(\[].*", "", c.lower())) for c in linhas[0]]
    onde = {k: next((cab.index(n) for n in ns if n in cab), None) for k, ns in NOMES.items()}
    if onde["pct"] is None or onde["v"] is None:
        raise ErroReferencia("Não reconheço este ficheiro. Usa o CSV de uma volta, exportado da Garage 61.")

    def num(x: str) -> float:
        try:
            return float(x.replace(",", ".") if sep != "," else x)
        except ValueError:
            return {"true": 1.0, "false": 0.0}.get(x.strip().lower(), math.nan)

    dados = {k: np.array([num(r[i]) if i < len(r) else math.nan for r in linhas[1:]]) for k, i in onde.items() if i is not None}
    ok = np.isfinite(dados["pct"]) & np.isfinite(dados["v"])
    dados = {k: x[ok] for k, x in dados.items()}
    if len(dados["pct"]) < 100:
        raise ErroReferencia("O ficheiro não tem uma volta completa.")
    if dados["pct"].max() > 1.5:
        dados["pct"] = dados["pct"] / 100
    # a volta pode vir com umas amostras da anterior ou da seguinte: fica só o troço maior
    cortes = [0, *(np.flatnonzero(np.diff(dados["pct"]) < -0.5) + 1), len(dados["pct"])]
    a, b = max(zip(cortes, cortes[1:]), key=lambda c: c[1] - c[0])
    dados = {k: x[a:b] for k, x in dados.items()}
    if dados["pct"][0] > 0.03 or dados["pct"][-1] < 0.97:
        raise ErroReferencia("A volta deste ficheiro não está completa.")
    unidade = linhas[0][onde["v"]].lower()
    if "km" in unidade or dados["v"].max() > 120:  # 120 m/s são 432 km/h: acima disso só pode vir em km/h
        dados["v"] = dados["v"] / 3.6
    for k in ("brake", "throttle"):
        if k in dados:
            x = np.nan_to_num(dados[k])
            dados[k] = x / 100 if x.max() > 1.5 else x
    if "t" in dados and not (np.isfinite(dados["t"]).all() and (np.diff(dados["t"]) >= 0).all() and dados["t"][-1] > dados["t"][0]):
        del dados["t"]
    return dados


def tempo_no_nome(nome: str) -> float | None:
    """'... 01.44.483 ...' -> 104,483. O nome do ficheiro costuma trazer o tempo oficial."""
    m = re.search(r"(?<![\d.])(\d{1,2})[.:_](\d{2})[.,](\d{3})(?!\d)", nome or "")
    return int(m[1]) * 60 + int(m[2]) + int(m[3]) / 1000 if m and int(m[2]) < 60 else None


def _volta(d, t, comprimento: float, tempo: float | None, **canais) -> Volta:
    """Passa uma volta para a grelha comum, com o tempo a 0 na meta."""
    d, i = np.unique(np.maximum.accumulate(np.asarray(d, float)), return_index=True)
    t = np.asarray(t, float)[i]
    canais = {k: None if x is None else np.asarray(x, float)[i] for k, x in canais.items()}
    v = canais["v"]
    # até à meta, dos dois lados, à velocidade que levava
    ini = t[0] - max(d[0], 0) / max(v[0], 1)
    fim = t[-1] + max(comprimento - d[-1], 0) / max(v[-1], 1)
    g = np.linspace(0, comprimento, max(int(comprimento / PASSO), 2) + 1)
    tt = np.interp(g, np.r_[min(0, d[0] - 1e-6), d, max(comprimento, d[-1] + 1e-6)], np.r_[ini, t, fim])
    tt = tt - tt[0]
    if tempo and abs(tt[-1] / tempo - 1) < 0.015:
        tt = tt * tempo / tt[-1]
    por_ponto = lambda x: None if x is None else np.interp(g, d, x)  # noqa: E731
    return Volta(g, tt, por_ponto(v), por_ponto(canais.get("brake")), por_ponto(canais.get("throttle")))


def de_csv(dados: dict, comprimento: float | None = None, tempo: float | None = None) -> Volta:
    n, v = len(dados["v"]), np.maximum(dados["v"], 1.0)
    if "t" in dados:
        t = dados["t"]
    else:
        t = np.arange(n) / HZ
        if comprimento:
            s = np.maximum.accumulate(dados["pct"]) * comprimento
            pela_v = np.r_[0, np.cumsum(np.diff(s) * 2 / (v[1:] + v[:-1]))]
            if abs(t[-1] / pela_v[-1] - 1) > 0.03:
                t = pela_v
    medido = float(np.sum((v[1:] + v[:-1]) / 2 * np.diff(t)) / (dados["pct"][-1] - dados["pct"][0]))
    if not comprimento:
        comprimento = medido
    elif "t" in dados and abs(medido / comprimento - 1) > OUTRO_TRACADO:
        # a posição na volta vai de 0 a 1 em qualquer variante: só a distância percorrida mostra que é outra
        raise ErroReferencia(_OUTRO)
    volta = _volta(dados["pct"] * comprimento, t, comprimento, tempo, v=dados["v"], brake=dados.get("brake"),
                   throttle=dados.get("throttle"))
    if tempo and abs(volta.tempo / tempo - 1) > OUTRO_TRACADO:
        raise ErroReferencia(_OUTRO)
    return volta


_OUTRO = "Esta volta é de outro traçado desta pista (o comprimento não bate certo com o teu): não a uso."


def de_lap(lap) -> Volta:
    """Uma volta gravada pela app."""
    x = lap.data
    return _volta(x["dist"], x["t"], lap.meta.get("track_length") or float(x["dist"][-1]), lap.lap_time,
                  v=x["speed"], brake=x.get("brake"), throttle=x.get("throttle"))


# -- comparar ------------------------------------------------------------------
def _minimos(v: np.ndarray) -> list[int]:
    """Pontos mais lentos: a velocidade caiu e voltou a subir pelo menos QUEDA."""
    v = np.convolve(np.pad(v, 7, "edge"), np.ones(15) / 15, "valid")
    out, a_descer, alto, baixo = [], False, 0, 0
    for i in range(len(v)):
        if a_descer:
            if v[i] < v[baixo]:
                baixo = i
            elif v[i] > v[baixo] + QUEDA:
                out.append(baixo)
                a_descer, alto = False, i
        elif v[i] > v[alto]:
            alto = i
        elif v[i] < v[alto] - QUEDA:
            a_descer, baixo = True, i
    return out


def _na_curva(x: Volta, antes: int, centro: int, depois: int) -> dict:
    """O que o piloto faz entre o ponto mais lento da curva anterior e o da seguinte."""
    w = int(JUNTA_M / PASSO)
    a, b = max(antes, centro - w), min(depois, centro + w) + 1
    lento = a + int(np.argmin(x.v[a:b]))
    topo = antes + int(np.argmax(x.v[antes:lento + 1]))
    trava = acelera = None
    if x.brake is not None:
        q = np.flatnonzero(x.brake[topo:lento + 1] > 0.1)
        trava = topo + int(q[0]) if len(q) else None
    if x.throttle is not None:
        q = np.flatnonzero(x.throttle[lento:depois + 1] >= 0.95)
        acelera = lento + int(q[0]) if len(q) else None
    return {"lento": lento, "topo": topo, "trava": trava, "acelera": acelera, "vmin": float(x.v[lento]) * 3.6}


def comparar(eu: Volta, ref: Volta) -> dict:
    """Tempo perdido (+) ou ganho (−) em cada curva e na reta a seguir. A soma é a diferença das voltas."""
    if len(eu.d) != len(ref.d) or abs(eu.d[-1] - ref.d[-1]) > PASSO:
        raise ErroReferencia("As duas voltas não são da mesma pista.")
    if np.corrcoef(eu.v, ref.v)[0, 1] < SEMELHANCA:
        raise ErroReferencia("Esta volta não parece ser desta pista: as curvas não batem certo com as tuas.")
    centros: list[int] = []
    for i in sorted(_minimos(eu.v) + _minimos(ref.v)):
        if centros and (i - centros[-1]) * PASSO <= JUNTA_M:
            centros[-1] = min(centros[-1], i, key=lambda k: ref.v[k])
        else:
            centros.append(i)
    delta, n = eu.t - ref.t, len(eu.d) - 1
    pares = []
    for k, c in enumerate(centros):
        antes, depois = centros[k - 1] if k else 0, centros[k + 1] if k + 1 < len(centros) else n
        pares.append((_na_curva(eu, antes, c, depois), _na_curva(ref, antes, c, depois)))
    folga = int(30 / PASSO)
    inicios, fins = [], []
    for a, b in pares:
        ini = min(x["trava"] if x["trava"] is not None else x["topo"] for x in (a, b)) - folga
        inicios.append(max(ini, max(p["lento"] for p in pares[len(inicios) - 1]) + 1 if inicios else 0))
    for k, (a, b) in enumerate(pares):
        limite = inicios[k + 1] if k + 1 < len(pares) else n
        fins.append(min(limite, max(x["acelera"] if x["acelera"] is not None else x["lento"] + folga for x in (a, b))))
    curvas = []
    for k, (a, b) in enumerate(pares):
        ini, fim = inicios[k], fins[k]
        reta = delta[inicios[k + 1] if k + 1 < len(pares) else n] - delta[fim]
        if k + 1 == len(pares):
            reta += delta[inicios[0]]  # a reta da meta conta toda para a última curva
        c = {"m": float(ref.d[b["lento"]]), "perde_curva": float(delta[fim] - delta[ini]), "perde_reta": float(reta),
             "saida_eu": float(eu.v[fim]) * 3.6, "saida_ref": float(ref.v[fim]) * 3.6, "eu": a, "ref": b}
        prox = max(inicios[k + 1] if k + 1 < len(pares) else n, fim + 1)
        c["reta_m"] = (prox - fim) * PASSO
        c["topo_eu"], c["topo_ref"] = float(eu.v[fim:prox + 1].max()) * 3.6, float(ref.v[fim:prox + 1].max()) * 3.6
        c["perde"] = c["perde_curva"] + c["perde_reta"]
        curvas.append(c)
    return {"eu": eu, "ref": ref, "total": float(delta[-1]), "curvas": curvas}


def sinais_setup(cmp: dict) -> list[dict]:
    """O que a comparação sugere sobre o carro: [{'tipo', 'titulo', 'texto'}]. Só conta o que se repete em várias
    retas ou curvas: uma só pode ser vácuo, um erro ou a linha."""
    med = lambda xs: float(np.median(xs))  # noqa: E731
    out = []
    # retas em que os dois saem da curva à mesma velocidade: o que muda dali para a frente é o carro
    retas = [(c["topo_ref"] - c["saida_ref"]) - (c["topo_eu"] - c["saida_eu"]) for c in cmp["curvas"]
             if c["reta_m"] >= 300 and abs(c["saida_ref"] - c["saida_eu"]) <= 4]
    reta = med(retas) if len(retas) >= 2 and (min(retas) >= 2 or max(retas) <= -2) else 0.0
    dif = lambda a, b: [c["ref"]["vmin"] - c["eu"]["vmin"] for c in cmp["curvas"] if a <= c["ref"]["vmin"] < b]  # noqa: E731
    lentas, rapidas = dif(0, 120), dif(170, 999)
    rap = med(rapidas) if len(rapidas) >= 2 and (min(rapidas) > 0 or max(rapidas) < 0) else 0.0
    len_ = med(lentas) if len(lentas) >= 2 and min(lentas) > 0 else 0.0
    if reta >= 3 and rap >= 3:
        out.append({"tipo": "tudo", "titulo": "Um piloto mais rápido ganha-te nas retas e nas curvas rápidas",
                    "texto": "Isso não se explica só com a asa. Pode ser vácuo, menos combustível ou alturas melhores: vê o separador Alturas."})
    elif reta >= 3:
        out.append({"tipo": "arrasto", "titulo": f"Ganhas menos {reta:.0f} km/h nas retas do que um piloto mais rápido",
                    "texto": f"Aconteceu em {len(retas)} retas em que saíram da curva à mesma velocidade. Aponta para asa ou traseira alta a mais"
                             + (", e ainda és mais rápido nas curvas rápidas, por isso tens apoio para dar." if rap <= -3 else ".")})
    elif rap >= 3:
        out.append({"tipo": "apoio", "titulo": f"Um piloto mais rápido passa a mais {rap:.0f} km/h nas curvas rápidas",
                    "texto": "Aconteceu em todas as curvas rápidas. " + ("Em troca, tu és mais rápido nas retas: ele deve levar mais asa." if reta <= -3 else
                             "Pode ser apoio a menos no teu carro ou confiança tua: vê aqui em baixo se o carro te está a fugir.")})
    if len_ >= 3 and rap < 3:
        out.append({"tipo": "mecanica", "titulo": f"Um piloto mais rápido passa a mais {len_:.0f} km/h nas curvas lentas",
                    "texto": "Nas lentas a asa conta pouco. Se o carro sai de frente ou foge aí, é das barras, das molas ou do diferencial; se está equilibrado, é condução."})
    return out


def _curva_em(cmp: dict, m: float) -> dict | None:
    c = min(cmp["curvas"], key=lambda c: abs(c["m"] - m), default=None)
    return c if c and abs(c["m"] - m) <= JUNTA_M else None


def erro_de_entrada(c: dict) -> float | None:
    """Metros a mais que o piloto leva a travar, se por isso passa mais lento do que a referência a meio da curva."""
    a, b = c["eu"], c["ref"]
    if a["trava"] is None or b["trava"] is None or b["vmin"] - a["vmin"] < 2:
        return None
    m = (a["trava"] - b["trava"]) * PASSO
    return m if m >= 6 else None


def aplica(diag, cmp: dict | None) -> None:
    """Junta ao diagnóstico o que só se vê com outro piloto: um erro que se repete em TODAS as voltas parece
    defeito do carro quando o piloto só se compara consigo. Se em pelo menos metade das curvas do sintoma ele trava
    mais tarde e passa mais lento a meio, a causa conta como condução e o setup não muda por causa disso."""
    diag.referencia = cmp
    if not cmp or cmp.get("erro"):
        return
    apex = {c["n"]: c["apex_m"] for c in diag.corners}
    for s in diag.symptoms:
        if s.phase == "saida" or not s.corners:
            continue
        ms = [erro_de_entrada(c) for n in s.corners if n in apex and (c := _curva_em(cmp, apex[n]))]
        ms = [m for m in ms if m]
        if ms and len(ms) * 2 >= len(s.corners) and s.driver_share < 0.5:
            s.driver_share = 0.5
            s.driver_cause = f"travas uns {float(np.median(ms)):.0f} m mais tarde do que um piloto mais rápido e passas mais lento a meio"
            s.pela_referencia = True


# -- guardar -------------------------------------------------------------------
def _ficheiro(root: Path, carro: str, pista: str) -> Path:
    return Path(root) / PASTA / f"{_slug(carro)}__{_slug(pista)}.csv"


def guardar(root: Path, carro: str, pista: str, nome: str, texto: str, **info) -> None:
    """Uma referência por carro e pista; a nova substitui a anterior. Só guarda se o ficheiro servir."""
    if not carro or not pista:
        raise ErroReferencia("Falta saber o carro e a pista.")
    ler_csv(texto)
    f = _ficheiro(root, carro, pista)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(texto, encoding="utf-8")
    f.with_suffix(".json").write_text(json.dumps({"nome": Path(nome).name, "car": carro, "track": pista, "tempo": tempo_no_nome(nome),
                                                  "guardada_em": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"), **info}, ensure_ascii=False, indent=1), encoding="utf-8")


def informacao(root: Path, carro: str, pista: str) -> dict | None:
    """O que se sabe da referência guardada; None se não houver."""
    f = _ficheiro(root, carro, pista)
    if not f.exists():
        return None
    try:
        return json.loads(f.with_suffix(".json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def melhor_tempo(root: Path, carro: str, pista: str) -> float | None:
    """A melhor volta limpa gravada com este carro nesta pista, só pelos metadados."""
    corrige, tempos = correcoes(root), []
    for f in Path(root).glob(f"*/{_slug(carro)}/{_slug(pista)}/*.json"):
        try:
            m = dict(json.loads(f.read_text(encoding="utf-8")), **corrige.get(f.stem, {}))
        except (OSError, ValueError):
            continue
        if m.get("valid", True) and m.get("lap_time") and f.with_suffix(".csv.gz").exists():
            tempos.append(float(m["lap_time"]))
    return min(tempos, default=None)


def tirar(root: Path, carro: str, pista: str) -> None:
    f = _ficheiro(root, carro, pista)
    f.unlink(missing_ok=True)
    f.with_suffix(".json").unlink(missing_ok=True)


def marca(root: Path) -> float:
    """Hora da última mudança nas referências (a pasta conta, para se notar quando uma é tirada)."""
    p = Path(root) / PASTA
    return max((f.stat().st_mtime for f in [p, *p.glob("*.csv")]), default=0.0) if p.is_dir() else 0.0


def analisar(root: Path, carro: str, pista: str, laps: list) -> dict | None:
    """Comparação da melhor volta limpa com a referência guardada; None se não houver referência.
    {'erro': texto} quando há ficheiro mas não dá para comparar."""
    f = _ficheiro(root, carro, pista)
    info = informacao(root, carro, pista)
    if info is None:
        return None
    boas = [l for l in laps if l.meta.get("valid", True)]
    try:
        if not boas:
            raise ErroReferencia("Falta uma volta limpa tua para comparar.")
        eu = de_lap(min(boas, key=lambda l: l.lap_time))
        ref = de_csv(ler_csv(f.read_text(encoding="utf-8")), float(eu.d[-1]), info.get("tempo"))
        return {**comparar(eu, ref), "info": info}
    except ErroReferencia as exc:
        return {"erro": str(exc), "info": info}
