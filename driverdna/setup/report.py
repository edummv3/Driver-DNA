"""Relatório HTML do setup: um ficheiro, sem internet, separado por temas."""

from __future__ import annotations

import html
import math
from datetime import datetime
from pathlib import Path

from ..report import CSS as BASE_CSS
from .calibrate import summary
from .diagnose import CLASSES, CLASS_PT, PHASES, THR
from .params import CORNER_PT, garage_location
from .straights import _corner_before
from .table import _mm, compensa_menos_asa, equivalencia

US_C, OS_C, NEUTRAL = "#338ced", "#e76624", "#5f6672"
GOOD, WARN, BAD = "#0aac23", "#fbb315", "#e5484d"


def _e(x) -> str:
    return html.escape(str(x))


def _n(x, dec=1, unit="") -> str:
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return "–"
    return f"{x:.{dec}f}".replace(".", ",") + unit


def _lap(t) -> str:
    if t is None or not math.isfinite(t):
        return "–"
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:06.3f}".replace(".", ",")


def _mix(c1, c2, f):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * f):02x}" for x, y in zip(a, b))


def _bal_colour(v, osr=None):
    if osr is not None and math.isfinite(osr) and osr >= THR["os_event_rate"]:
        return _mix("#2b2f36", OS_C, 0.6)
    if v is None or not math.isfinite(v):
        return "#262626"
    if abs(v) <= THR["resid"]:
        return "#2b2f36"
    f = min(1.0, (abs(v) - THR["resid"]) / 0.9)
    return _mix("#2b2f36", US_C if v > 0 else OS_C, 0.25 + 0.75 * f)


def _bal_txt(v):
    if v is None or not math.isfinite(v):
        return "sem dados"
    if abs(v) <= THR["resid"]:
        return "equilibrado"
    return ("subviragem " if v > 0 else "sobreviragem ") + _n(abs(v), 1, "°")


CSS = BASE_CSS + """
.ptabs{display:flex;gap:6px;flex-wrap:wrap;margin:22px 0 4px;border-bottom:1px solid var(--line);padding-bottom:10px}
.ptabs button{background:none;border:0;color:var(--quiet);font:inherit;font-size:14px;padding:7px 12px;border-radius:8px;cursor:pointer}
.ptabs button.on{background:var(--card2);color:var(--ink);font-weight:600}
.pane[hidden]{display:none}
.main-card{background:linear-gradient(135deg,#17283b,#1d1d1d 70%);border:1px solid #2b4766;border-radius:16px;padding:22px 24px;margin-top:12px}
.main-card h3{margin:2px 0 6px;font-size:24px}.eyebrow{font-size:11.5px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:#7fb6f2}
.steps{display:grid;gap:8px;margin:14px 0}.stepbox{display:grid;grid-template-columns:1fr auto;gap:12px;align-items:center;background:rgba(0,0,0,.3);border-radius:10px;padding:12px 14px}
.where{font-size:12.5px;color:var(--quiet)}.val{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;white-space:nowrap}
.val .arrow{color:var(--quiet);margin:0 8px}.clicks{display:inline-block;background:var(--ink);color:#111;border-radius:999px;padding:2px 10px;font-size:12.5px;font-weight:700;margin-left:8px}
.why{margin:10px 0 0;padding-left:18px}.why li{margin:5px 0}.src{font-size:12px;color:var(--quiet);margin-top:10px}
.alt{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px}
.altc .stepbox{grid-template-columns:1fr}.altc .val{font-size:17px;white-space:normal}
.altc{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 16px}.altc h4{margin:0 0 4px;font-size:16px}
.bgrid{display:grid;grid-template-columns:150px repeat(3,1fr);gap:6px;font-size:13.5px}
.bcell{border-radius:10px;padding:12px;min-height:66px}.bcell b{display:block;font-size:15px}.bhead{color:var(--quiet);font-size:12.5px;padding:6px 4px;align-self:end}
.badge{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:700}
.tyre4{display:grid;grid-template-columns:1fr 1fr;gap:14px;max-width:560px}
.tyreb{background:var(--card2);border-radius:12px;padding:12px}.tcells{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;margin:8px 0}
.tcell{border-radius:6px;padding:8px 4px;text-align:center;font-weight:700;font-variant-numeric:tabular-nums;color:#111}
.tcell small{display:block;font-weight:500;font-size:10.5px;opacity:.75}
.hist{border-left:3px solid var(--line);padding:6px 0 6px 14px;margin:12px 0}
.ok{color:""" + GOOD + """}.warn{color:""" + WARN + """}.bad{color:""" + BAD + """}
"""

JS = """
document.querySelectorAll('.ptabs').forEach(bar=>{const root=bar.parentElement;
 bar.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>{
  bar.querySelectorAll('button').forEach(x=>x.classList.toggle('on',x===b));
  root.querySelectorAll(':scope > .pane').forEach(p=>p.hidden=p.dataset.p!==b.dataset.p);}));});
"""


def _change_rows(changes):
    out = []
    for p, tgt, n, note in changes:
        loc = garage_location(p.path) or p.name
        if n is None:
            right = f"<span class='val'>{_e(p.value.raw)}</span>"
            extra = f"<div class='where warn'>{_e(note)}</div>"
        else:
            side = "direita (+)" if n > 0 else "esquerda (−)"
            k = abs(n)
            ctext = f"{k} clique{'s' if k > 1 else ''} na seta da {side}"
            after = _e(tgt.raw) if tgt is not None else "<span class='muted' style='font-size:14px'>o jogo mostra o valor</span>"
            right = f"<span class='val'>{_e(p.value.raw)}<span class='arrow'>→</span>{after}</span>"
            src = {"manual": "passo do manual oficial", "aprendido": "passo visto na tua garagem",
                   "por confirmar": "passo ainda não registado: confirma o valor no jogo",
                   "provável": "passo provável (visto nas tuas sessões): confirma o valor no jogo"}.get(note, note)
            extra = f"<div class='where'>{_e(ctext)} · {_e(src)}</div>"
        out.append(f"<div class='stepbox'><div><b>{_e(p.name)}</b><div class='where'>{_e(loc)}</div>{extra}</div>{right}</div>")
    return "".join(out)


def _main_card(s, diag, juntas=()):
    if s is None:
        return ("<div class='card'><b>Sem mudança de setup a sugerir.</b> O carro está equilibrado nas zonas medidas, "
                "ou os sintomas explicam-se pela condução (vê as dicas abaixo).</div>")
    r = s.remedy
    why = []
    for t in s.targets:
        cs = ", ".join(map(str, t.corners[:8]))
        why.append(f"<li><b>{_e(t.label)}</b> (curvas {cs}): {_n(t.severity, 1)}° de ângulo, em {round(t.consistency * 100)}% das passagens.</li>")
    why.append(f"<li>Porquê esta: {_e(r.why)}.</li>")
    if s.side:
        zs = "; ".join(f"{p} das {CLASS_PT[c]}".replace("entrada", "entrada").replace("meio", "meio").replace("saida", "saída") for p, c in s.side)
        why.append(f"<li class='warn'>Pode piorar um pouco: {_e(zs)}. Está pesado na escolha e a app vai medir.</li>")
    return (f"<div class='main-card'><div class='eyebrow'>{'Próximas mudanças · juntas' if juntas else 'Próxima mudança'}</div><h3>{_e(' + '.join(x.title for x in (s, *juntas)))}</h3>"
            f"<div class='steps'>{''.join(_change_rows(x.changes) for x in (s, *juntas))}</div><ul class='why'>{''.join(why)}</ul>"
            f"<div class='src'>Fonte: {_e(r.src)}</div>"
            "<div class='src'>Depois: faz pelo menos 8 voltas limpas com a mudança e corre de novo o relatório. "
            "A app compara com este stint (tempo e equilíbrio nesta zona) e diz se fica ou se voltas ao valor anterior.</div></div>")


def _alt_cards(alts):
    if not alts:
        return ""
    h = ["<h2>Alternativas</h2><p class='lead'>Se a mudança principal não resultar ou já estiver no limite.</p><div class='alt'>"]
    for s in alts:
        h.append(f"<div class='altc'><h4>{_e(s.title)}</h4><div class='steps'>{_change_rows(s.changes)}</div>"
                 f"<div class='muted small'>{_e(s.remedy.why)}.</div><div class='src'>{_e(s.remedy.src)}</div></div>")
    h.append("</div>")
    return "".join(h)


