"""Relatório HTML: um único ficheiro, sem dependências nem internet, e dna.json.

Uma secção por sessão (carro + pista), com o foco em ajudar o piloto no carro
que está a conduzir: onde ganhar tempo, curva a curva.
"""

from __future__ import annotations

import html
import json
import math
from datetime import datetime
from pathlib import Path

from .analysis import COMPETENCIAS, WHEELS, Session
from .pistas import nome

# Paleta (modo escuro): azul = melhor volta, laranja = volta típica,
# violeta = tempo perdido (magnitude), estados sempre com ícone + texto.
BEST, TYP, LOSS = "#338ced", "#e76624", "#9887ef"
GOOD, WARN = "#0aac23", "#fbb315"


def _e(x) -> str:
    return html.escape(str(x))


def _n(x, dec=1, unit="") -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "–"
    return f"{x:.{dec}f}".replace(".", ",") + unit


def _curva(s: Session, c) -> str:
    n = nome(s.track, s.track_length, c.apex_dist)
    return f"{c.number} · {n}" if n else f"Curva {c.number}"


def _lap(t) -> str:
    if t is None or math.isnan(t):
        return "–"
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:06.3f}".replace(".", ",")


def _gain(x) -> str:
    return "–" if x is None or math.isnan(x) else ("−" if x >= 0 else "+") + _n(abs(x), 3) + " s"


def _poly(xs, ys, fx, fy) -> str:
    return " ".join(f"{fx(x):.1f},{fy(y):.1f}" for x, y in zip(xs, ys))


# ---------------------------------------------------------------------------
# Gráficos (SVG)
# ---------------------------------------------------------------------------


def track_map(s: Session) -> str:
    mp = s.traces.get("map")
    if not mp:
        return "<p class='muted'>Sem posição na pista nesta gravação.</p>"
    xs, zs = mp["x"], mp["z"]
    minx, maxx, minz, maxz = min(xs), max(xs), min(zs), max(zs)
    w, h, pad = 520, 360, 34
    sc = min((w - 2 * pad) / max(maxx - minx, 1), (h - 2 * pad) / max(maxz - minz, 1))
    ox = (w - (maxx - minx) * sc) / 2
    oz = (h - (maxz - minz) * sc) / 2
    fx = lambda x: ox + (x - minx) * sc  # noqa: E731
    fz = lambda z: oz + (maxz - z) * sc  # noqa: E731
    loss = {c.number: c.loss for c in s.corners}
    worst = max(max(loss.values()), 1e-6) if loss else 1
    pts = _poly(xs + xs[:1], zs + zs[:1], fx, fz)
    parts = [f"<svg viewBox='0 0 {w} {h}' class='map' role='img' aria-label='Mapa da pista com o tempo perdido em cada curva'>",
             f"<polyline points='{pts}' class='track-bg'/><polyline points='{pts}' class='track'/>"]
    sx, sz = fx(xs[0]), fz(zs[0])
    parts.append(f"<circle cx='{sx:.1f}' cy='{sz:.1f}' r='4' class='startdot'/><text x='{sx + 8:.1f}' y='{sz - 8:.1f}' class='lbl'>Meta</text>")
    for c in mp["corners"]:
        lv = loss.get(c["n"], 0)
        frac = max(0.0, lv) / worst
        cx, cz = fx(c["x"]), fz(c["z"])
        parts.append(
            f"<g><title>Curva {c['n']}: perdes {_n(lv, 3)} s por volta</title>"
            f"<circle cx='{cx:.1f}' cy='{cz:.1f}' r='{9 + 9 * frac:.1f}' fill='{LOSS}' fill-opacity='{0.25 + 0.75 * frac:.2f}' class='ring'/>"
            f"<text x='{cx:.1f}' y='{cz + 4:.1f}' text-anchor='middle' class='cnum'>{c['n']}</text></g>")
    parts.append("</svg>")
    return "".join(parts)


def loss_bars(s: Session) -> str:
    cs = sorted(s.corners, key=lambda c: -c.loss)
    if not cs:
        return ""
    worst = max(max(c.loss for c in cs), 1e-6)
    rows = []
    for c in cs:
        w = max(0.0, c.loss) / worst * 100
        rows.append(
            f"<div class='bar-row' title='Curva {c.number}: {_n(c.loss, 3)} s'><span>{_curva(s, c)}</span>"
            f"<span class='bar-track'><span class='bar' style='width:{w:.1f}%;background:{LOSS}'></span></span>"
            f"<span class='n'>{_n(c.loss, 3)} s</span></div>")
    return "<div class='muted small' style='margin-bottom:8px'>Tempo perdido por volta, em média</div><div class='bars'>" + "".join(rows) + "</div>"


