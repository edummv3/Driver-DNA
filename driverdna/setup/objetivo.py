"""Para que é o setup: qualificação, corrida ou endurance. Cada tipo é um setup à parte.

É o piloto que escolhe. O iRacing só sugere: numa corrida (também no treino e no aquecimento dessa
corrida) o jogo dá a duração; num treino livre ou num teste não diz para que corrida é o treino.

Nada daqui muda a folha sozinho. O combustível e a evolução ao longo do stint saem das voltas do
piloto ("medido"); o que é só teoria aparece com esse nome.
"""

from __future__ import annotations

import json
import math
import os
import re
import statistics
import threading
from pathlib import Path

TIPOS = {"qualificacao": "Qualificação", "corrida": "Corrida de 1 hora", "endurance": "Endurance"}
ENDURANCE_MIN = 90.0  # convenção: acima disto a sugestão é endurance
CARGA_L = 8.0  # duas a três voltas de combustível: acima disto o peso já se nota no tempo
FOLGA_VOLTAS = 2  # a volta de formação e uma de reserva
RITMO_CERTO_S = 0.03  # com uma incerteza maior do que isto (s por volta) ainda não se sabe como evolui o ritmo
_trinco = threading.Lock()


# -- o que o iRacing diz -----------------------------------------------------
def _num(x) -> float | None:
    """'3600.0000 sec' -> 3600.0; 'unlimited' -> None."""
    m = re.match(r"\s*(\d+(?:\.\d+)?)", str(x if x is not None else ""))
    v = float(m.group(1)) if m else 0.0
    return v if v > 0 else None


def do_jogo(sessoes: list, atual, driver: dict) -> dict:
    """Tipo e duração da corrida a partir da informação de sessão do iRacing. 'tipo' vazio = o jogo não diz."""
    out = {"tipo": "", "minutos": None, "voltas": None, "voltas_quali": None, "tanque_l": None, "em_quali": False}
    cap = _num(driver.get("DriverCarFuelMaxLtr"))
    if cap:
        pct = driver.get("DriverCarMaxFuelPct")
        out["tanque_l"] = round(cap * (float(pct) if pct else 1.0), 1)
    agora = next((s for s in sessoes if s.get("SessionNum") == atual), {})
    quali = [s for s in sessoes if "qualify" in str(s.get("SessionType", "")).lower()]
    corridas = [s for s in sessoes if str(s.get("SessionType", "")).lower() == "race"]
    if quali:
        out["voltas_quali"] = _num(quali[-1].get("SessionLaps"))
    if corridas:
        c = corridas[-1]
        seg, out["voltas"] = _num(c.get("SessionTime")), _num(c.get("SessionLaps"))
        out["minutos"] = seg / 60 if seg else None
        volta = _num(driver.get("DriverCarEstLapTime"))
        dura = [x for x in (out["minutos"], out["voltas"] * volta / 60 if out["voltas"] and volta else None) if x]
        out["tipo"] = "endurance" if dura and min(dura) > ENDURANCE_MIN else "corrida"
    out["em_quali"] = agora in quali
    return out


# -- guardar e ler -----------------------------------------------------------
def ficheiro(root: Path) -> Path:
    return Path(root) / "setup" / "objetivo.json"


def _ativos(root: Path) -> Path:
    return Path(root) / "setup" / "ativo.json"


def _le(f: Path) -> dict:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _muda(f: Path, altera):
    """Aplica altera(d) ao ficheiro; só o escreve se alguma coisa mudou, porque a hora dele refaz o relatório."""
    with _trinco:
        d = _le(f)
        antes = json.dumps(d, sort_keys=True)
        altera(d)
        if json.dumps(d, sort_keys=True) == antes:
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, f)


def guarda_jogo(root: Path, car: str, track: str, jogo: dict):
    _muda(ficheiro(root), lambda d: d.setdefault("jogo", {}).update({f"{car}|{track}": jogo}))