def _balance_grid(diag):
    h = ["<div class='bgrid'><div></div>"]
    for ph in PHASES:
        h.append(f"<div class='bhead'>{ {'entrada': 'Entrada', 'meio': 'Meio da curva', 'saida': 'Saída'}[ph]}</div>")
    for cl in CLASSES:
        h.append(f"<div class='bhead' style='align-self:center'>{_e(CLASS_PT[cl].capitalize())}</div>")
        for ph in PHASES:
            v = diag.balance.get((ph, cl))
            osr = diag.os_rate.get((ph, cl))
            n = diag.counts.get((ph, cl), 0)
            ev = f"<div class='small'>traseira a sair em {round(osr * 100)}% das passagens</div>" if osr and math.isfinite(osr) and osr > 0 else ""
            fg = "#fff" if v is not None and math.isfinite(v) else "var(--quiet)"
            heavy = bool(osr and math.isfinite(osr) and osr >= THR["os_event_rate"])
            head = "traseira a sair" if heavy else _bal_txt(v)
            if heavy:
                ev = f"<div class='small'>em {round(osr * 100)}% das passagens</div>"
            h.append(f"<div class='bcell' style='background:{_bal_colour(v, osr)};color:{fg}' title='{n} passagens'><b>{_e(head)}</b>{ev}"
                     f"<div class='small' style='opacity:.8'>{n} passagens</div></div>")
    h.append("</div>")
    legend = (f"<div class='legend' style='margin-top:12px'><span><i style='background:{US_C};height:10px'></i>Subviragem (a frente não vira)</span>"
              f"<span><i style='background:{OS_C};height:10px'></i>Sobreviragem (a traseira sai)</span>"
              f"<span><i style='background:#2b2f36;height:10px'></i>Equilibrado (até {_n(THR['resid'], 2)}°)</span></div>")
    return "".join(h) + legend


def _corner_chart(diag):
    rows = [c for c in diag.corners if math.isfinite(c.get("meio", math.nan))]
    if not rows:
        return ""
    W, rowh, left, right = 900, 26, 170, 70
    H = rowh * len(rows) + 30
    lim = max(1.0, max(abs(c["meio"]) for c in rows) * 1.15)
    x0 = left + (W - left - right) / 2
    sc = (W - left - right) / 2 / lim
    parts = [f"<svg viewBox='0 0 {W} {H}' role='img' aria-label='Equilíbrio no meio de cada curva'>",
             f"<line x1='{x0}' y1='4' x2='{x0}' y2='{H - 22}' class='zero'/>",
             f"<text x='{x0 - 8}' y='{H - 6}' text-anchor='end' class='tick'>← sobreviragem</text>",
             f"<text x='{x0 + 8}' y='{H - 6}' class='tick'>subviragem →</text>"]
    for i, c in enumerate(rows):
        y = 6 + i * rowh
        v = c["meio"]
        w = abs(v) * sc
        x = x0 if v >= 0 else x0 - w
        col = US_C if v > 0 else OS_C
        lab = f"{diag.nomes.get(c['n']) or 'Curva ' + str(c['n'])} · {c['apex_kmh']:.0f} km/h"
        parts.append(f"<g><title>Curva {c['n']} ({c['passes']} passagens): meio {_bal_txt(v)}; entrada {_bal_txt(c['entrada'])}; saída {_bal_txt(c['saida'])}</title>"
                     f"<rect x='0' y='{y - 2}' width='{W}' height='{rowh}' fill='transparent'/>"
                     f"<text x='{left - 10}' y='{y + 14}' text-anchor='end' class='tick'>{_e(lab)}</text>"
                     f"<rect x='{x:.1f}' y='{y + 3}' width='{max(w, 1.5):.1f}' height='14' rx='4' fill='{col}'/>"
                     f"<text x='{(x0 + w + 6) if v >= 0 else (x0 - w - 6):.1f}' y='{y + 14}' text-anchor='{'start' if v >= 0 else 'end'}' class='tick'>{_n(v, 2, '°')}</text></g>")
    parts.append("</svg>")
    return "".join(parts)


def _tiles(items):
    return "<div class='tiles'>" + "".join(f"<div class='tile'><div class='muted small'>{_e(k)}</div><div class='tile-v'>{v}</div></div>" for k, v in items) + "</div>"


def _brake_traction(diag):
    st, b, t = diag.style, diag.braking, diag.traction
    items = [
        ("Pressão máxima típica no travão", _n(b.get("peak_median", math.nan) * 100, 0, "%")),
        ("Travagem com ABS ativo", _n(b.get("abs_median", math.nan) * 100, 0, "%")),
        ("Travão ainda aplicado ao virar", _n(st.get("trail", math.nan) * 100, 0, "%") + (" · travas a virar" if st.get("trail_braker") else "")),
        ("Rapidez a abrir o acelerador", _n(st.get("thr_rate", math.nan) * 100, 0, "% por s") + (" · agressivo" if st.get("aggressive_throttle") else "")),
        ("Saídas com controlo de tração a cortar", _n(t.get("tc_median", math.nan) * 100, 0, "%")),
        ("Saídas com a traseira a sair", _n(t.get("exit_os_rate", math.nan) * 100, 0, "%")),
    ]
    note = ("<p class='lead'>O teu estilo neste carro entra na escolha das mudanças. Por exemplo: quem trava a virar perde rotação se "
            "a repartição for muito para a frente, e quem abre o acelerador depressa beneficia mais do controlo de tração e do diferencial do que da asa.</p>")
    return note + _tiles(items)


def _tyres(adv):
    ty = adv["tyres"]
    if not ty.get("rows"):
        return "<div class='card muted'>Sem temperaturas dos pneus. Volta às boxes depois de um stint com o gravador aberto.</div>"
    if not ty.get("available"):
        return f"<div class='card muted'>{_e(ty.get('note', ''))}</div>"
    temps = [x for r in ty["rows"] for x in (r["inner"], r["mid"], r["outer"])]
    lo, hi = min(temps), max(temps)

    def col(v):
        f = (v - lo) / max(hi - lo, 1)
        return _mix("#9fd0ff", "#ff9f6b", f)

    boxes = []
    for c in ("lf", "rf", "lr", "rr"):
        r = next((x for x in ty["rows"] if x["c"] == c), None)
        if r is None:
            continue
        order = [("Ext.", r["outer"]), ("Meio", r["mid"]), ("Int.", r["inner"])] if c in ("lf", "lr") else [("Int.", r["inner"]), ("Meio", r["mid"]), ("Ext.", r["outer"])]
        cells = "".join(f"<div class='tcell' style='background:{col(v)}'>{v:.0f}°<small>{k}</small></div>" for k, v in order)
        boxes.append(f"<div class='tyreb'><b>{_e(CORNER_PT[c].capitalize())}</b><div class='tcells'>{cells}</div>"
                     f"<div class='small muted'>A frio {_e(r['cold'])} · a quente {_e(r['hot'])}</div></div>")
    tips = "".join(f"<li>{_e(t['txt'])}" + (f" <b>{_e(t['target'].raw)}</b>" if t.get('target') else "") + "</li>" for t in ty["tips"])
    tips = f"<ul class='why'>{tips}</ul>" if tips else "<p class='ok'>✔ Temperaturas equilibradas no piso.</p>"
    return (f"<div class='card'><div class='tyre4'>{''.join(boxes)}</div>{tips}"
            "<div class='src'>Leitura pelo manual (p. 12): centro vs bordas para a pressão, interior vs exterior para a cambagem. "
            "Margem usada: centro ±3 °C das bordas; interior 0 a 10 °C mais quente do que o exterior (referência geral, a afinar).</div></div>")


def _aero(diag, adv, spec):
    t = spec.get("targets", {})
    items = [("Velocidade máxima", _n(diag.speed.get("vmax_kmh"), 0, " km/h")),
             ("Tempo no limitador em última mudança", _n(diag.speed.get("limiter_s_per_lap"), 1, " s por volta"))]
    if diag.aero.get("available"):
        items += [("Altura dianteira em reta", _n(diag.aero["front_mm"], 1, " mm")), ("Altura traseira em reta", _n(diag.aero["rear_mm"], 1, " mm"))]
    h = [_tiles(items)]
    md = t.get("max_downforce")
    if md:
        eq = equivalencia(spec)
        troca = (f"<li>Para mexer na asa sem mudar o equilíbrio: asa +1 com a frente −{_mm(abs(eq[0]))} mm ou a traseira +{_mm(abs(eq[1]))} mm.</li>" if eq else "")
        h.append(f"<div class='card'><b>Alvos da garagem do iRacing para este carro</b><ul class='why'>"
                 f"<li>Máximo apoio: asa {_n(md['wing'], 1)}, altura dinâmica à frente {_n(md['front_rh_mm'], 1)} mm e atrás {_n(md['rear_rh_mm'], 1)} mm (±{_n(md['tol_mm'], 1)} mm).</li>"
                 f"{troca}</ul>"
                 f"<div class='src'>{_e(md['src'])}. As alturas em andamento só aparecem aqui se o iRacing gravar os canais de altura ao solo neste carro.</div></div>")
    for c in adv["checks"]:
        cls = {"aviso": "warn", "sugestao": "ok"}.get(c["kind"], "")
        h.append(f"<div class='card'><span class='{cls}'>{'▲' if c['kind'] == 'aviso' else '●'}</span> {_e(c['txt'])}<div class='src'>{_e(c.get('src', ''))}</div></div>")
    return "".join(h)