def trace_charts(s: Session, sid: str) -> str:
    tr = s.traces
    grid = tr["grid"]
    L = grid[-1] if grid else 1
    W, left, right = 900, 56, 16
    fx = lambda d: left + d / L * (W - left - right)  # noqa: E731

    def panel(title, series, lo, hi, h, ticks):
        top, bot = 26, 22
        fy = lambda v: top + (hi - v) / (hi - lo) * (h - top - bot)  # noqa: E731
        out = [f"<svg viewBox='0 0 {W} {h}' class='trace'>", f"<text x='{left}' y='16' class='ptitle'>{_e(title)}</text>"]
        for tv in ticks:
            y = fy(tv)
            out.append(f"<line x1='{left}' x2='{W - right}' y1='{y:.1f}' y2='{y:.1f}' class='{'zero' if tv == 0 and lo < 0 else 'grid'}'/>"
                       f"<text x='{left - 8}' y='{y + 4:.1f}' text-anchor='end' class='tick'>{_n(tv, 1 if isinstance(tv, float) and tv % 1 else 0)}</text>")
        for c in s.corners:
            x = fx(c.apex_dist)
            out.append(f"<line x1='{x:.1f}' x2='{x:.1f}' y1='{top}' y2='{h - bot}' class='cmark'/>"
                       f"<text x='{x:.1f}' y='{h - 6}' text-anchor='middle' class='tick'>{c.number}</text>")
        for ys, color, width in series:
            out.append(f"<polyline points='{_poly(grid, ys, fx, fy)}' fill='none' stroke='{color}' stroke-width='{width}' stroke-linejoin='round'/>")
        out.append(f"<line class='xhair' x1='0' x2='0' y1='{top}' y2='{h - bot}' visibility='hidden'/></svg>")
        return "".join(out)

    b, t = tr["best"], tr["typical"]
    kmh = lambda arr: [v * 3.6 for v in arr]  # noqa: E731
    top_v = math.ceil(max(max(b["speed"]), max(t["speed"])) * 3.6 / 50) * 50
    speed = panel("Velocidade (km/h)", [(kmh(t["speed"]), TYP, 2), (kmh(b["speed"]), BEST, 2)],
                  0, top_v, 250, list(range(0, top_v + 1, 50)))
    dtop = math.ceil((max(abs(v) for v in tr["delta"]) or 0.1) * 10) / 10
    delta = panel("Tempo perdido acumulado ao longo da volta (s): a subir = a volta típica está a perder tempo",
                  [(tr["delta"], LOSS, 2)], -dtop, dtop, 170, [-dtop, 0, dtop])
    pedals = panel("Acelerador e travão (%)",
                   [([v * 100 for v in t["throttle"]], TYP, 1.5), ([v * 100 for v in b["throttle"]], BEST, 1.5),
                    ([v * 100 for v in t["brake"]], TYP, 1.5), ([v * 100 for v in b["brake"]], BEST, 1.5)],
                   0, 100, 190, [0, 50, 100])
    data = {
        "grid": [round(v, 1) for v in grid], "L": L, "left": left, "right": right, "W": W,
        "vb": [round(v * 3.6, 1) for v in b["speed"]], "vt": [round(v * 3.6, 1) for v in t["speed"]],
        "d": [round(v, 3) for v in tr["delta"]],
        "tb": [round(v * 100) for v in b["throttle"]], "tt": [round(v * 100) for v in t["throttle"]],
        "bb": [round(v * 100) for v in b["brake"]], "bt": [round(v * 100) for v in t["brake"]],
        "gb": [round(v) for v in b.get("gear", [])], "gt": [round(v) for v in t.get("gear", [])],
    }
    legend = (f"<div class='legend'><span><i style='background:{BEST}'></i>Melhor volta (n.º {tr['best_index']}, {_lap(tr['best_lap'])})</span>"
              f"<span><i style='background:{TYP}'></i>Volta típica (n.º {tr['typical_index']}, {_lap(tr['typical_lap'])})</span>"
              "<span class='muted'>Os números no eixo são as curvas. Passa o rato para ver os valores.</span></div>")
    return (f"<div class='traces' id='tr-{sid}'>{legend}{speed}{delta}{pedals}<div class='tip' hidden></div>"
            f"<script type='application/json' class='trdata'>{json.dumps(data)}</script></div>")