# Um setup é um carro, uma pista e um tipo. Em objetivo.json:
#   setups   {carro|pista: {tipo: duração}}  os que o piloto começou
#   antigas  {carro|pista: tipo}             a que setup pertencem as voltas gravadas antes de haver tipo
#   garagem  {carro: [pista, tipo]}          de que setup é o último que se leu na garagem
# Em ativo.json, o tipo aberto em cada carro e pista: é para esse que contam as voltas novas.
def escolher(root: Path, car: str, track: str, tipo: str):
    """Começa um setup deste tipo e abre-o. 'sessao' = a corrida que o iRacing indica, com a duração dela.
    Vazio = nenhum aberto."""
    if tipo and tipo != "sessao" and tipo not in TIPOS:
        raise ValueError(tipo)
    chave, antes = f"{car}|{track}", ativo(root, car, track)
    esc = {"minutos": 60.0 if tipo == "corrida" else None, "voltas": None, "sessao": False}
    if tipo == "sessao":
        jogo = _le(ficheiro(root)).get("jogo", {}).get(chave) or {}
        if not jogo.get("tipo"):
            raise ValueError("o iRacing não indica nenhuma corrida")
        tipo, esc = jogo["tipo"], {"minutos": jogo["minutos"], "voltas": jogo["voltas"], "sessao": True}
    if tipo:
        def comeca(d):
            d.setdefault("setups", {}).setdefault(chave, {})[tipo] = esc
            d.setdefault("antigas", {}).setdefault(chave, antes or tipo)

        _muda(ficheiro(root), comeca)
    _muda(_ativos(root), lambda d: d.update({chave: tipo}))


def abrir(root: Path, car: str, track: str, tipo: str):
    """Volta a um setup já começado, sem lhe mexer na duração."""
    d, chave = _le(ficheiro(root)), f"{car}|{track}"
    if tipo not in (d.get("setups", {}).get(chave) or {}):
        antigo = d.get("escolha", {}).get(chave) or {}  # versão anterior: a corrida do jogo guarda a duração que tinha
        if antigo.get("tipo") != tipo:
            return escolher(root, car, track, tipo)
        esc = {k: antigo.get(k) for k in ("minutos", "voltas", "sessao")}

        def passa(d):
            d.setdefault("setups", {}).setdefault(chave, {})[tipo] = esc
            d.setdefault("antigas", {}).setdefault(chave, tipo)

        _muda(ficheiro(root), passa)
    _muda(_ativos(root), lambda d: d.update({f"{car}|{track}": tipo}))


def ativo(root: Path, car: str, track: str) -> str:
    chave, d = f"{car}|{track}", _le(_ativos(root))
    if chave in d:
        return d[chave]
    return (_le(ficheiro(root)).get("escolha", {}).get(chave) or {}).get("tipo", "")  # versão anterior


def abertos(root: Path) -> list[tuple[str, str, str]]:
    """[(carro, pista, tipo)] abertos em cada carro e pista, tenham ou não voltas."""
    return [(*k.split("|", 1), t) for k, t in _le(_ativos(root)).items() if t]


def na_garagem(root: Path, car: str, track: str):
    """O setup lido na garagem é o do tipo aberto nesta pista: nenhum outro setup deste carro o deve usar."""
    _muda(ficheiro(root), lambda d: d.setdefault("garagem", {}).update({car: [track, ativo(root, car, track)]}))


def e_da_garagem(root: Path, car: str, track: str, tipo: str) -> bool:
    g = _le(ficheiro(root)).get("garagem", {}).get(car)
    return g is None or g == [track, tipo]


def tipo_das_voltas(root: Path):
    """meta -> tipo do setup a que a volta pertence ('' se ainda ninguém escolheu)."""
    antigas = _le(ficheiro(root)).get("antigas", {})

    def tipo(meta: dict) -> str:
        car, track = meta.get("car", "?"), meta.get("track", "?")
        return meta.get("objetivo") or antigas.get(f"{car}|{track}") or ativo(root, car, track)

    return tipo