def _straights(res):
    cmp = res.get("straight") or {}
    if not cmp.get("available"):
        why = cmp.get("why", "")
        return ("<div class='card muted'>Sem referência de outros carros neste stint" + (f" ({_e(why)})" if why else "") +
                ". Grava numa sessão com outros carros da tua classe (treino aberto, qualificação ou corrida) para a app "
                "comparar a tua velocidade nas retas com a deles.</div>")
    h = [f"<p class='lead'>Referência: os {cmp['n_cars']} carros do {_e(cmp['pool'])} nesta sessão, só passagens sem aspiração. "
         "Se sais da curva igual e chegas ao fim da reta mais lento, é o carro. Se já sais mais lento, é a condução.</p>",
         "<div class='card scroll'><table><tr><th>Reta</th><th>Saída da curva<br><span class='muted small'>tu / outros</span></th>"
         "<th>Fim da reta<br><span class='muted small'>tu / outros</span></th><th>Perdes ao longo da reta</th><th>Causa</th></tr>"]
    for r in cmp["rows"]:
        cls = "ok" if r["verdict"] == "igual ou melhor" else ("bad" if "carro" in r["cause"] else "warn")
        h.append(f"<tr><td>{r['start_m']:.0f} m → {r['end_m']:.0f} m</td>"
                 f"<td>{r['my_exit']:.0f} / {r['ref_exit']:.0f} km/h</td><td>{r['my_end']:.0f} / {r['ref_end']:.0f} km/h</td>"
                 f"<td>{_n(r['gain_gap'], 0, ' km/h')}</td><td class='{cls}'>{_e(r['verdict'])}{(' · ' + _e(r['cause'])) if r['cause'] else ''}</td></tr>")
    h.append("</table></div>")
    return "".join(h)


def _setup_table(res):
    rows = summary(res["table"], res["params"])
    themes = {}
    for r in rows:
        themes.setdefault(r["theme"], []).append(r)
    h = ["<p class='lead'>Cada parâmetro com o passo entre cliques e os limites. "
         "<b>Manual</b> = do manual oficial; <b>aprendido</b> = visto na tua garagem; <b>provável</b> = deduzido dos setups das tuas sessões (confirma no jogo); <b>por confirmar</b> = a app ainda não viu este salto; aprende-o quando fizeres a mudança.</p>"]
    for th, rs in themes.items():
        h.append(f"<h3>{_e(th)}</h3><div class='card scroll'><table><tr><th>Parâmetro</th><th>Valor</th><th>Passo</th><th>Limites</th><th>Fonte</th></tr>")
        for r in rs:
            if r["options"]:
                step, lim = "lista", " · ".join(r["options"])
            else:
                unit = {"clicks": "clique", "deg": "°"}.get(r["unit"], r["unit"])
                step = (_n(r["step"], 3).rstrip("0").rstrip(",") + (" " + unit if unit else "")) if r["step"] else ("valores irregulares" if r["neighbours"] else "–")
                fmt = lambda x: f"{x:g}".replace(".", ",")  # noqa: E731
                if r["lo"] is None or r["hi"] is None or (r["lo"] == r["hi"] and not r["lo_known"]):
                    lim = "–"
                else:
                    lim = f"{fmt(r['lo'])}{'' if r['lo_known'] else '*'} a {fmt(r['hi'])}{'' if r['hi_known'] else '*'}"
            col = {"manual": "ok", "aprendido": "ok", "provável": "warn", "por confirmar": "warn"}.get(r["source"], "")
            h.append(f"<tr><td>{_e(r['name'])}</td><td>{_e(r['value'])}</td><td>{_e(step)}</td><td>{_e(lim)}</td><td class='{col}'>{_e(r['source'])}</td></tr>")
        h.append("</table></div>")
    h.append("<p class='muted small'>* limite visto até agora, não confirmado pelo manual.</p>")
    return "".join(h)


def _history(res):
    hist = res["history"]
    if not hist:
        return "<div class='card muted'>Ainda não há testes. Faz a mudança sugerida, grava um novo stint e corre o relatório outra vez.</div>"
    h = []
    for ev in reversed(hist):
        v = ev["verdict"]
        cls = "ok" if v.startswith("melhor") or "melhor no" in v else ("bad" if "pior" in v else "warn")
        ch = "; ".join(f"{pid}: {a} → {b}" for pid, a, b in ev["changes"]) or "sem mudanças"
        params = res["params"]
        ch = "; ".join(f"{params[pid].name if pid in params else pid}: {a} → {b}" for pid, a, b in ev["changes"]) or ch
        line = f"<div class='hist'><div><span class='badge {cls}' style='border:1px solid currentColor'>{_e(v)}</span> <b>{_e(ch)}</b></div>"
        a, b = ev.get("before"), ev.get("after")
        if a and b:
            line += (f"<div class='small'>Volta de referência (mediana das melhores): {_lap(a['med'])} → {_lap(b['med'])} "
                     f"({'+' if ev['delta'] >= 0 else '−'}{_n(abs(ev['delta']), 3)} s; ruído ±{_n(ev['noise'], 3)} s; {a['n']} e {b['n']} voltas)</div>")
        for x in ev.get("behaviour", []):
            tag = "ok" if x["better"] else ("bad" if x["worse"] else "muted")
            line += f"<div class='small {tag}'>{_e(x['label'])}: {_n(x['before'], 2, '°')} → {_n(x['after'], 2, '°')} (positivo = subviragem)</div>"
        ca, cb = ev.get("cond_before"), ev.get("cond_after")
        if ca or cb:
            line += f"<div class='small muted'>Condições: {_e(_cond_txt(ca).strip(' ·'))} → {_e(_cond_txt(cb).strip(' ·'))}</div>"
        if ev.get("why"):
            line += f"<div class='small warn'>{_e(ev['why'])}</div>"
        if ev.get("revert"):
            rv = "; ".join(f"{params[pid].name if pid in params else pid} de volta a {old}" for pid, old in ev["revert"])
            line += f"<div class='small bad'>Volta atrás: {_e(rv)}.</div>"
        h.append(line + "</div>")
    return "<div class='card'>" + "".join(h) + "</div>"


def _cond_txt(c):
    if not c:
        return ""
    parts = []
    if "air_c" in c:
        parts.append(f"ar {c['air_c']:.0f} °C")
    if "track_c" in c:
        parts.append(f"pista {c['track_c']:.0f} °C")
    parts.append("molhado" if c.get("wet") else "seco")
    return " · " + ", ".join(parts)