def lap_chart(s: Session) -> str:
    rows = s.lap_rows
    if not rows:
        return ""
    W, H, left, right, top, bot = 900, 220, 64, 16, 16, 30
    span = s.best_lap * 0.05
    step = next(x for x in (0.5, 1.0, 2.0, 5.0, 10.0) if span / x <= 6)
    lo = math.floor((min(min(r["lap_time"] for r in rows), s.theoretical) - 0.2) / step) * step
    hi = lo + math.ceil((s.best_lap * 1.05 - lo) / step) * step
    n = len(rows)
    fx = lambda i: left + (i + 0.5) / n * (W - left - right)  # noqa: E731
    fy = lambda v: top + (hi - min(v, hi)) / (hi - lo) * (H - top - bot)  # noqa: E731
    out = [f"<svg viewBox='0 0 {W} {H}' class='laps' role='img' aria-label='Tempo de cada volta'>"]
    for k in range(int(round((hi - lo) / step)) + 1):
        v = lo + step * k
        y = fy(v)
        out.append(f"<line x1='{left}' x2='{W - right}' y1='{y:.1f}' y2='{y:.1f}' class='grid'/>"
                   f"<text x='{left - 8}' y='{y + 4:.1f}' text-anchor='end' class='tick'>{_lap(v)[:-2]}</text>")
    y = fy(s.theoretical)
    out.append(f"<line x1='{left}' x2='{W - right}' y1='{y:.1f}' y2='{y:.1f}' class='ref'/>"
               f"<text x='{W - right}' y='{y + 16:.1f}' text-anchor='end' class='tick'>volta teórica {_lap(s.theoretical)}</text>")
    pts = [(fx(i), fy(r["lap_time"])) for i, r in enumerate(rows)]
    out.append("<polyline points='" + " ".join(f"{x:.1f},{y:.1f}" for x, y in pts) + "' class='lapline'/>")
    for i, r in enumerate(rows):
        x, y = pts[i]
        best = r["valid"] and abs(r["lap_time"] - s.best_lap) < 1e-6
        cls = "dot best" if best else ("dot" if r["valid"] else "dot invalid")
        note = " · fora da escala" if r["lap_time"] > hi else ""
        out.append(f"<g><title>Volta {r['lap_index']}: {_lap(r['lap_time'])} ({'válida' if r['valid'] else 'inválida'}){note}</title>"
                   f"<circle cx='{x:.1f}' cy='{y:.1f}' r='{7 if best else 5}' class='{cls}'/></g>")
        if n <= 40:
            out.append(f"<text x='{x:.1f}' y='{H - 10}' text-anchor='middle' class='tick'>{r['lap_index']}</text>")
    out.append("</svg>")
    return "".join(out)


def _measured(s: Session, key: str) -> str:
    """O número medido por trás de cada nota, para se poder confirmar."""
    r = lambda k, f=1.0: s.raw.get(k, math.nan) * f  # noqa: E731
    return {
        "travagem": lambda: f"pico de {_n(r('peak', 100), 0)}% em {_n(r('t_peak'), 2)} s",
        "bloqueios": lambda: f"bloqueios em {_n(r('lock_rate', 100), 0)}% das travagens",
        "abs": lambda: f"ABS ativo em {_n(r('abs_heavy', 100), 0)}% do tempo das travagens fortes",
        "trail": lambda: f"{_n(r('trail', 100), 0)}% do tempo de travagem já a curvar",
        "transicao": lambda: f"{_n(r('coast'), 2)} s sem pedais",
        "vmin": lambda: f"costumas passar a {_n(r('vmin_ratio', 100), 1)}% da tua melhor velocidade",
        "tracao": lambda: f"patinagem em {_n(r('spin_rate', 100), 0)}% das saídas, TC a cortar em {_n(r('tc', 100), 0)}% do tempo",
        "acelerador": lambda: f"{_n(r('lifts'), 1)} levantamentos por curva, a fundo {_n(r('t_full_loss'), 2)} s mais tarde do que na tua melhor",
        "traseira": lambda: f"escorrega em {_n(r('slide_rate', 100), 0)}% das passagens",
        "suavidade": lambda: f"{_n(r('corrections'), 1)} correções por curva",
        "consistencia": lambda: f"ponto de travagem varia {_n(r('bp_std'), 0)} m, tempo por volta varia {_n(r('lap_cv', 100), 1)}%",
        "mudancas": lambda: f"mudas a {_n(r('shift_rpm', 100), 0)}% do regime ideal",
    }[key]()