def separa(root: Path, laps) -> dict:
    """{(carro, pista, tipo): voltas}. Setups de tipos diferentes nunca partilham testes nem conclusões."""
    tipo, out = tipo_das_voltas(root), {}
    for l in laps:
        out.setdefault((l.meta.get("car", "?"), l.meta.get("track", "?"), tipo(l.meta)), []).append(l)
    return out


def ler(root: Path | None, car: str, track: str, tipo: str | None = None) -> dict:
    """Um setup deste carro e pista (sem 'tipo', o que está aberto; vazio se ainda não há) e o que o iRacing sugere."""
    d, chave = _le(ficheiro(root)) if root is not None else {}, f"{car}|{track}"
    jogo = d.get("jogo", {}).get(chave) or {}
    if tipo is None:
        tipo = ativo(root, car, track) if root is not None else ""
    antigo = d.get("escolha", {}).get(chave) or {}
    esc = d.get("setups", {}).get(chave, {}).get(tipo) or (antigo if antigo.get("tipo") == tipo else {})
    sugere = "Qualificação" if jogo.get("em_quali") else nome(jogo.get("tipo", ""), jogo.get("minutos"), jogo.get("voltas"))
    out = {"tipo": tipo, "minutos": esc.get("minutos"), "voltas": esc.get("voltas"), "da_sessao": bool(esc.get("sessao")),
           "voltas_quali": jogo.get("voltas_quali"), "tanque_l": jogo.get("tanque_l"), "sugere": sugere,
           "sugere_tipo": "qualificacao" if jogo.get("em_quali") else jogo.get("tipo", ""),
           "corrida_jogo": nome(jogo.get("tipo", ""), jogo.get("minutos"), jogo.get("voltas"))}
    out["nome"] = nome(out["tipo"], out["minutos"], out["voltas"])
    return out


def nome(tipo: str, minutos=None, voltas=None) -> str:
    if tipo not in ("corrida", "endurance"):
        return TIPOS.get(tipo, "")
    base = "Corrida" if tipo == "corrida" else "Endurance"
    if minutos:
        h = minutos / 60
        return f"{base} de " + (f"{h:g} hora{'s' if h > 1 else ''}".replace(".", ",") if h >= 1 and (h * 2).is_integer() else f"{minutos:.0f} min")
    return f"{base} de {voltas:.0f} voltas" if voltas else base


# -- comparar stints ---------------------------------------------------------
def carga(st) -> float | None:
    """Litros com que o carro saiu: o máximo medido no início das voltas, ou o valor da garagem."""
    ls = [float(l.data["fuel"][0]) for l in st.laps if len((getattr(l, "data", None) or {}).get("fuel", ())) > 0]
    if ls and max(ls) > 0:
        return max(ls)
    p = (st.params or {}).get("fuel")
    return p.value.base()[0] if p is not None and p.value is not None and p.value.is_number else None


def _quali(st) -> bool | None:
    tipos = [l.meta["objetivo"] for l in st.laps if l.meta.get("objetivo")]
    return statistics.mode(tipos) == "qualificacao" if tipos else None


def diferenca(a, b) -> str:
    """Porque é que os tempos de dois stints não se podem comparar, ou ''. O que não se sabe não conta."""
    ca, cb = carga(a), carga(b)
    if ca is not None and cb is not None and abs(ca - cb) > CARGA_L:
        return f"O combustível passou de {ca:.0f} para {cb:.0f} L: o peso também muda o tempo."
    qa, qb = _quali(a), _quali(b)
    if qa is not None and qb is not None and qa != qb:
        return "Umas voltas foram para a qualificação e as outras para a corrida."
    return ""


# -- ao longo do stint -------------------------------------------------------
def _seguidas(laps) -> list:
    """A maior série de voltas limpas sem ir às boxes, já com os pneus quentes."""
    from .diagnose import AQUECE

    ordem = sorted(laps, key=lambda l: (l.meta.get("recorded_at", ""), l.meta.get("lap_index", 0)))
    melhor, serie, ant = [], [], None
    for l in ordem:
        n = l.meta.get("volta_stint")
        if n is None:
            continue
        if ant is not None and n <= ant:
            serie = []
        ant = n
        if l.meta.get("valid", True) and n > AQUECE:
            serie.append(l)
        if len(serie) > len(melhor):
            melhor = list(serie)
    return melhor