def _section(res, sid, hidden):
    last, adv = res["last"], res["advice"]
    diag = last.diag
    laps = sorted(l.lap_time for l in last.laps if l.meta.get("valid", True))
    h = [f"<section class='session' id='{sid}'{' hidden' if hidden else ''}>"]
    h.append(f"<div class='hero'><div class='muted small'>iRacing · {_e(res['spec'].get('class', ''))} · setup do stint de {_e(last.start[:16].replace('T', ' '))}</div>"
             f"<h1>{_e(res['car'])}</h1><div class='sub'>{_e(res['track'])} · {len(last.laps)} voltas com este setup, {diag.laps_used} usadas{_cond_txt(last.cond)}</div>"
             "<div class='kpis'>"
             f"<div class='kpi'><div class='k'>Melhor volta com este setup</div><div class='v'>{_lap(laps[0] if laps else math.nan)}</div></div>"
             f"<div class='kpi'><div class='k'>Sintomas do carro</div><div class='v'>{len([s for s in diag.symptoms if s.driver_share < 0.5])}</div></div>"
             f"<div class='kpi'><div class='k'>Para resolver a conduzir</div><div class='v'>{len(adv['driver'])}</div></div>"
             f"<div class='kpi'><div class='k'>Testes feitos</div><div class='v'>{len(res['history'])}</div></div></div></div>")
    for w in diag.warnings:
        h.append(f"<div class='card'><span class='warn'>▲</span> {_e(w)}</div>")
    h.append("<div><div class='ptabs'>" + "".join(
        f"<button data-p='{k}' class='{'on' if i == 0 else ''}'>{t}</button>" for i, (k, t) in enumerate(
            [("p1", "Próximo passo"), ("p2", "Equilíbrio"), ("p3", "Travagem e tração"), ("p4", "Pneus"),
             ("p8", "Velocidade em reta"), ("p5", "Aero e caixa"), ("p6", "O teu setup"), ("p7", "Testes")])) + "</div>")
    # 1 próximo passo
    drv = "".join(f"<div class='habit'><span class='warn'>▲</span> {_e(t['txt'])}</div>" for t in adv["driver"])
    extra = [c for c in adv["checks"] if c["kind"] in ("sugestao", "aviso")]
    also = ""
    if extra:
        also = ("<h2>Face aos outros e às condições</h2><p class='lead'>Comparação com os outros carros da sessão, com o manual e com o tempo que faz.</p>" +
                "".join(f"<div class='card'><span class='{'warn' if c['kind'] == 'aviso' else 'ok'}'>{'▲' if c['kind'] == 'aviso' else '●'}</span> {_e(c['txt'])}"
                        f"<div class='src'>{_e(c.get('src', ''))}</div></div>" for c in extra))
    espera = ("<div class='card'><span class='warn'>▲</span> Primeiro faz as mudanças do «Setup completo para hoje». "
              "O que está aqui em baixo foi medido no carro antigo e só vale se o problema continuar depois disso.</div>"
              if (res.get("completo") or {}).get("mudancas") else
              "<div class='card'><span class='warn'>▲</span> Primeiro faz as mudanças de «Antes de saíres para a pista». "
              "O que está aqui em baixo só vale se o problema continuar depois disso.</div>"
              if any(m["id"] == "asa" for m in (res.get("arranque") or {}).get("mudancas", [])) else "")
    h.append("<div class='pane' data-p='p1'>" + espera + _main_card(adv["main"], diag, adv["together"]) + also + _alt_cards(adv["alternatives"]) +
             ("<h2>Primeiro, a condução</h2><p class='lead'>Isto não se resolve com setup: muda de volta para volta conforme conduzes.</p>"
              f"<div class='card'>{drv}</div>" if drv else "") + "</div>")
    # 2 equilíbrio
    sm = diag.steer
    h.append("<div class='pane' data-p='p2' hidden><h2>Como o carro se comporta</h2>"
             "<p class='lead'>Ângulo de subviragem perto do limite: quanto volante dás a mais (azul) ou a menos (laranja) do que a curva pede, "
             "em graus nas rodas. Medido em cada passagem, a partir do volante e da rotação real do carro.</p>"
             f"<div class='card'>{_balance_grid(diag)}</div>"
             "<h2>Meio de cada curva</h2><p class='lead'>Passa o rato por cima de uma curva para ver entrada e saída.</p>"
             f"<div class='card'>{_corner_chart(diag)}</div>"
             f"<p class='muted small'>Modelo da direção: ajuste {_n(sm.r2 * 100, 1)}% em {sm.n} amostras; gradiente de subviragem do carro "
             f"{_n(sm.gradient_deg_per_g, 2)}° por g. Limiares provisórios: a afinar com as tuas voltas reais.</p></div>")
    h.append(f"<div class='pane' data-p='p3' hidden><h2>Travagem e tração</h2>{_brake_traction(diag)}</div>")
    h.append(f"<div class='pane' data-p='p4' hidden><h2>Pneus</h2><p class='lead'>Temperaturas que o iRacing mostra depois de voltares às boxes.</p>{_tyres(adv)}</div>")
    h.append(f"<div class='pane' data-p='p8' hidden><h2>Velocidade em reta face aos outros</h2>{_straights(res)}</div>")
    h.append(f"<div class='pane' data-p='p5' hidden><h2>Aerodinâmica e caixa</h2>{_aero(diag, adv, res['spec'])}</div>")
    h.append(f"<div class='pane' data-p='p6' hidden><h2>O teu setup</h2>{_setup_table(res)}</div>")
    h.append(f"<div class='pane' data-p='p7' hidden><h2>Testes antes / depois</h2><p class='lead'>Cada vez que mudas o setup, a app compara com o stint anterior. "
             "As 2 primeiras voltas de cada stint ficam de fora (pneus a aquecer).</p>" + _history(res) + "</div>")
    h.append("</div></section>")
    return "".join(h)


# ---------------------------------------------------------------------------
# Vista simples (v2): o que o piloto precisa de saber, e porque pode confiar
# ---------------------------------------------------------------------------

SIMPLE_CSS = """
main{max-width:720px}
.s-head{margin:4px 0 18px}.s-head h1{font-size:26px;margin:0;line-height:1.2}.s-head .sub{color:var(--quiet);font-size:14px;margin-top:4px}
.chip{display:inline-block;background:var(--card2);border-radius:999px;padding:3px 10px;font-size:12.5px;margin:6px 6px 0 0;color:var(--ink)}
.verdict{border-radius:14px;padding:14px 16px;margin:0 0 14px;border:1px solid}
.verdict b{font-size:16.5px}.verdict .small{margin-top:4px;opacity:.85}
.v-good{background:#0f2414;border-color:#1f5a2a}.v-bad{background:#2a1214;border-color:#6b2328}.v-mid{background:#2a230f;border-color:#6b5520}.v-none{background:var(--card);border-color:var(--line)}
.do{background:linear-gradient(135deg,#17283b,#1d1d1d 75%);border:1px solid #2b4766;border-radius:16px;padding:18px 18px 16px}
.do .eyebrow{margin-bottom:4px}.do h2{margin:0 0 12px;font-size:22px}
.move{background:rgba(0,0,0,.32);border-radius:12px;padding:12px 14px;margin:8px 0}
.move .what{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap}
.move .from-to{font-size:22px;font-weight:800;font-variant-numeric:tabular-nums;white-space:nowrap}
.move .from-to i{font-style:normal;color:var(--quiet);margin:0 8px;font-weight:400}
.move .how{font-size:13px;color:var(--quiet);margin-top:4px}
.parte{font-size:18px;margin:22px 0 8px;padding-top:16px;border-top:1px solid rgba(255,255,255,.14)}
.efeito{margin:14px 0 4px}.efeito b{font-size:15.5px}.efeito ul{list-style:none;margin:6px 0 0;padding:0}.efeito li{display:grid;grid-template-columns:22px 1fr;font-size:15px;padding:3px 0}
.efeito .troca{margin-top:10px}
.reason{font-size:15.5px;margin:12px 0 4px}.feel{color:var(--quiet);font-size:14px;margin:0}
.trust{list-style:none;padding:0;margin:8px 0 0}.trust li{display:grid;grid-template-columns:24px 1fr;gap:6px;padding:9px 0;border-top:1px solid var(--line);font-size:14.5px}
.trust li:first-child{border-top:0}.trust .ic{font-weight:800}.trust .small{color:var(--quiet)}
.sec{font-size:13px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:var(--quiet);margin:26px 0 8px}
.carmap{display:grid;grid-template-columns:70px repeat(3,1fr);gap:5px;font-size:13px}
.carmap .h{color:var(--quiet);font-size:12px;padding:2px 4px;align-self:end}
.carmap .c{border-radius:8px;padding:9px 6px;text-align:center;font-weight:600;background:#23262b;color:#9fb0a4}
.carmap .us{background:#173153;color:#cfe3ff}.carmap .os{background:#4a2512;color:#ffd9c4}
.vs-row{padding:10px 0;border-top:1px solid var(--line)}.vs-row:first-child{border-top:0}
.vs-row .t{display:flex;justify-content:space-between;gap:10px;font-size:14.5px}.vs-row .t b{white-space:nowrap}
.bars{display:grid;grid-template-columns:52px 1fr 64px;gap:4px 8px;align-items:center;font-size:12.5px;color:var(--quiet);margin-top:6px}
.bars .b{height:9px;border-radius:0 4px 4px 0;background:#4d5562}.bars .me{background:#338ced}.bars .n{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink)}
.next{counter-reset:n;list-style:none;padding:0;margin:0}.next li{counter-increment:n;display:grid;grid-template-columns:28px 1fr;gap:6px;padding:8px 0;border-top:1px solid var(--line);font-size:14.5px}
.next li:first-child{border-top:0}.next li::before{content:counter(n);background:var(--card2);border-radius:999px;width:22px;height:22px;display:grid;place-items:center;font-size:12px;font-weight:700}
.next .small{color:var(--quiet)}
details.more{margin-top:28px;background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 16px}
details.more summary{cursor:pointer;font-weight:600;color:var(--quiet)}
details.more main,details.more .wrap{max-width:none}
@media(max-width:520px){.move .from-to{font-size:19px}.carmap{grid-template-columns:58px repeat(3,1fr);font-size:12px}}
"""