def score_bars(s: Session) -> str:
    rows = []
    for key, name, desc in COMPETENCIAS:
        v = s.scores.get(key)
        if v is None or math.isnan(v):
            continue
        if v >= 70:
            tag = f"<span class='tag' style='color:{GOOD}'>✔ ponto forte</span>"
        elif v <= 45:
            tag = f"<span class='tag' style='color:{WARN}'>▲ a trabalhar</span>"
        else:
            tag = "<span class='tag muted'>● razoável</span>"
        rows.append(f"<div><div class='score-head'><b>{_e(name)}</b>{tag}<span class='score-val'>{v:.0f}</span></div>"
                    f"<div class='bar-track'><span class='bar' style='width:{v:.0f}%;background:{BEST}'></span></div>"
                    f"<div class='muted small'>{_e(desc)}</div><div class='small'>Medido: {_e(_measured(s, key))}</div></div>")
    return "<div class='scores'>" + "".join(rows) + "</div>"


def tyres(s: Session) -> str:
    st = s.car_stats
    if "temp_fl" not in st:
        return "<p class='muted'>O iRacing só mede a temperatura dos pneus quando paras nas boxes, por isso não aparece volta a volta.</p>"
    names = {"fl": "Frente esq.", "fr": "Frente dir.", "rl": "Trás esq.", "rr": "Trás dir."}
    cells = "".join(
        f"<div class='tyre'><div class='muted small'>{names[k]}</div><div class='big'>{_n(st.get('temp_' + k), 0)} °C</div>"
        f"<div class='small'>{_n(st.get('press_' + k), 0)} kPa · desgaste {_n(st.get('wear_' + k), 2)}%/volta</div>"
        f"<div class='small muted'>disco de travão até {_n(st.get('btemp_' + k), 0)} °C</div></div>" for k in WHEELS)
    front = (st["temp_fl"] + st["temp_fr"]) / 2
    rear = (st["temp_rl"] + st["temp_rr"]) / 2
    lft = (st["temp_fl"] + st["temp_rl"]) / 2
    rgt = (st["temp_fr"] + st["temp_rr"]) / 2
    note = (f"A frente está {_n(abs(front - rear), 1)} °C {'mais quente' if front >= rear else 'mais fria'} do que a traseira e o lado "
            f"esquerdo {_n(abs(lft - rgt), 1)} °C {'mais quente' if lft >= rgt else 'mais frio'} do que o direito "
            "(média do centro do piso ao longo da volta).")
    return f"<div class='tyres'>{cells}</div><p class='muted small'>{note}</p>"


def stat_tiles(s: Session) -> str:
    st = s.car_stats
    g = lambda k, f=1.0: st[k] * f if k in st else math.nan  # noqa: E731
    items = [
        ("Velocidade máxima", _n(g("top_speed", 3.6), 0, " km/h")),
        ("A fundo", _n(g("full_throttle", 100), 0, "% da volta")),
        ("A travar", _n(g("braking", 100), 0, "% da volta")),
        ("Sem pedais", _n(g("coasting", 100), 1, "% da volta")),
        ("Combustível", _n(g("fuel"), 2, " L/volta")),
        ("Passas de mudança a", _n(g("shift_rpm", 100), 0, "% do regime máx.")),
        ("Desaceleração máxima", _n(g("max_decel"), 2, " g")),
        ("ABS a atuar", _n(g("abs", 100), 0, "% da travagem")),
        ("TC a atuar", _n(g("tc", 100), 0, "% da saída")),
    ]
    if "best_sectors" in st:
        items.append(("Melhores setores (s)", " · ".join(_n(v, 3) for v in st["best_sectors"])))
    return "<div class='tiles'>" + "".join(
        f"<div class='tile'><div class='muted small'>{_e(a)}</div><div class='tile-v'>{_e(b)}</div></div>"
        for a, b in items if not b.startswith("–")) + "</div>"


