"""Junta tudo: voltas gravadas -> stints por setup -> diagnóstico -> sugestões e testes."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import conforto
from .advisor import advise, evaluate
from .arranque import plano
from .diagnose import analyse_stint, anuladas, centros, despistes, fit_steer, junta_anuladas, junta_despistes
from .objetivo import diferenca, e_da_garagem, evolucao, separa
from .params import from_raw_dict
from .setup_completo import _diferentes
from .table import SetupTable


@dataclass
class Stint:
    car: str
    track: str
    setup_hash: str
    params: dict
    laps: list
    diag: object = None
    evolucao: dict | None = None  # o que muda ao longo do stint (objetivo.evolucao)
    sente: str = ""  # o que o piloto disse deste setup (conforto.SENTE)

    @property
    def cond(self) -> dict:
        """Condições medianas do stint: ar e pista (°C), chuva (%), molhado (sim/não)."""
        import statistics

        out = {}
        for k in ("air_c", "track_c", "rain_pct", "wetness", "declared_wet"):
            vals = [l.meta["cond"][k] for l in self.laps if isinstance(l.meta.get("cond"), dict) and k in l.meta["cond"]]
            if vals:
                out[k] = statistics.median(vals)
        if out:
            out["wet"] = bool(out.get("declared_wet", 0) >= 0.5 or out.get("wetness", 0) >= 3)
        return out

    @property
    def start(self) -> str:
        # 'feita_em' é a hora de cada volta; 'recorded_at' é a hora a que o gravador (ou a app) abriu
        return min(l.meta.get("feita_em") or l.meta.get("recorded_at", "") for l in self.laps)


def build_stints(laps) -> dict:
    """{(carro, pista): [Stint por ordem de tempo]} - só voltas com setup gravado."""
    groups: dict = {}
    for l in laps:
        m = l.meta
        if not m.get("setup"):
            continue
        key = (m.get("car", "?"), m.get("track", "?"))
        groups.setdefault(key, []).append(l)
    out = {}
    for key, ls in groups.items():
        ls.sort(key=lambda l: (l.meta.get("recorded_at", ""), l.meta.get("lap_index", 0)))
        stints = []
        for l in ls:
            h = l.meta.get("setup_hash")
            if stints and stints[-1].setup_hash == h:
                stints[-1].laps.append(l)
            else:
                stints.append(Stint(key[0], key[1], h, from_raw_dict(l.meta["setup"], l.meta.get("setup_paths")), [l]))
        out[key] = stints
    return out


def analisa(stints: list, table, root: Path | None = None) -> None:
    """Diagnóstico de cada stint, com a mesma direção e as mesmas curvas para todos se poderem comparar."""
    L = table.spec.get("wheelbase_m", 2.7)
    max_rpm = table.spec.get("redline_rpm") or (stints[-1].laps[0].meta.get("max_rpm", 0) if stints else 0)
    validas = [l for st in stints for l in st.laps if l.meta.get("valid", True)]
    steer = fit_steer(validas, L, table.spec.get("steer_ratio")) if len(validas) >= 2 else None
    curvas = centros(validas) if len(validas) >= 2 else None
    for st in stints:
        table.registar(st.params)  # entre stints podem ter sido vários cliques: nunca conta como um
        st.diag = analyse_stint(st.laps, L=L, max_rpm=max_rpm, steer=steer, centres=curvas)
    ultimo = next((s for s in reversed(stints) if s.diag is not None), None)
    if ultimo:
        try:
            ultimo.evolucao = evolucao(ultimo, lambda ls: analyse_stint(ls, L=L, max_rpm=max_rpm, steer=steer, centres=curvas))
        except Exception:  # é um extra: nunca impede o resto
            import traceback

            traceback.print_exc()
    if root is not None and ultimo:
        from ..referencia import analisar, aplica

        try:  # só com as voltas do setup atual: as de outro setup não dizem nada deste
            aplica(ultimo.diag, analisar(root, ultimo.car, ultimo.track, ultimo.laps))
        except Exception:  # a volta de outro piloto é um extra
            import traceback

            traceback.print_exc()


def aero_medida(table, car: str, track: str, stints: list, pastas=None):
    """Lê os .ibt novos e devolve uma função: params -> (alturas medidas, decisão sobre asa e alturas)."""
    from . import alturas as alt
    from .arranque import referencia
    from .params import to_raw_dict
    from .setup_completo import asa_manual, com_manual
    from .straights import compare, vmax_sem_vacuo

    alt.atualiza(table, car, pastas)
    ref = referencia(car, track)

    def decide(params: dict) -> tuple[dict | None, dict]:
        atual = alt.plataforma(to_raw_dict(params))
        # o equilíbrio e a velocidade na reta têm de ser do setup que está no carro
        st = next((s for s in reversed(stints) if s.diag is not None and alt.igual(alt.plataforma(to_raw_dict(s.params)), atual)), None)
        retas = None
        if st:
            limpas, comp = [l for l in st.laps if l.meta.get("valid", True)], st.laps[0].meta.get("track_length", 0)
            retas = {**compare(limpas, comp, car), "vmax_sem_vacuo": vmax_sem_vacuo(limpas, comp)}
        al = alt.ultimas(table, track, atual)
        diag = st.diag if st else None
        cj = alt.conjunto(params, table, al, diag, retas, ref, stints)
        # com o carro sem pedir nada, a asa parte do apoio que o manual dá à pista (só há tabela para GT3 em seco)
        gt3 = (table.spec.get("class") or ("GT3" if "gt3" in car.lower() else "")) == "GT3"
        if gt3 and not (stints and (stints[-1].cond or {}).get("wet")):
            cj = com_manual(cj, asa_manual(params, table, track, diag, stints), bool(diag and alt._perde_na_reta(diag, retas, ref)))
        return al, cj

    return decide


def run(laps, root: Path, pastas=None) -> list[dict]:
    """Uma análise por setup (carro, pista e tipo), com o stint mais recente e o histórico de testes."""
    results = []
    for (car, track, tipo), voltas in separa(root, [l for l in laps if l.meta.get("setup")]).items():
        stints = build_stints(voltas)[(car, track)]
        da_garagem = e_da_garagem(root, car, track, tipo)  # senão o que está na garagem é de outro setup deste carro
        table = SetupTable(root, car)
        analisa(stints, table, root)
        respostas = conforto.ler(root, car, track, tipo)
        for s in stints:
            s.sente = respostas.get(conforto.impressao(s.params), "")
        history = []
        for a, b in zip(stints, stints[1:]):
            ev = evaluate({"params": a.params, "laps": a.laps, "diag": a.diag},
                          {"params": b.params, "laps": b.laps, "diag": b.diag})
            ev["from"], ev["to"] = a.start, b.start
            _conditions_check(ev, a.cond, b.cond)
            _carga_check(ev, diferenca(a, b))
            conforto.no_teste(ev, a.sente, b.sente)
            history.append(ev)
        last = next((s for s in reversed(stints) if s.diag is not None), None)
        fugas = despistes(stints[-1].laps)
        # com a traseira a fugir conta o setup em que ela foge, mesmo sem voltas limpas para o medir
        latest_setup = last.params if last and len(fugas) < 2 else stints[-1].params
        if da_garagem:
            latest_setup = _latest_setup(root, table, latest_setup)
        atual = _latest_setup(root, table, stints[-1].params, sempre=True) if da_garagem else stints[-1].params
        arranque = plano(car, track, last.cond if last else {}, atual, table)
        if last:
            junta_despistes(last.diag, fugas, len(stints[-1].laps))
            junta_anuladas(last.diag, anuladas(stints[-1].laps, track, stints[-1].laps[0].meta.get("track_length", 0.0)))
        amort = None
        if last:
            try:  # medidos nas voltas, mandam nas sugestões de amortecedores
                from .amortecedores import estado

                amort = estado(table, track, latest_setup, last.diag)
            except Exception:
                import traceback

                traceback.print_exc()
        aderencia = None
        if last:
            try:  # depois dos despistes, para contar com a traseira a fugir
                from .aderencia import por_curva

                aderencia = por_curva([l for l in last.laps if l.meta.get("valid", True)], last.diag, bool(last.cond.get("wet")))
            except Exception:
                import traceback

                traceback.print_exc()
        # só se pergunta, e só conta, com o setup que está no carro e já tem voltas
        conduzido = last is stints[-1] and conforto.impressao(atual) == conforto.impressao(last.params)
        sente = last.sente if conduzido else ""
        adv = advise(conforto.dirige(last.diag, sente), latest_setup, table, history, arranque["mudancas"], amort,
                     pedido=sente in ("traseira", "frente")) if last else None
        if last:
            adv["checks"] = conditions_advice(last.cond, latest_setup, table) + adv["checks"]
        straight = {"available": False}
        if last:
            from .straights import compare, straight_advice

            valid = [l for l in last.laps if l.meta.get("valid", True)]
            straight = compare(valid, last.laps[0].meta.get("track_length", 0), car)
            adv["checks"] = straight_advice(straight, latest_setup, table, last.diag) + adv["checks"]
        als, aero = None, None
        try:
            als, aero = aero_medida(table, car, track, stints, pastas)(atual)
            if als and last:
                last.diag.aero = {"available": True, "front_mm": als["reta"]["frente"], "rear_mm": als["reta"]["tras"]}
        except Exception:  # sem alturas o resto do relatório continua a valer
            import traceback

            traceback.print_exc()
        completo = None
        try:
            from .setup_completo import gerar

            completo = gerar(car, track, last.cond if last else {}, atual, table, stints, aero=aero, tipo=tipo)
        except Exception:  # a folha completa nunca pode impedir o resto do relatório
            import traceback

            traceback.print_exc()
        esforco = None
        if conduzido:
            try:
                esforco = conforto.trabalho(stints)
            except Exception:  # é só um apoio à resposta do piloto
                import traceback

                traceback.print_exc()
        # as sugestões das voltas são do setup com que foram feitas: se na garagem já está outro, não servem para esse
        mudou = _diferentes(latest_setup, atual, list(atual)) if last else {}
        results.append({"car": car, "track": track, "tipo": tipo, "no_carro": atual, "spec": table.spec, "table": table, "stints": stints,
                        "last": last, "advice": adv, "history": history, "params": latest_setup,
                        "straight": straight, "arranque": arranque, "completo": completo,
                        "alturas": als, "aero_conjunto": aero, "aderencia": aderencia,
                        "mudou": mudou, "sente": sente, "pergunta": conforto.impressao(last.params) if conduzido else "", "esforco": esforco})
    return results


def _latest_setup(root: Path, table: SetupTable, params: dict, sempre: bool = False) -> dict:
    """Usa o último setup lido na garagem (traz as temperaturas do fim do stint), se for o mesmo setup.

    Com sempre=True devolve o último setup da garagem mesmo que seja outro (é o que está no carro agora)."""
    p = Path(root) / "setup" / table.spec["id"] / "ultimo_setup.json"
    if not p.exists():
        return params
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return params
    latest = from_raw_dict(raw.get("setup", {}), raw.get("paths"))
    if sempre and latest:
        return latest
    same = all(latest.get(pid) and latest[pid].value.raw == q.value.raw for pid, q in params.items() if q.adjustable)
    if not same:
        return params
    merged = dict(params)
    for pid, q in latest.items():
        if not q.adjustable:
            merged[pid] = q
    return merged


def _conditions_check(ev: dict, ca: dict, cb: dict):
    """Um teste só vale se as condições forem parecidas (pista ±6 °C, mesmo seco/molhado)."""
    ev["cond_before"], ev["cond_after"] = ca, cb
    notes = []
    if ca.get("wet") != cb.get("wet") and ca and cb:
        notes.append("um stint foi em seco e o outro em molhado")
    if "track_c" in ca and "track_c" in cb and abs(ca["track_c"] - cb["track_c"]) > 6:
        notes.append(f"a pista passou de {ca['track_c']:.0f} °C para {cb['track_c']:.0f} °C")
    if notes:
        ev["why"] = ("Condições diferentes: " + " e ".join(notes) + ". A diferença de tempo pode ser da pista e não do setup; "
                     "repete o teste em condições parecidas. " + ev.get("why", "")).strip()
        if ev["verdict"] in ("melhorou", "piorou"):
            ev["verdict"] = f"{ev['verdict']} (condições diferentes)"
        ev.pop("revert", None)  # com condições diferentes não se manda reverter: repete-se o teste


def _carga_check(ev: dict, porque: str):
    """Com outro combustível, ou qualificação contra corrida, a diferença de tempo não é do setup."""
    if porque and ev.get("delta") is not None:
        ev.update(verdict="inconclusivo (não comparável)", why=porque, incomparavel=porque)
        ev.pop("revert", None)


def _fora(v: float, quer: list, outro: list) -> bool:
    """Se o valor está para o lado errado da gama. Nem todos os carros contam no mesmo sentido (no Mercedes a chuva é 1 a 5)."""
    return v < quer[0] if quer[0] > (outro or [0])[0] else v > quer[1]


def conditions_advice(cond: dict, params: dict, table) -> list[dict]:
    """Verificações ligadas ao tempo: chuva e temperatura (manual p. 12, 15 e 22)."""
    out = []
    if not cond:
        return [{"kind": "info", "txt": "Sem dados de temperatura e chuva neste stint (gravação antiga). Grava com a versão nova para a app ter isto em conta.", "src": ""}]
    spec = table.spec.get("params", {})
    air, trk = cond.get("air_c"), cond.get("track_c")
    desc = []
    if air is not None:
        desc.append(f"ar {air:.0f} °C")
    if trk is not None:
        desc.append(f"pista {trk:.0f} °C")
    if cond.get("rain_pct"):
        desc.append(f"chuva {cond['rain_pct']:.0f}%")
    desc.append("pista molhada" if cond.get("wet") else "pista seca")
    out.append({"kind": "info", "txt": "Condições deste stint: " + ", ".join(desc) + ". As sugestões e os testes têm isto em conta.", "src": ""})
    tyre = params.get("tyre_type")
    if cond.get("wet"):
        if tyre and not any(w in tyre.value.raw.lower() for w in ("wet", "molhado")):  # o jogo pode estar em português
            out.append({"kind": "aviso", "txt": f"A pista está molhada e tens pneus {tyre.value.raw}. Para chuva, muda o tipo de pneu para Wet.", "src": "Manual p. 12"})
        for pid, name in (("abs", "ABS"), ("tc", "controlo de tração")):
            p, sp = params.get(pid), spec.get(pid, {})
            if p and p.value.is_number and "wet" in sp and _fora(p.value.num, sp["wet"], sp.get("dry")):
                out.append({"kind": "sugestao", "txt": f"Com chuva o manual recomenda o {name} entre {sp['wet'][0]} e {sp['wet'][1]}; tens {p.value.raw}.", "src": sp.get("src", "")})
    else:
        for pid, name in (("abs", "ABS"), ("tc", "controlo de tração")):
            p, sp = params.get(pid), spec.get(pid, {})
            if p and p.value.is_number and "dry" in sp and _fora(p.value.num, sp["dry"], sp.get("wet", [99])):
                out.append({"kind": "aviso", "txt": f"Pista seca com o {name} em {p.value.raw}: o manual recomenda {sp['dry'][0]} a {sp['dry'][1]} em seco" + (f" ({sp['wet'][0]} a {sp['wet'][1]} é para chuva)." if "wet" in sp else "."), "src": sp.get("src", "")})
    if trk is not None and trk >= 40 and not cond.get("wet"):
        out.append({"kind": "info", "txt": f"Pista quente ({trk:.0f} °C): os pneus aquecem e ganham pressão mais depressa e escorregam mais. "
                    "Vê as pressões a quente no separador Pneus. Com calor, o manual diz que compensa mais apoio aerodinâmico.",
                    "src": table.spec.get("targets", {}).get("downforce_src", "") + " (temperaturas mais altas favorecem mais apoio)"})
    return out