PH_TXT = {"entrada": "a entrar", "meio": "no meio", "saida": "a sair"}
CL_TXT = {"lenta": "das curvas lentas", "media": "das curvas médias", "rapida": "das curvas rápidas"}


def _plain_symptom(kind, phase, cls) -> str:
    what = "A traseira foge" if kind == "OS" else "A frente não vira (sai de frente)"
    where = {"entrada": "na entrada", "meio": "no meio", "saida": "na saída"}[phase]
    return f"{what} {where} {CL_TXT[cls]}"


def _freq(p) -> str:
    if p is None or not math.isfinite(p):
        return ""
    k = round(p * 10)
    if k >= 10:
        return "em quase todas as passagens"
    if k >= 1:
        return f"em {k} de cada 10 passagens"
    return f"em {max(1, round(p * 100))}% das passagens"


def _name_of(params, pid):
    return params[pid].name if pid in params else pid


def _verdict_box(res, adv):
    hist = res["history"]
    if not hist:
        return ("<div class='verdict v-none'><b>Primeiro stint com este setup.</b>"
                "<div class='small'>Depois de fazeres a mudança abaixo, a app compara as voltas e diz-te se resultou.</div></div>")
    ev = hist[-1]
    params = res["params"]
    ch = ", ".join(f"{_name_of(params, pid)} {a} → {b}" for pid, a, b in ev["changes"]) or "sem mudanças"
    v = ev["verdict"]
    d, noise = ev.get("delta"), ev.get("noise")
    a, b = ev.get("before") or {}, ev.get("after") or {}
    num = ""
    if d is not None:
        num = (f"{_n(abs(d), 2)} s {'mais rápido' if d < 0 else 'mais lento'} por volta "
               f"({a.get('n', '?')} voltas antes, {b.get('n', '?')} depois; a variação normal das tuas voltas é ±{_n(noise, 2)} s).")
    if v == "melhorou":
        cls, head = "v-good", f"✔ Resultou: {ch}. Fica assim."
    elif "pior" in v:
        rv = "; ".join(f"{_name_of(params, pid)} de volta a {old}" for pid, old in ev.get("revert", []))
        cls, head = "v-bad", f"✖ Não resultou: {ch}. Volta atrás ({rv})."
    elif "melhor no comportamento" in v:
        cls, head = "v-good", f"✔ {ch}: mesmo tempo, carro mais equilibrado. Fica assim."
    else:
        cls, head = "v-mid", f"● {ch}: ainda sem conclusão."
    extra = []
    if v == "inconclusivo" or ev.get("why"):
        if ev.get("why"):
            extra.append(_e(ev["why"]))
        elif d is not None:
            extra.append("A diferença é menor do que a variação normal das tuas voltas. Faz mais voltas limpas para ter a certeza.")
    # continuidade: um efeito secundário da última mudança é o que tratamos agora
    m = adv.get("main")
    worse = [x for x in ev.get("behaviour", []) if x.get("worse")]
    if m and worse:
        by_label = {t.label: t for t in m.targets}
        hit = [by_label[x["label"]] for x in worse if x["label"] in by_label]
        if hit:
            t = hit[0]
            txt = _plain_symptom(t.kind, t.phase, t.cls)
            extra.append(f"Efeito secundário: {txt[0].lower() + txt[1:]} um pouco mais. É isso que a mudança de agora corrige.")
    return (f"<div class='verdict {cls}'><div class='eyebrow' style='color:inherit;opacity:.7'>Último teste</div><b>{_e(head)}</b>"
            + (f"<div class='small'>{_e(num)}</div>" if num else "") + "".join(f"<div class='small'>{x}</div>" for x in extra) + "</div>")


# Contrapartidas do manual que não cabem nos efeitos por fase.
CUSTO = {"bias_fwd": "As rodas da frente bloqueiam mais facilmente.",
         "tc_up": "Se cortar demais, o carro acelera menos à saída.",
         "hsc_less": "O carro fica menos firme a alta velocidade.",
         "toe_r_in": "O carro responde um pouco menos ao volante.",
         "toe_f_out": "O carro fica menos estável em reta.",
         "camber_f_more": "Trava um pouco pior em linha reta.",
         "spring_f_soft": "O carro fica menos firme a alta velocidade.",
         "spring_r_soft": "O carro fica menos firme a alta velocidade."}
SENTE = {"mec": "Sente-se mais nas curvas lentas.", "aero": "Sente-se mais nas curvas rápidas.",
         "tudo": "Sente-se em todas as curvas."}
EXTRA = {"tracao": ("Mais tração ao acelerar.", "Menos tração ao acelerar."),
         "travagem": ("Mais estável a travar.", "Menos estável a travar."),
         "corretores": ("Passa melhor nos corretores e nas lombas.", "Salta mais nos corretores e nas lombas."),
         "arrasto": ("Menos velocidade de ponta nas retas.", "Mais velocidade de ponta nas retas.")}


def efeitos(r, targets=()) -> tuple[list[str], list[str]]:
    """O que a mudança faz ao carro, em palavras simples: (ganhos, contrapartidas)."""
    quer = {1 if t.kind == "OS" else -1 for t in targets}
    bom, troca = [], []
    for sinal, ganho, perda in ((1, "A traseira fica mais presa {}.", "A frente vira um pouco menos {}."),
                                (-1, "A frente vira melhor {}.", "A traseira fica mais solta {}.")):
        fases = [PH_TXT[p] for p in PHASES if sinal * r.eff.get(p, 0.0) >= 0.15]
        if fases:
            onde = fases[0] if len(fases) == 1 else ", ".join(fases[:-1]) + " e " + fases[-1]
            if sinal in quer or not quer:
                bom.append(ganho.format(onde))
            troca.append(perda.format(onde))
    for k, v in r.extras.items():
        if r.key == "camber_f_more" and k == "travagem":
            continue  # aqui perde-se travagem, não estabilidade: está em CUSTO
        ganho = (v < 0) if k == "arrasto" else (v > 0)
        (bom if ganho else troca).append(EXTRA[k][0 if v > 0 else 1])
    if r.key in CUSTO:
        troca.append(CUSTO[r.key])
    return bom, troca


def _efeito_html(r, targets) -> str:
    bom, troca = efeitos(r, targets)
    li = lambda xs, c, i: "<ul>" + "".join(f"<li><span class='{c}'>{i}</span><span>{_e(x)}</span></li>" for x in xs) + "</ul>"
    sente = f"<p class='feel' style='margin-top:6px'>{SENTE[r.profile]}</p>" if any(abs(v) >= 0.15 for v in r.eff.values()) else ""
    return (f"<div class='efeito'><b>O que vai mudar no carro</b>{li(bom, 'ok', '✔')}"
            + (f"<div class='troca'><b>Em troca</b>{li(troca, 'warn', '▼')}</div>" if troca else "") + f"{sente}</div>")


def _efeito_txt(r, targets) -> str:
    bom, troca = efeitos(r, targets)
    if troca:
        troca = [troca[0][0].lower() + troca[0][1:]] + troca[1:]
    return " ".join(bom) + (" Em troca, " + " ".join(troca) if troca else "")


def _move_html(p, tgt, n, note):
    loc = garage_location(p.path) or p.name
    if n is None:
        return (f"<div class='move'><div class='what'><b>{_e(p.name)}</b><span class='from-to'>{_e(p.value.raw)}</span></div>"
                f"<div class='how warn'>{_e(note)}</div></div>")
    k = abs(n)
    side = "direita (+)" if n > 0 else "esquerda (−)"
    after = _e(tgt.raw) if tgt is not None else "?"
    how = f"Garagem › {_e(loc)} · {k} clique{'s' if k > 1 else ''} na seta da {side}"
    warn = ""
    if tgt is None or note == "por confirmar":
        warn = "<div class='how warn'>Ainda não vi este passo na tua garagem: o valor final é o que o jogo mostrar depois do clique.</div>"
    elif note == "provável":
        warn = "<div class='how warn'>Passo deduzido das tuas sessões: confirma que o jogo mostra este valor depois do clique.</div>"
    return (f"<div class='move'><div class='what'><b>{_e(p.name)}</b><span class='from-to'>{_e(p.value.raw)}<i>→</i>{after}</span></div>"
            f"<div class='how'>{how}</div>{warn}</div>")