def corner_table(s: Session) -> str:
    head = ("<tr><th>Curva</th><th>Perdes</th><th>Ponto de travagem</th><th>Entrada</th><th>Mínima</th><th>Saída</th>"
            "<th>Trail</th><th>Sem pedais</th><th>Mudança</th><th>Bloqueia</th><th>Patina</th><th>Escorrega</th></tr>")
    rows = []
    for c in sorted(s.corners, key=lambda c: c.number):
        b, t = c.best, c.typical

        def rate(k):
            if k not in c.rows[0]:
                return "–"
            return _n(100 * sum(bool(r.get(k)) for r in c.rows) / len(c.rows), 0, "%")

        def sp(k):
            return f"{_n(t[k] * 3.6, 0)} <span class='muted'>/ {_n(b[k] * 3.6, 0)}</span>"

        bp = t["brake_point"] - b["brake_point"]
        gear = f"{int(t['gear_apex'])}.ª" if t.get("gear_apex") else "–"
        rows.append(
            f"<tr><td><b>{_curva(s, c)}</b></td><td class='n'>{_n(c.loss, 3)} s</td><td class='n'>{'+' if bp > 0 else ''}{_n(bp, 0)} m</td>"
            f"<td class='n'>{sp('entry_speed')}</td><td class='n'>{sp('min_speed')}</td><td class='n'>{sp('exit_speed')}</td>"
            f"<td class='n'>{_n(t['trail'] * 100, 0)}%</td><td class='n'>{_n(t['coast'], 2)} s</td><td class='n'>{gear}</td>"
            f"<td class='n'>{rate('lock')}</td><td class='n'>{rate('spin')}</td><td class='n'>{rate('slide')}</td></tr>")
    return (f"<div class='scroll'><table>{head}{''.join(rows)}</table></div>"
            "<p class='muted small'>Velocidades em km/h: típica / <span class='muted'>na tua melhor passagem</span>. "
            "Ponto de travagem: diferença face à melhor passagem (negativo = travas mais cedo). "
            "Bloqueia, patina e escorrega: % das passagens em que aconteceu.</p>")


# ---------------------------------------------------------------------------
# Página
# ---------------------------------------------------------------------------