def evolucao(st, analisar) -> dict | None:
    """O que muda no carro e no ritmo do princípio para o fim da maior série. analisar(voltas) -> diagnóstico.

    Sem número mínimo de voltas: só se diz o que a variação normal do piloto já deixa ver."""
    import numpy as np

    from .advisor import _zona
    from .diagnose import t975

    ls = _seguidas(st.laps)
    out: dict = {"n": len(ls)}
    if len(ls) < 3:  # com duas voltas não há tendência
        return out
    x, y = np.array([l.meta["volta_stint"] for l in ls], float), np.array([l.lap_time for l in ls], float)
    ok = np.abs(y - np.median(y)) < 1.5  # uma volta com um erro ou trânsito não decide a tendência
    if ok.sum() >= 3:
        x, y = x[ok], y[ok]
        dx = x - x.mean()
        m = float((dx * y).sum() / (dx**2).sum())
        res = y - y.mean() - m * dx
        erro = t975(len(x) - 2) * max(float(np.sqrt((res**2).sum() / (len(x) - 2))), 0.05) / float(np.sqrt((dx**2).sum()))
        if erro <= RITMO_CERTO_S or abs(m) > erro:
            out["s_volta"], out["certo"] = m, abs(m) > max(erro, 0.01)
    meio = len(ls) // 2
    da, db = analisar(ls[:meio]), analisar(ls[meio:])
    if da is not None and db is not None:
        zonas = [(ph, cl, z) for ph in ("entrada", "meio", "saida") for cl in ("lenta", "media", "rapida") if (z := _zona(da, db, ph, cl))]
        mudam = [(abs(z[0]), ph, cl, z[0]) for ph, cl, z in zonas if abs(z[0]) > max(0.35, 2 * z[1])]
        if zonas:
            out["zona"] = max(mudam)[1:] if mudam else None
    return out


# -- o que isto quer dizer para o setup --------------------------------------
def consumo(stints, molhado: bool = False) -> tuple[float | None, float | None, int]:
    """(litros por volta, segundos por volta, voltas) nas voltas limpas com o mesmo piso.
    As voltas de boxes têm reabastecimento (gasto negativo) ou partes paradas."""
    ls = [l for s in stints or [] if (getattr(s, "cond", None) or {}).get("wet", False) == molhado for l in s.laps
          if l.meta.get("valid", True) and (l.meta.get("fuel_used") or 0) > 0]
    ts = [l.lap_time for l in ls if getattr(l, "lap_time", None)]
    return (statistics.median(l.meta["fuel_used"] for l in ls) if ls else None, statistics.median(ts) if ts else None, len(ls))


PH = {"entrada": "à entrada", "meio": "a meio", "saida": "à saída"}
CL = {"lenta": "das curvas lentas", "media": "das curvas médias", "rapida": "das curvas rápidas"}
TEORIA = {
    "qualificacao": "Com pouco combustível o carro fica mais leve e pode ficar mais alto. Confirma as alturas na garagem depois de o tirares.",
    "corrida": "O carro começa pesado e acaba leve. Um setup que só é bom com o depósito quase vazio pode custar tempo no início.",
    "endurance": "Uma traseira mais presa costuma cansar menos e poupar os pneus de trás, mesmo que custe um pouco numa volta só.",
}


def _litros(l: float, p) -> str:
    """Na unidade que o piloto tem na garagem, sempre arredondado para cima."""
    if p is not None and p.value is not None and p.value.unit == "gal":
        return f"{math.ceil(l / 3.785412 * 10) / 10:.1f} gal".replace(".", ",")
    return f"{math.ceil(l - 1e-9)} L"