def _junto_txt(s) -> str:
    """Porque é que esta mudança se faz com a primeira."""
    _, novo, zonas = s.junto
    if novo:
        return "Trata de outro problema: " + "; ".join(_plain_symptom(t.kind, t.phase, t.cls).lower() for t in novo) + "."
    return "Compensa a primeira, que sozinha podia piorar o carro " + "; ".join(f"{PH_TXT[p]} {CL_TXT[c]}" for p, c in zonas) + "."


def _do_card(res, adv):
    s = adv["main"]
    diag = res["last"].diag
    if s is None and adv.get("parado"):
        p = adv["parado"]
        alvo, risco = (("a frente virar melhor", "deixar a traseira solta demais") if p["lado"] < 0 else ("prender a traseira", "pôr o carro a sair mais de frente"))
        return ("<div class='do'><div class='eyebrow'>Faz isto agora</div><h2>Não mexas mais no setup.</h2>"
                f"<p class='reason'>Já fizeste {p['n']} testes seguidos para {alvo} e nenhum mudou o carro ou o tempo de forma que se consiga medir. "
                f"Insistir no mesmo sentido só arrisca {risco}.</p><p class='feel'>Fica com o setup atual. O ecrã Condução mostra onde perdes mais tempo.</p></div>")
    if s is None:
        return ("<div class='do'><div class='eyebrow'>Faz isto agora</div><h2>Não mexas no setup.</h2>"
                "<p class='reason'>O carro está equilibrado em todas as zonas medidas. O tempo que falta está na condução (vê abaixo).</p></div>")
    r = s.remedy
    t0 = s.targets[0] if s.targets else None
    reason = ""
    if t0 is not None:
        reason = f"{_plain_symptom(t0.kind, t0.phase, t0.cls)} ({diag.onde(t0.corners)}), {_freq(t0.consistency) or 'de forma repetida'}."
        if t0.kind == "OS" and t0.consistency < 0.5:
            reason = reason[:-1] + " — o suficiente para perderes tração e velocidade de saída."
    more = [x for x in s.targets[1:]]
    if more:
        reason += " Também ajuda: " + "; ".join(_plain_symptom(x.kind, x.phase, x.cls).lower() for x in more) + "."
    feel = r.why[0].upper() + r.why[1:] + "."
    side = ""
    juntas = adv["together"]
    tratadas = {z for x in juntas for z in x.junto[2]}
    zonas = [z for z in s.side if z not in tratadas]
    if zonas:
        zs = "; ".join(f"{PH_TXT[p]} {CL_TXT[c]}" for p, c in zonas)
        side = f"<p class='feel warn'>Pode mexer um pouco {_e(zs)}. A app vai medir.</p>"
    moves = "".join(_move_html(*c) for c in s.changes)
    if juntas:
        n = len(juntas) + 1
        partes = [f"<h3 class='parte'>1. {_e(s.title)}</h3>{moves}{_efeito_html(r, s.targets)}<p class='reason'><b>Porquê:</b> {_e(reason)}</p>"]
        for i, x in enumerate(juntas, 2):
            partes.append(f"<h3 class='parte'>{i}. {_e(x.title)}</h3>" + "".join(_move_html(*c) for c in x.changes) +
                          _efeito_html(x.remedy, x.targets) + f"<p class='reason'><b>Porquê junto:</b> {_e(_junto_txt(x))}</p>")
        return (f"<div class='do'><div class='eyebrow'>Faz isto agora</div><h2>{n} mudanças, feitas juntas</h2>"
                "<p class='feel'>Faz todas antes de ires para a pista. A app mede o resultado do conjunto.</p>" + "".join(partes) + side + "</div>")
    return (f"<div class='do'><div class='eyebrow'>Faz isto agora</div><h2>{_e(s.title)}</h2>{moves}{_efeito_html(r, s.targets)}"
            f"<p class='reason'><b>Porquê:</b> {_e(reason)}</p><p class='feel'>{_e(feel)}</p>{side}</div>")


def _trust(res, adv):
    s = adv["main"]
    last = res["last"]
    diag = last.diag
    items = []
    n_pass = sum(diag.counts.values()) if getattr(diag, "counts", None) else 0
    items.append(("✔", f"Baseado nas tuas voltas: {diag.laps_used} voltas, {n_pass} passagens em curva medidas.",
                  "Mede-se o volante que dás contra o que o carro realmente roda, em cada curva."))
    if s is not None and s.targets:
        t0 = s.targets[0]
        if t0.driver_share < 0.5:
            testes = [ev for ev in res["history"] if ev.get("behaviour")]
            if len(testes) >= 2 and not any(x["better"] for ev in testes for x in ev["behaviour"]):
                items.append(("!", "Pode não ser só o setup.", f"Nenhum dos {len(testes)} testes feitos mudou este comportamento de forma que se consiga medir. Parte pode vir da condução ou ser normal neste carro."))
            else:
                items.append(("✔", "Parece ser o carro.", "Acontece também nas tuas passagens mais limpas."))
    if s is not None:
        notes = {c[3] for x in (s, *adv["together"]) for c in x.changes}
        if notes <= {"manual"}:
            items.append(("✔", "Valor que o jogo aceita.", f"Passo e limites tirados do manual oficial do carro. {s.remedy.src}."))
        elif notes <= {"manual", "aprendido"}:
            items.append(("✔", "Valor que o jogo aceita.", "Passo visto na tua própria garagem."))
        elif notes <= {"manual", "aprendido", "provável"}:
            items.append(("!", "Valor provável: confirma no jogo.", "Passo deduzido dos setups das tuas sessões. Depois do clique, vê se o jogo mostra este valor."))
        else:
            items.append(("!", "Passo ainda por confirmar.", "Dá o clique na garagem: o jogo mostra o valor final e a app aprende este passo."))
    c = last.cond or {}
    if c:
        items.append(("✔", f"Condições tidas em conta: {_cond_txt(c).strip(' ·')}.", "Um teste só conta se a pista estiver a ±6 °C e com o mesmo piso (seco ou molhado)."))
    items.append(("↻", "Vai ser verificado.", "Faz 8 voltas limpas com a mudança. A app compara e diz se fica ou se voltas atrás."))
    rows = "".join(f"<li><span class='ic {'warn' if ic == '!' else 'ok'}'>{ic}</span><div>{_e(a)}<div class='small'>{_e(b)}</div></div></li>" for ic, a, b in items)
    return f"<div class='sec'>Porque podes confiar nisto</div><div class='card'><ul class='trust'>{rows}</ul></div>"


def _carmap(diag):
    h = ["<div class='carmap'><div></div>"] + [f"<div class='h'>{t}</div>" for t in ("Entrada", "Meio", "Saída")]
    for cl, lab in (("lenta", "Lentas"), ("media", "Médias"), ("rapida", "Rápidas")):
        h.append(f"<div class='h' style='align-self:center'>{lab}</div>")
        for ph in PHASES:
            v = diag.balance.get((ph, cl))
            osr = diag.os_rate.get((ph, cl))
            if v is None or not math.isfinite(v):
                h.append("<div class='c' style='opacity:.5'>sem dados</div>")
            elif (osr and math.isfinite(osr) and osr >= THR["os_event_rate"]) or v < -THR["resid"]:
                h.append("<div class='c os'>traseira foge</div>")
            elif v > THR["resid"]:
                h.append("<div class='c us'>sai de frente</div>")
            else:
                h.append("<div class='c'>OK</div>")
    h.append("</div>")
    return ("<div class='sec'>Como o carro está agora</div><div class='card'>" + "".join(h) +
            "<div class='small muted' style='margin-top:8px'>Curvas lentas abaixo de 120 km/h, rápidas acima de 170 km/h. Qualquer carro sai um pouco de frente no limite; quanto é normal neste carro ainda não está afinado.</div></div>")


def _straight_name(row, diag):
    corner, _ = _corner_before(row["start_m"], diag)
    return f"Reta depois de: {diag.onde([corner])}" if corner else f"Reta aos {row['start_m']:.0f} m"