CSS = """
:root{--bg:#121212;--card:#1d1d1d;--card2:#262626;--ink:#efefef;--quiet:#9c9c9c;--line:#333;--best:%(BEST)s;--typ:%(TYP)s;--loss:%(LOSS)s}
*{box-sizing:border-box}html{color-scheme:dark}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:1040px;margin:0 auto;padding:28px 20px 80px}
header.top{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap;margin-bottom:18px}
.brand{font-weight:800;letter-spacing:.08em;font-size:13px;color:var(--quiet)}.brand b{color:var(--ink)}
.tabs{display:flex;gap:8px;flex-wrap:wrap}.tabs button{background:var(--card);color:var(--quiet);border:1px solid var(--line);border-radius:999px;padding:7px 14px;font:inherit;font-size:13px;cursor:pointer}
.tabs button.on{background:var(--ink);color:#111;border-color:var(--ink)}
.hero{background:linear-gradient(135deg,#1c2a3b 0%%,#1d1d1d 65%%);border:1px solid var(--line);border-radius:16px;padding:26px}
.hero h1{margin:2px 0 0;font-size:32px;line-height:1.15}.hero .sub{color:var(--quiet);margin:6px 0 20px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}
.kpi{background:rgba(0,0,0,.28);border-radius:12px;padding:12px 14px}.kpi .v{font-size:25px;font-weight:700;font-variant-numeric:tabular-nums}.kpi .k{color:var(--quiet);font-size:12.5px}
h2{font-size:20px;margin:42px 0 4px}.lead{color:var(--quiet);margin:0 0 12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin:10px 0}
.top3{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:12px}
.focus{background:var(--card);border:1px solid var(--line);border-top:4px solid var(--loss);border-radius:14px;padding:16px 18px}
.focus h3{margin:0;font-size:19px;display:flex;justify-content:space-between;gap:8px}.focus .gain{color:var(--loss);font-variant-numeric:tabular-nums}
.focus ul{margin:12px 0 0;padding-left:18px}.focus li{margin:7px 0}.area{display:block;font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:var(--quiet)}
.two{display:grid;grid-template-columns:1.25fr 1fr;gap:20px;align-items:center}@media(max-width:820px){.two{grid-template-columns:1fr}}
svg{width:100%%;height:auto;display:block}
.map .track-bg{fill:none;stroke:#000;stroke-width:14;stroke-linejoin:round;opacity:.5}.map .track{fill:none;stroke:#4d4d4d;stroke-width:8;stroke-linejoin:round}
.map .ring{stroke:var(--card);stroke-width:2}.map .cnum{fill:#fff;font-size:12px;font-weight:700}.map .lbl{fill:var(--quiet);font-size:12px}.map .startdot{fill:var(--ink)}
.bars{display:flex;flex-direction:column;gap:8px}.bar-row{display:grid;grid-template-columns:112px 1fr 66px;gap:10px;align-items:center;font-size:13.5px}
.bar-track{background:var(--card2);border-radius:4px;height:12px;overflow:hidden;display:block}.bar{display:block;height:100%%;border-radius:0 4px 4px 0}
.n{text-align:right;font-variant-numeric:tabular-nums}
.traces{position:relative}.trace{margin-top:8px}.grid{stroke:#2a2a2a}.zero{stroke:#555}.cmark{stroke:#2e2e2e;stroke-dasharray:2 4}
.tick{fill:var(--quiet);font-size:11.5px}.ptitle{fill:var(--ink);font-size:13px;font-weight:600}
.xhair{stroke:var(--ink);stroke-width:1;opacity:.6}.tip{position:absolute;pointer-events:none;background:#0b0b0b;border:1px solid var(--line);border-radius:8px;padding:8px 10px;font-size:12.5px;line-height:1.55;white-space:nowrap;z-index:5}
.legend{display:flex;gap:18px;flex-wrap:wrap;font-size:13px}.legend i{display:inline-block;width:16px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}
.laps .dot{fill:var(--typ);stroke:var(--card);stroke-width:2}.laps .dot.best{fill:var(--best)}.laps .dot.invalid{fill:var(--card);stroke:var(--quiet);stroke-width:1.5}
.laps .lapline{fill:none;stroke:#444;stroke-width:1.5}.laps .ref{stroke:var(--best);stroke-dasharray:5 5;opacity:.7}
.scores{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px 30px}.score-head{display:flex;gap:10px;align-items:baseline;margin-bottom:5px}
.score-val{margin-left:auto;font-weight:700;font-variant-numeric:tabular-nums}.tag{font-size:12px;font-weight:600}
.habit{padding:12px 0;border-bottom:1px solid var(--line)}.habit:last-child{border:0}.habit .adv{color:var(--quiet);font-size:14px;margin-top:3px;padding-left:20px}
.tyres{display:grid;grid-template-columns:1fr 1fr;gap:10px}.tyre{background:var(--card2);border-radius:10px;padding:12px}.big{font-size:22px;font-weight:700}
.tiles{display:grid;grid-template-columns:1fr 1fr;gap:10px}.tile{background:var(--card2);border-radius:10px;padding:10px 12px}.tile-v{font-weight:600;font-variant-numeric:tabular-nums}
.scroll{overflow-x:auto}table{width:100%%;border-collapse:collapse;font-size:13.5px}th,td{padding:8px;border-bottom:1px solid var(--line);text-align:left;white-space:nowrap}th{color:var(--quiet);font-weight:600}
.muted{color:var(--quiet)}.small{font-size:12.5px}.foot{color:var(--quiet);font-size:12.5px;margin-top:40px;border-top:1px solid var(--line);padding-top:14px}
section.session[hidden]{display:none}
""" % {"BEST": BEST, "TYP": TYP, "LOSS": LOSS}

