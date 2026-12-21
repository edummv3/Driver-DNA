"""Antes de saíres para a pista: o que mudar já, mal a app sabe o carro, a pista e o tempo.

Junta três coisas:
1. A referência mais recente de pilotos rápidos para este carro e pista
   (referencias.json, atualizado pela pesquisa diária): tempo, velocidade de
   ponta, nível de apoio, pressões a quente e as condições em que foi feita.
2. As condições de agora (ar, pista, chuva), lidas do iRacing.
3. O teu setup atual e o último stint (temperaturas e pressões dos pneus).

Só sugere valores que o jogo aceita: o novo valor vem da tabela de saltos
(manual ou aprendido). Quando o salto ainda não é conhecido, diz o sentido e
quanto, e o valor final é o que o jogo mostrar.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

REF_FILE = Path(__file__).resolve().parent / "referencias.json"
ASA_PASSO = 2.0  # graus de asa de cada vez: 4 de uma vez soltou a traseira em pista (Monza, 20/12/2026)
ASA_PERTO_MAX = 1.5  # só se sugere tirar asa a esta distância do máximo
S_POR_GRAU = (0.02, 0.035)  # segundos por volta por °C de pista a mais (estimativa, GT3 em pista seca)


def carrega_refs(path: Path = REF_FILE) -> list[dict]:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")).get("entradas", [])
    except (OSError, ValueError):
        return []


def referencia(car: str, track: str, refs: list[dict] | None = None) -> dict | None:
    """A entrada mais recente para este carro e pista (os nomes do iRacing contêm as chaves)."""
    c, t = (car or "").lower(), (track or "").lower()
    cands = [r for r in (refs if refs is not None else carrega_refs())
             if r.get("carro", "").lower() in c and r.get("pista", "").lower() in t]
    return max(cands, key=lambda r: r.get("data", "")) if cands else None


def _lap(s):
    m, x = divmod(s, 60)
    return f"{int(m)}:{x:06.3f}".replace(".", ",")


def tempo_esperado(ref: dict, cond: dict) -> dict | None:
    """Tempo da referência corrigido para a temperatura da pista de agora (estimativa)."""
    base = ref.get("volta_qualificacao_s")
    rt, ct = (ref.get("condicoes") or {}).get("track_c"), (cond or {}).get("track_c")
    if not base:
        return None
    if rt is None or ct is None or bool((ref.get("condicoes") or {}).get("wet")) != bool(cond.get("wet")):
        return {"base": base, "lo": base, "hi": base, "dif_c": None}
    d = ct - rt
    lo, hi = (base + d * S_POR_GRAU[0], base + d * S_POR_GRAU[1]) if d > 0 else (base + d * S_POR_GRAU[1], base + d * S_POR_GRAU[0])
    return {"base": base, "lo": lo, "hi": hi, "dif_c": d}


def _move(table, p, clicks):
    """(novo valor ou None, nota) com um valor que o jogo aceita."""
    if p is None or clicks is None:
        return None, "por confirmar"
    return table.target(p, clicks)


def _asa(params, table, ref, out):
    wing = params.get("wing")
    t = table.spec.get("targets", {})
    md, mdr = t.get("max_downforce", {}), t.get("min_drag", {})
    if not (wing and wing.value.is_number and md.get("wing") and mdr.get("wing") is not None):
        return
    vref = ref.get("vmax_kmh") if ref and ref.get("vmax_sem_vacuo") else None  # com vácuo a velocidade engana
    baixo = (ref or {}).get("apoio") == "baixo" or (vref is not None and vref >= 265)
    if not baixo:
        return
    if wing.value.num < md["wing"] - ASA_PERTO_MAX:
        return  # já não está no máximo: a partir daqui decide o que se mede em pista
    goal = max(mdr["wing"], wing.value.num - ASA_PASSO)
    info = table.info(wing)
    n = -int(round((wing.value.num - goal) / info.step)) if info.step else None
    tgt, note = _move(table, wing, n)
    out.append({
        "id": "asa", "titulo": "Menos asa", "param": wing.name, "de": wing.value.raw,
        "para": tgt.raw if tgt is not None else f"cerca de {goal:g}°", "cliques": n, "nota": note,
        "porque": (f"Esta pista pede pouco apoio: os mais rápidos chegam a {vref:.0f} km/h na reta" if vref else "Esta pista pede pouco apoio")
                  + f" e a tua asa está em {wing.value.raw}, perto do máximo. Asa a mais tira velocidade em todas as retas.",
        "depois": "Menos asa solta a traseira nas curvas médias e rápidas. Se a sentires fugir, sobe a asa 1 grau.",
        "fonte": (ref or {}).get("fonte", "") + "; " + t.get("downforce_src", ""),
    })


def _pressoes(params, table, ref, out, exemplos=None):
    """Pista seca: a pressão a frio dos GT3 fica no mínimo que o jogo aceita (159 kPa no Corvette).

    As fontes não concordam na pressão a quente certa (150 a 184 kPa), por isso a pressão a quente
    de referência é só informação e nunca decide a pressão a frio."""
    alvo = (ref or {}).get("pressoes_quente_kpa") or {}
    for eixo, cs, nome in (("f", ("lf", "rf"), "à frente"), ("r", ("lr", "rr"), "atrás")):
        frio = [params.get(f"pressure_{c}") for c in cs]
        if not all(f and f.value.is_number for f in frio):
            continue
        sp = table.spec.get("params", {}).get(f"pressure_{cs[0]}", {})
        lo, _ = table.limites(frio[0])
        if lo is None or not sp.get("seco_no_minimo") or max(f.value.num for f in frio) <= lo + 1e-9:
            continue
        # Só com prova: os setups de referência desta pista usam o mínimo (sem exemplos não se mexe).
        from .biblioteca import intervalo

        iv = intervalo(exemplos or [], frio[0].pid, frio[0].value.unit)
        if iv is None or iv["max"] > lo + 1e-9:
            continue
        info = table.info(frio[0])
        n = -int(round((frio[0].value.num - lo) / info.step)) if info.step else None
        tgt, note = _move(table, frio[0], n)
        quente = [params.get(f"hot_pressure_{c}") for c in cs]
        porque = f"Os {iv['n']} setups de referência desta pista usam o mínimo que o jogo aceita ({lo:g} kPa)."
        if all(q and q.value.is_number and q.value.unit == "kpa" for q in quente) and all(c in alvo for c in cs) \
                and any(abs(q.value.num - f.value.num) >= 0.5 for q, f in zip(quente, frio)):
            porque += (f" Para informação: a quente chegaste a {sum(q.value.num for q in quente) / 2:.0f} kPa; "
                       f"um piloto rápido andou nos {sum(alvo[c] for c in cs) / 2:.0f} kPa.")
        out.append({
            "id": f"pressao_{eixo}", "titulo": f"Pressão a frio {nome} no mínimo",
            "param": f"Pressão de início ({' e '.join(c.upper() for c in cs)})", "de": frio[0].value.raw,
            "para": tgt.raw if tgt is not None else f"{lo:g} kPa", "cliques": n, "nota": note if tgt is not None else "limite do jogo",
            "porque": porque,
            "depois": "Muda os dois lados do eixo por igual.",
            "fonte": sp.get("src", ""),
        })


def _cambagem(params, table, out):
    from .advisor import tyre_report

    ty = tyre_report(params, table)
    if not ty.get("available"):
        return
    for eixo, cs, nome in (("f", ("lf", "rf"), "dianteira"), ("r", ("lr", "rr"), "traseira")):
        rows = [r for r in ty["rows"] if r["c"] in cs]
        if len(rows) < 2:
            continue
        spread = sum(r["spread"] for r in rows) / len(rows)
        if spread <= 10:
            continue
        p = params.get(f"camber_{cs[0]}")
        if not (p and p.value.is_number):
            continue
        k = max(1, min(6, round((spread - 6) / 3)))  # ~0,1° por cada 3 °C a mais do que o ideal
        step = table.info(p).step
        tgt, note = _move(table, p, k if step else None)
        if tgt is not None and tgt.num is not None and tgt.num < p.value.num:  # menos negativa = valor maior
            tgt, note = _move(table, p, -k)
        out.append({
            "id": f"camber_{eixo}", "titulo": f"Cambagem {nome} menos negativa", "param": f"Camber ({' e '.join(c.upper() for c in cs)})",
            "de": p.value.raw, "para": tgt.raw if tgt is not None else f"{k} clique{'s' if k > 1 else ''} menos negativa", "cliques": k, "nota": note,
            "porque": f"No último stint o interior dos pneus {'da frente' if eixo == 'f' else 'de trás'} ficou {spread:.0f} °C mais quente do que o exterior: "
                      "a roda está demasiado inclinada e só trabalha a borda de dentro.",
            "depois": "Muda os dois lados do eixo por igual. Ideal: interior 0 a 10 °C mais quente.",
            "fonte": "Leitura das temperaturas pelo manual (p. 12)",
        })


def pneus_novos(params: dict, table) -> bool:
    """As temperaturas são do último stint: só servem para um conselho enquanto não se mexer na cambagem ou na pressão.

    Sem isto, depois de aplicar a mudança a app voltava a pedi-la com as mesmas temperaturas.
    """
    raw = lambda pre: {k: p.value.raw for k, p in sorted(params.items()) if k.startswith(pre) and p.value}
    temps, mexe = raw("temps_"), {**raw("camber_"), **raw("pressure_")}
    if not temps:
        return False
    f = table.path.parent / "pneus_medidos.json"
    try:
        visto = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        visto = {}
    if visto.get("temps") == temps:
        return visto.get("mexe") == mexe
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"temps": temps, "mexe": mexe}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return True


def plano(car: str, track: str, cond: dict, params: dict, table, refs: list[dict] | None = None) -> dict:
    """{'ref', 'tempo', 'condicoes', 'mudancas' (no máximo 3, pela ordem de ganho), 'avisos'}."""
    from .engine import conditions_advice

    cond = dict(cond or {})
    if "wet" not in cond and cond:
        cond["wet"] = bool(cond.get("declared_wet", 0) >= 0.5 or cond.get("wetness", 0) >= 3)
    ref = referencia(car, track, refs)
    mud: list[dict] = []
    if not cond.get("wet"):
        _asa(params, table, ref, mud)
        if pneus_novos(params, table):
            exemplos = []
            if getattr(table, "path", None) is not None and table.spec.get("id"):
                from .biblioteca import carrega

                exemplos = carrega(Path(table.path).parent.parent.parent, table.spec["id"], track)
            _pressoes(params, table, ref, mud, exemplos)
            _cambagem(params, table, mud)
    avisos = [c for c in conditions_advice(cond, params, table) if c["kind"] in ("aviso", "sugestao")] if cond else []
    tempo = tempo_esperado(ref, cond) if ref else None
    return {"ref": ref, "tempo": tempo, "condicoes": cond, "mudancas": mud[:3], "avisos": avisos}


def sem_choque(sugg: list, mudancas: list) -> list:
    """Tira das sugestões de equilíbrio as que mexem no mesmo parâmetro e eixo que o plano de arranque
    (senão a app pedia menos cambagem em cima e mais cambagem em baixo)."""
    ids = {m["id"] for m in mudancas}

    def choca(r):
        if r.base == "wing":
            return "asa" in ids
        if r.base in ("camber", "pressure"):
            nome = "camber" if r.base == "camber" else "pressao"
            eixos = {"f": {"f", "lf", "rf"}, "r": {"r", "lr", "rr"}}
            return any(f"{nome}_{e}" in ids and cantos & set(r.locs) for e, cantos in eixos.items())
        return False

    return [s for s in sugg if not choca(s.remedy)]


def texto_tempo(pl: dict) -> str:
    ref, t = pl.get("ref"), pl.get("tempo")
    if not ref or not t:
        return ""
    rc = ref.get("condicoes") or {}
    s = f"Referência: {_lap(t['base'])} em qualificação"
    if rc.get("track_c") is not None:
        s += f" com a pista a {rc['track_c']:.0f} °C"
    if t.get("dif_c") is not None and abs(t["dif_c"]) >= 3:
        pc = (pl.get("condicoes") or {}).get("track_c")
        s += (f". Com a pista a {pc:.0f} °C, um tempo igualmente bom anda entre {_lap(t['lo'])} e {_lap(t['hi'])}"
              " (estimativa)")
    return s + "."


def resumo_curto(pl: dict) -> list[str]:
    """Linhas curtas para a janela da app."""
    out = [f"{m['titulo']}: {m['de']} → {m['para']}" for m in pl.get("mudancas", [])]
    out += [a["txt"] for a in pl.get("avisos", [])]
    return out