def _vs_others(res):
    cmp = res.get("straight") or {}
    diag = res["last"].diag
    if not cmp.get("available"):
        return ("<div class='sec'>Face aos outros</div><div class='card muted'>Sem outros carros para comparar neste stint. "
                "Grava numa sessão com carros da tua classe (treino aberto, qualificação ou corrida).</div>")
    rows = cmp["rows"]
    bad = sorted([r for r in rows if r["verdict"] != "igual ou melhor"], key=lambda r: r["gap_end"])
    ok = len(rows) - len(bad)
    who = "outros " + ("carros iguais ao teu" if cmp["pool"] == "mesmo carro" else "carros da tua classe")
    h = [f"<div class='sec'>Face aos outros · velocidade nas retas</div><div class='card'>"]
    if not bad:
        h.append(f"<div class='ok'><b>✔ Em todas as {len(rows)} retas chegas tão rápido como os {who}.</b></div>")
    for r in bad[:3]:
        top = max(r["ref_end"], r["my_end"])
        lo = min(r["ref_end"], r["my_end"]) * 0.85
        wm = (r["my_end"] - lo) / (top - lo) * 100
        wr = (r["ref_end"] - lo) / (top - lo) * 100
        if r["cause"] == "carro":
            cause = "<span class='bad'>é o setup</span>"
        elif r["cause"] == "condução":
            cause = "<span class='warn'>é a saída da curva</span>"
        else:
            cause = "<span class='bad'>setup e saída da curva</span>"
        h.append(f"<div class='vs-row'><div class='t'><span>{_e(_straight_name(r, diag))}: {cause}</span><b class='bad'>{_n(r['gap_end'], 0, ' km/h')}</b></div>"
                 f"<div class='bars'><span>Tu</span><div class='b me' style='width:{wm:.0f}%'></div><span class='n'>{r['my_end']:.0f} km/h</span>"
                 f"<span>Outros</span><div class='b' style='width:{wr:.0f}%'></div><span class='n'>{r['ref_end']:.0f} km/h</span></div></div>")
    if bad and ok:
        h.append(f"<div class='vs-row ok small'>✔ Nas outras {ok} retas estás igual aos outros.</div>")
    h.append(f"<div class='small muted' style='margin-top:6px'>Comparado com os {cmp['n_cars']} {who} nesta sessão, só quando ninguém ia na aspiração.</div></div>")
    return "".join(h)


def _wing_next(res):
    """Se o carro perde nas retas por arrasto, a mudança a seguir é asa -1 (com valor válido)."""
    if any(m.get("id") == "asa" for m in (res.get("arranque") or {}).get("mudancas", [])):
        return None
    cmp = res.get("straight") or {}
    if not cmp.get("available"):
        return None
    car_loss = [r for r in cmp["rows"] if r["cause"] in ("carro", "carro e condução")]
    if not car_loss:
        return None
    diag = res["last"].diag
    lim = diag.speed.get("limiter_s_per_lap")
    params, table = res["params"], res["table"]
    w = min(car_loss, key=lambda r: r["gain_gap"])
    where = _straight_name(w, diag).lower()
    if lim is not None and math.isfinite(lim) and lim > 0.3:
        gs = params.get("gear_stack")
        tgt = table.target(gs, +1)[0] if gs else None
        return ("Caixa mais longa" + (f" ({gs.value.raw} → {tgt.text or tgt.raw})" if gs and tgt else ""),
                f"Bates no limitador {lim:.1f} s por volta e perdes velocidade na {where}. Com a caixa mais longa ganhas velocidade de ponta, mas aceleras um pouco menos.")
    wing = params.get("wing")
    if wing is None:
        return ("Menos asa (−1 grau)", f"Perdes {abs(w['gain_gap']):.0f} km/h ao longo da {where}: arrasto a mais. Com menos asa ganhas velocidade de ponta, mas tens menos apoio nas curvas rápidas.")
    val = None
    for k in (-1, 1):
        t, _ = table.target(wing, k)
        if t is not None and t.num is not None and wing.value.num is not None and t.num < wing.value.num:
            val = t
    ft = f" ({wing.value.raw} → {val.raw})" if val is not None else f" (agora {wing.value.raw})"
    return (f"Asa −1 grau{ft}",
            f"Perdes {abs(w['gain_gap']):.0f} km/h ao longo da {where}: arrasto a mais. Com menos asa ganhas velocidade de ponta, mas tens menos apoio nas curvas rápidas."
            + (f" Para não mudar o equilíbrio, {como}." if (como := compensa_menos_asa(table.spec)) else ""))


def _plan(res, adv):
    items = []
    wn = _wing_next(res)
    if wn:
        items.append(wn)
    for s in adv["alternatives"][: 2 if wn else 3]:
        items.append((s.title, _efeito_txt(s.remedy, s.targets)))
    if not items:
        return ""
    lis = "".join(f"<li><div><b>{_e(a)}</b><div class='small'>{_e(b)}</div></div></li>" for a, b in items)
    return ("<div class='sec'>A seguir</div><div class='card'><ul class='next'>" + lis +
            "</ul><div class='small muted' style='margin-top:6px'>Só depois de a app confirmar o que mudaste agora. A ordem pode mudar com o resultado do teste.</div></div>")


def _driving(res, adv):
    tips = [t["txt"] for t in adv["driver"]][:2]
    cmp = res.get("straight") or {}
    diag = res["last"].diag
    if cmp.get("available") and len(tips) < 2:
        for r in sorted([r for r in cmp["rows"] if r["cause"] == "condução"], key=lambda r: r["gap_exit"]):
            corner, sym = _corner_before(r["start_m"], diag)
            if sym is not None:
                continue
            c = f"curva {corner}" + (f" ({diag.nomes[corner]})" if diag.nomes.get(corner) else "") if corner else "curva antes da reta"
            tips.append(f"Sais da {c} {abs(r['gap_exit']):.0f} km/h mais lento do que os outros e o carro está bem nessa curva. "
                        "Abre o acelerador mais cedo e usa a pista toda à saída.")
            if len(tips) >= 2:
                break
    if not tips:
        return ""
    return ("<div class='sec'>Na condução</div><div class='card'>" +
            "".join(f"<div class='habit'><span class='warn'>▲</span> {_e(t)}</div>" for t in tips) + "</div>")


def _arranque_card(res):
    """Antes de saíres: mudanças a fazer já, pela referência da pista e pelas condições."""
    from .arranque import texto_tempo

    pl = res.get("arranque") or {}
    mud, avisos = pl.get("mudancas", []), pl.get("avisos", [])
    ref = pl.get("ref")
    if not mud and not avisos and not ref:
        return ""
    h = ["<div class='do' style='margin-bottom:14px;border-color:#6b5520;background:linear-gradient(135deg,#2a230f,#1d1d1d 75%)'>"
         "<div class='eyebrow' style='color:#fbb315'>Antes de saíres para a pista</div>"]
    if mud:
        h.append(f"<h2>Muda já {'isto' if len(mud) == 1 else f'estas {len(mud)} coisas'}</h2>")
        for m in mud:
            warn = ""
            if m.get("nota") in ("por confirmar", "provável"):
                warn = "<div class='how warn'>O valor final é o que o jogo mostrar: ainda não confirmei o salto deste parâmetro.</div>"
            h.append(f"<div class='move'><div class='what'><b>{_e(m['titulo'])}</b>"
                     f"<span class='from-to'>{_e(m['de'])}<i>→</i>{_e(m['para'])}</span></div>"
                     f"<div class='how'>{_e(m['param'])}</div>{warn}"
                     f"<p class='feel' style='margin-top:6px'>{_e(m['porque'])} {_e(m.get('depois', ''))}</p></div>")
        h.append("<p class='feel'>Estas mudanças tratam de coisas diferentes (velocidade de ponta, pneus), por isso podem ir juntas. "
                 "A app mede o resultado no stint seguinte.</p>")
    else:
        h.append("<h2>Nada a mudar antes de saíres</h2>")
    for a in avisos:
        h.append(f"<p class='reason'><span class='warn'>▲</span> {_e(a['txt'])}</p>")
    tt = texto_tempo(pl)
    if tt:
        h.append(f"<p class='feel' style='margin-top:10px'>{_e(tt)}</p>")
    if ref:
        h.append(f"<p class='feel'>Fonte: {_e(ref.get('fonte', ''))} ({_e(ref.get('data', ''))}).</p>")
    h.append("</div>")
    return "".join(h)


CONF_COR = {"alta": "#3fb950", "média": "#fbb315", "baixa": "#8b949e"}