JS = """
document.querySelectorAll('.tabs button').forEach(b=>b.addEventListener('click',()=>{
  document.querySelectorAll('.tabs button').forEach(x=>x.classList.toggle('on',x===b));
  document.querySelectorAll('section.session').forEach(s=>s.hidden=s.id!==b.dataset.s);
}));
const fmt=(v,d)=>v.toFixed(d).replace('.',',');
const B='%(BEST)s',T='%(TYP)s';
document.querySelectorAll('.traces').forEach(box=>{
  const D=JSON.parse(box.querySelector('.trdata').textContent);
  const tip=box.querySelector('.tip');const svgs=[...box.querySelectorAll('svg.trace')];
  const hide=()=>{tip.hidden=true;svgs.forEach(s=>s.querySelector('.xhair').setAttribute('visibility','hidden'));};
  const move=(ev,svg)=>{
    const r=svg.getBoundingClientRect();const sx=(ev.clientX-r.left)/r.width*D.W;
    const frac=(sx-D.left)/(D.W-D.left-D.right);if(frac<0||frac>1){hide();return;}
    const i=Math.min(D.grid.length-1,Math.max(0,Math.round(frac*(D.grid.length-1))));
    const x=D.left+D.grid[i]/D.L*(D.W-D.left-D.right);
    svgs.forEach(s=>{const h=s.querySelector('.xhair');h.setAttribute('x1',x);h.setAttribute('x2',x);h.setAttribute('visibility','visible');});
    const two=(a,b,u)=>`<b style="color:${B}">${a}${u}</b> / <b style="color:${T}">${b}${u}</b>`;
    tip.innerHTML=`<b>${Math.round(D.grid[i])} m</b> <span style="color:#9c9c9c">melhor / típica</span>`+
      `<br>Velocidade: ${two(fmt(D.vb[i],0),fmt(D.vt[i],0),' km/h')}`+
      `<br>Acelerador: ${two(D.tb[i],D.tt[i],'%%')}<br>Travão: ${two(D.bb[i],D.bt[i],'%%')}`+
      (D.gb.length?`<br>Mudança: ${two(D.gb[i],D.gt[i],'.ª')}`:'')+
      `<br>Tempo perdido até aqui: <b>${D.d[i]>=0?'+':'−'}${fmt(Math.abs(D.d[i]),3)} s</b>`;
    tip.hidden=false;const br=box.getBoundingClientRect();
    let lx=ev.clientX-br.left+14;if(lx>br.width-250)lx=ev.clientX-br.left-250;
    tip.style.left=lx+'px';tip.style.top=(ev.clientY-br.top+12)+'px';
  };
  svgs.forEach(s=>{s.addEventListener('mousemove',e=>move(e,s));s.addEventListener('mouseleave',hide);});
});
""" % {"BEST": BEST, "TYP": TYP}