def _combustivel(o: dict, stints, fuel, molhado: bool) -> tuple[str, str]:
    """(estado, frase): estado 'medido' ou 'nao_sei'."""
    c, t, n = consumo(stints, molhado)
    if n < 2 or not c or not t:  # uma volta só não mostra se o gasto se repete
        return "nao_sei", f"Combustível: ainda não medi quanto gastas nesta pista {'à chuva' if molhado else 'em seco'}. Aparece com as tuas voltas limpas."
    gasto = f"{c:.2f} L por volta".replace(".", ",")
    tanque = o.get("tanque_l")
    if o["tipo"] == "qualificacao":
        lanc = int(o["voltas_quali"]) if o.get("voltas_quali") else None
        k = (lanc or 2) + 2
        l = min(k * c, tanque or 1e9)
        de = f"{lanc} voltas lançadas que o jogo dá" if lanc else "2 voltas lançadas"
        return "medido", f"Combustível: {_litros(l, fuel)} chegam para {de}, mais a de saída e uma de reserva. Gastas {gasto}."
    voltas = [x for x in (o.get("voltas"), math.ceil(o["minutos"] * 60 / t) if o.get("minutos") else None) if x]
    autonomia = int(tanque // c) if tanque else None
    if not voltas:
        if not autonomia:
            return "nao_sei", f"Combustível: gastas {gasto}, mas ainda não sei quanto leva o depósito. A app lê isso quando abrires o iRacing com este carro."
        return "medido", (f"Combustível: gastas {gasto}. Um depósito cheio ({_litros(tanque, fuel)}) dá {autonomia} voltas, cerca de {autonomia * t / 60:.0f} min. "
                          "Não sei quanto dura a corrida, por isso não conto as paragens.")
    v = int(min(voltas))
    precisa = (v + FOLGA_VOLTAS) * c
    txt = f"Combustível: {_litros(precisa, fuel)} para cerca de {v} voltas, mais a de formação e uma de reserva. Gastas {gasto}."
    if not tanque:
        return "medido", txt + " Ainda não sei se cabe tudo no depósito."
    if precisa <= tanque:
        return "medido", txt + " Cabe no depósito, sem parar."
    p = math.ceil(precisa / tanque) - 1
    return "medido", txt + f" O depósito leva {_litros(tanque, fuel)} ({autonomia} voltas): pelo menos {p} {'paragem' if p == 1 else 'paragens'}."


def _ao_longo(ev: dict | None) -> list[tuple[str, str]]:
    """Só o que já se mediu. A saída longa que falta só se propõe com o setup pronto (report)."""
    out, ev = [], ev or {}
    if ev.get("s_volta") is not None:
        m = ev["s_volta"]
        out.append(("medido", f"Ritmo em {ev['n']} voltas seguidas: " + (f"{'perdes' if m > 0 else 'ganhas'} {abs(m):.2f} s por volta".replace(".", ",") if ev["certo"] else "mantém-se igual")
                    + ", já a contar com o carro a ficar mais leve."))
    if "zona" in ev:
        z = ev["zona"]
        out.append(("medido", f"Do princípio para o fim, {PH[z[0]]} {CL[z[1]]}, {'o carro passa a sair mais de frente' if z[2] > 0 else 'a traseira fica mais solta'}. "
                    "Afina a pensar no fim do stint." if z else "O equilíbrio do carro não muda do princípio para o fim."))
    return out


def plano(o: dict, stints, params: dict, last=None, molhado: bool = False) -> dict:
    """O objetivo com as linhas a mostrar: [(estado, frase)], estado 'medido', 'nao_sei' ou 'teoria'."""
    if not o["tipo"]:
        return {**o, "linhas": [], "evoluiu": False}
    linhas = [_combustivel(o, stints, params.get("fuel"), molhado)]
    longo = _ao_longo(getattr(last, "evolucao", None)) if o["tipo"] != "qualificacao" else []
    linhas += longo
    return {**o, "evoluiu": len(longo) == 2, "linhas": [*linhas, ("teoria", TEORIA[o["tipo"]])]}