def _completo_card(res):
    """Setup completo: o que mudar já (tudo de uma vez), a folha inteira e o que fazer depois de 5 voltas."""
    fc = res.get("completo") or {}
    if not fc.get("folha"):
        return ""

    def conf(c):
        return f"<span class='chip' style='color:{CONF_COR.get(c, '#ccc')}'>confiança {_e(c)}</span>"

    mud = fc.get("mudancas", [])
    h = ["<div class='do' style='margin-bottom:14px'><div class='eyebrow'>Setup completo para hoje</div>"]
    pf = fc.get("perfil") or {}
    h.append(f"<h2>{'Muda estas ' + str(len(mud)) + ' coisas de uma vez' if len(mud) > 1 else 'Muda isto' if mud else 'O teu setup já está certo'}</h2>")
    if pf.get("resumo"):
        h.append(f"<p class='feel' style='margin-bottom:8px'>{_e(pf['resumo'])}</p>")
    for it in mud:
        warn = ("<div class='how warn'>Confirma no jogo: este salto ainda não foi visto na tua garagem.</div>"
                if it.get("origem") in ("cerca", "por confirmar", "provável") else "")
        h.append(f"<div class='move'><div class='what'><b>{_e(it['nome'])}</b>"
                 f"<span class='from-to'>{_e(it['atual'])}<i>→</i>{_e(it['proposto'])}</span></div>{warn}"
                 f"<p class='feel' style='margin-top:6px'>{_e(it['porque'])}</p>"
                 + (f"<p class='feel' style='margin-top:4px;font-style:italic'>Para que serve: {_e(it['serve'])}</p>" if it.get("serve") else "")
                 + f"{conf(it['confianca'])}</div>")
    b = fc.get("base")
    if fc.get("alvo"):
        h.append(f"<p class='feel' style='margin-top:10px'><b>{_e(fc['alvo']['titulo'])}</b> {_e(fc['alvo']['nota'])}</p>")
    elif b:
        h.append(f"<p class='feel' style='margin-top:10px'>O resto vem do teu melhor stint aqui: {_lap(b['melhor'])}, "
                 f"média das voltas rápidas {_lap(b['media_top'])} ({b['n']} voltas limpas). Todos os valores já apareceram no teu jogo ou vêm da tabela de saltos.</p>")
    h.append("<details class='more' style='margin-top:12px'><summary>Folha inteira (todos os parâmetros)</summary>")
    tema = None
    for it in fc["folha"]:
        if it["tema"] != tema:
            tema = it["tema"]
            h.append(f"<div class='sec'>{_e(tema)}</div>")
        val = (f"{_e(it['atual'])} <i style='font-style:normal;color:var(--quiet)'>→</i> <b>{_e(it['proposto'])}</b>" if it["muda"]
               else f"<b>{_e(it['atual'])}</b> <span class='feel'>fica</span>")
        h.append(f"<div class='vs-row'><div class='t'><span>{_e(it['nome'])}</span><span>{val}</span></div>"
                 f"<div class='feel'>{_e(it['porque'])}</div>"
                 + (f"<div class='feel' style='font-style:italic'>Para que serve: {_e(it['serve'])}</div>" if it.get("serve") else "")
                 + f"{conf(it['confianca'])}</div>")
    h.append("</details>")
    if fc.get("afinacao"):
        h.append("<div class='sec'>Depois de 5 voltas limpas</div><p class='feel'>A app mede e diz qual destes grupos aplicar. "
                 "Cada grupo muda 2 coisas que puxam para o mesmo lado: uma sessão chega para afinar.</p><ul class='trust'>")
        for g in fc["afinacao"]:
            faz = "; ".join(f"{_e(x['nome'])} {_e(x['de'])} → {_e(x['para'])}" for x in g["faz"])
            h.append(f"<li><span class='ic'>›</span><div><b>{_e(g['se'])}</b><div>{faz}</div><div class='small'>{_e(g['porque'])}</div></div></li>")
        h.append("</ul>")
    h.append("</div>")
    return "".join(h)


def _simple_section(res, sid, hidden):
    last, adv = res["last"], res["advice"]
    laps = sorted(l.lap_time for l in last.laps if l.meta.get("valid", True))
    chips = [f"Melhor volta {_lap(laps[0] if laps else math.nan)}", f"{len(last.laps)} voltas"]
    c = last.cond or {}
    if "track_c" in c:
        chips.append(f"Pista {c['track_c']:.0f} °C")
    chips.append("Molhado" if c.get("wet") else "Seco")
    h = [f"<section class='session' id='{sid}'{' hidden' if hidden else ''}>",
         f"<div class='s-head'><h1>{_e(res['car'])}</h1><div class='sub'>{_e(res['track'])}</div>"
         + "".join(f"<span class='chip'>{_e(x)}</span>" for x in chips) + "</div>"]
    for w in last.diag.warnings:
        h.append(f"<div class='card small'><span class='warn'>▲</span> {_e(w)}</div>")
    h.append(_completo_card(res) or _arranque_card(res))
    h.append(_verdict_box(res, adv))
    folha_nova = bool((res.get("completo") or {}).get("mudancas"))
    if folha_nova:
        # A folha completa muda o carro: as sugestões de uma mudança de cada vez ficam para depois de a testar.
        h.append("<div class='verdict v-none'><b>O próximo passo vem depois de 5 voltas com esta folha.</b>"
                 "<div class='small'>A app mede o carro novo e diz qual dos grupos de afinação aplicar.</div></div>")
    elif any(m.get("id") == "asa" for m in (res.get("arranque") or {}).get("mudancas", [])):
        # Mudar a asa muda o equilíbrio: afinar o equilíbrio agora seria afinar um carro que já não existe.
        m = adv.get("main")
        nxt = f" Se depois a app ainda vir o mesmo problema, a seguinte é: <b>{_e(m.title)}</b>." if m else ""
        h.append("<div class='verdict v-none'><b>O equilíbrio fica para depois da asa.</b>"
                 f"<div class='small'>Menos asa muda o comportamento do carro. Faz um stint com as mudanças de cima e a app volta a medir.{nxt}</div></div>")
    else:
        h.append(_do_card(res, adv))
        h.append(_trust(res, adv))
    h.append(_vs_others(res))
    h.append(_carmap(last.diag))
    h.append(_driving(res, adv))
    if not folha_nova:
        h.append(_plan(res, adv))
    h.append("<details class='more'><summary>Ver todos os dados (para quem quer o detalhe)</summary>" + _section(res, sid + "d", False).replace("class='session'", "class='detail'", 1) + "</details>")
    h.append("</section>")
    return "".join(h)


def render(results: list, out_dir: Path, demo: bool = False) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = [r for r in results if r["last"] is not None and r["last"].diag is not None]
    h = ["<!DOCTYPE html><html lang='pt-PT'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>Driver DNA · Setup</title><style>{CSS}{SIMPLE_CSS}</style></head><body><main>"]
    tabs = "".join(f"<button data-s='s{i}' class='{'on' if i == 0 else ''}'>{_e(r['car'])} · {_e(r['track'])}</button>" for i, r in enumerate(results))
    h.append(f"<header class='top'><div class='brand'><b>DRIVER DNA</b> · setup</div><div class='tabs'>{tabs if len(results) > 1 else ''}</div></header>")
    if demo:
        h.append(f"<div class='card' style='border-color:{WARN}'><b class='warn'>▲ Dados simulados.</b> "
                 "Carro e piloto virtuais (modo demo), para mostrar o relatório. Não são voltas reais.</div>")
    if not results:
        h.append("<div class='card'>Ainda não há voltas com setup gravado. Grava pelo menos 3 voltas válidas com o gravador novo.</div>")
    for i, r in enumerate(results):
        h.append(_simple_section(r, f"s{i}", i > 0))
    h.append(f"<p class='foot'>Gerado em {datetime.now():%d/%m/%Y %H:%M}. Os valores e saltos vêm do manual oficial do carro e do que a app viu na tua garagem; "
             "nenhum valor é inventado. Muda uma coisa de cada vez.</p>")
    h.append("</main><script>" + JS + """
document.querySelectorAll('.tabs button').forEach(b=>b.addEventListener('click',()=>{
  document.querySelectorAll('.tabs button').forEach(x=>x.classList.toggle('on',x===b));
  document.querySelectorAll('section.session').forEach(s=>s.hidden=s.id!==b.dataset.s);}));
</script></body></html>""")
    path = out_dir / "driver-dna-setup.html"
    path.write_text("".join(h), encoding="utf-8")
    return path