def _session_html(s: Session, sid: str, hidden: bool) -> str:
    times = sorted(r["lap_time"] for r in s.lap_rows if r["valid"])
    median = times[len(times) // 2] if times else math.nan
    h = [f"<section class='session' id='{sid}'{' hidden' if hidden else ''}>"]
    h.append(f"<div class='hero'><div class='muted small'>{_e(s.sim)} · {_e(s.car_class or 'classe ?')} · sessão de {_e(s.recorded_at[:10])}</div>"
             f"<h1>{_e(s.car)}</h1><div class='sub'>{_e(s.track)} · {len(s.lap_rows)} voltas gravadas, {len(s.laps)} usadas na análise</div>"
             "<div class='kpis'>"
             f"<div class='kpi'><div class='k'>Melhor volta</div><div class='v' style='color:{BEST}'>{_lap(s.best_lap)}</div></div>"
             f"<div class='kpi'><div class='k'>Volta teórica (melhores troços)</div><div class='v'>{_lap(s.theoretical)}</div></div>"
             f"<div class='kpi'><div class='k'>Ainda por ganhar na melhor volta</div><div class='v' style='color:{LOSS}'>{_n(s.best_lap - s.theoretical, 3, ' s')}</div></div>"
             f"<div class='kpi'><div class='k'>Volta típica face à melhor</div><div class='v'>+{_n(median - s.best_lap, 3, ' s')}</div></div>"
             "</div></div>")

    top = sorted(s.corners, key=lambda c: -c.loss)[:3]
    h.append("<h2>Onde ganhar tempo</h2>"
             f"<p class='lead'>As 3 curvas onde mais perdes face à tua melhor passagem. Juntas valem cerca de "
             f"{_n(sum(max(0.0, c.loss) for c in top), 2)} s por volta.</p><div class='top3'>")
    for c in top:
        tips = "".join(f"<li><span class='area'>{_e(t['area'])}</span>{_e(t['texto'])}</li>" for t in c.tips) or \
            "<li class='muted'>Sem uma causa única: a diferença está espalhada pela curva.</li>"
        h.append(f"<div class='focus'><h3><span>{_curva(s, c)}</span><span class='gain'>perdes {_n(c.loss, 3)} s</span></h3>"
                 f"<div class='muted small'>ápex a {c.apex_dist:.0f} m da meta · tempo perdido por volta, em média</div><ul>{tips}</ul></div>")
    h.append("</div>")

    h.append("<h2>Mapa da pista</h2><p class='lead'>Quanto maior e mais forte o círculo, mais tempo perdes nessa curva.</p>"
             f"<div class='card two'><div>{track_map(s)}</div><div>{loss_bars(s)}</div></div>")
    h.append("<h2>Melhor volta vs volta típica</h2><p class='lead'>Onde a linha laranja se afasta da azul, conduziste de forma diferente. "
             "O gráfico do meio mostra em que zonas o tempo se perde.</p>"
             f"<div class='card'>{trace_charts(s, sid)}</div>")
    h.append("<h2>Tempos por volta</h2><p class='lead'>Azul: a melhor volta. Círculos vazios: voltas inválidas. "
             "A linha tracejada é a volta teórica.</p>"
             f"<div class='card'>{lap_chart(s)}</div>")
    h.append("<h2>As tuas competências neste carro</h2><p class='lead'>De 0 a 100, a partir de todas as curvas desta sessão.</p>"
             + (f"<p class='muted'>Só {len(s.laps)} voltas contaram: as notas são uma primeira estimativa. Com 8 ou mais ficam mais fiáveis.</p>"
                if len(s.laps) < 8 else "") +
             f"<div class='card'>{score_bars(s)}</div>")
    h.append("<h2>Hábitos a corrigir</h2><p class='lead'>Padrões que se repetem em quase todas as curvas com este carro.</p><div class='card'>")
    if s.habits:
        for hb in s.habits:
            h.append(f"<div class='habit'><div><span style='color:{WARN}'>▲</span> {_e(hb['frase'])}</div><div class='adv'>{_e(hb['conselho'])}</div></div>")
    else:
        h.append(f"<div class='habit'><span style='color:{GOOD}'>✔</span> Não foram detetados hábitos fora do normal.</div>")
    h.append("</div>")
    h.append("<h2>Carro e pneus</h2><p class='lead'>Valores típicos das voltas válidas.</p>"
             f"<div class='card two'><div>{tyres(s)}</div><div>{stat_tiles(s)}</div></div>")
    h.append(f"<h2>Detalhe por curva</h2><div class='card'>{corner_table(s)}</div></section>")
    return "".join(h)


def render(sessions: list[Session], out_dir: Path, demo: bool = False) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sessions = [s for s in sessions if s.corners]
    h = ["<!DOCTYPE html><html lang='pt-PT'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
         f"<title>Driver DNA</title><style>{CSS}</style></head><body><main>"]
    tabs = "".join(f"<button data-s='s{i}' class='{'on' if i == 0 else ''}'>{_e(s.car)} · {_e(s.track)}</button>" for i, s in enumerate(sessions))
    h.append(f"<header class='top'><div class='brand'><b>DRIVER DNA</b> · relatório de sessão</div><div class='tabs'>{tabs if len(sessions) > 1 else ''}</div></header>")
    if demo:
        h.append(f"<div class='card' style='border-color:{WARN}'><b style='color:{WARN}'>▲ Dados simulados.</b> "
                 "Este relatório usa voltas de um piloto virtual (modo demo), não voltas reais.</div>")
    if not sessions:
        h.append("<div class='card'>Ainda não há voltas suficientes. São precisas pelo menos 3 voltas válidas no mesmo carro e pista.</div>")
    for i, s in enumerate(sessions):
        h.append(_session_html(s, f"s{i}", i > 0))
    h.append(f"<p class='foot'>Gerado em {datetime.now():%d/%m/%Y %H:%M}. A referência és tu: a tua melhor passagem em cada curva, "
             "com este carro e nesta pista. Os limiares das competências são provisórios.</p>")
    h.append(f"</main><script>{JS}</script></body></html>")
    path = out_dir / "driver-dna.html"
    path.write_text("".join(h), encoding="utf-8")
    _write_json(sessions, out_dir / "dna.json")
    return path


def _write_json(sessions: list[Session], path: Path):
    def clean(o):
        if isinstance(o, float) and math.isnan(o):
            return None
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        return o

    payload = {"gerado_em": datetime.now().isoformat(timespec="seconds"), "sessoes": [
        {"sim": s.sim, "carro": s.car, "classe": s.car_class, "pista": s.track,
         "melhor_volta": s.best_lap, "volta_teorica": s.theoretical,
         "competencias": s.scores, "metricas": s.raw, "habitos": s.habits, "carro_e_pneus": s.car_stats,
         "voltas": s.lap_rows,
         "curvas": [{"curva": c.number, "apex_m": c.apex_dist, "perda_s": c.loss, "dicas": c.tips,
                     "melhor": c.best, "tipico": c.typical} for c in s.corners]}
        for s in sessions]}
    path.write_text(json.dumps(clean(payload), ensure_ascii=False, indent=1), encoding="utf-8")
