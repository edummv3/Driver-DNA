"""Setup completo: todos os parâmetros de uma vez, para o carro, a pista e as condições de hoje.

Em vez de mudar uma coisa de cada vez durante dias, a app monta logo uma folha
inteira e diz, para cada linha, porquê e com que confiança:

- alta: medido nas tuas voltas ou escrito no manual/jogo;
- média: regra do manual aplicada aos teus dados;
- baixa: só teoria (fica como está até as voltas dizerem o contrário).

De onde vem cada valor, por esta ordem:
1. O teu melhor stint neste carro e pista (o setup mecânico que já provaste).
2. O perfil da pista (pouco ou muito apoio, corretores) e a referência mais
   recente de pilotos rápidos (referencias.json).
3. O manual e o texto da garagem do jogo (efeitos e limites de cada parâmetro).
4. As temperaturas e pressões dos pneus do último stint, e as condições de agora.

Só mostra valores que o jogo aceita: vêm da tabela de saltos (manual ou
aprendidos) ou já apareceram no jogo. Quando o salto não é conhecido, diz
"cerca de" e avisa.

Depois de um stint com a folha, a afinação é feita em grupos de mudanças
(no máximo 3 por stint), escolhidos pelo que o carro fizer em pista.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import replace
from pathlib import Path

from . import amortecedores, conforto, objetivo
from .params import Param, parse_value

# Perfil de cada pista já andada: "desvio_equilibrio_pct" decide a asa de partida; "corretores" os amortecedores.
# "apoio" é o da tabela dos manuais.
PERFIS = {
    "monza": {
        "nome": "Monza", "apoio": "médio", "corretores": "altos",
        # quanto do apoio se passa para a frente em relação à asa máxima (pontos de %)
        "desvio_equilibrio_pct": 2.0,
        "lentas": "1.ª chicane, Roggia", "medias": "Lesmo 1 e 2", "rapidas": "Curva Grande, Ascari, Parabólica",
        "resumo": "Pista de apoio médio (manual do iRacing): retas longas, travagens fortes para chicanes lentas com corretores altos, "
                  "e três curvas rápidas onde a traseira tem de ficar quieta.",
    },
}

ORDEM_TEMAS = ["Aerodinâmica", "Suspensão", "Pneus e geometria", "Caixa e diferencial", "Travões e eletrónica", "Combustível"]


def perfil(track: str) -> dict | None:
    t = (track or "").lower()
    return next((p for k, p in PERFIS.items() if k in t), None)


def perfil_manual(track: str, classe: str = "GT3") -> dict | None:
    """Nível de apoio da tabela dos manuais oficiais (igual em todos os GT3). Só um ponto de partida para quando
    ainda não há voltas: a asa de partida sai daqui (asa_manual) e as voltas afinam-na."""
    import json

    f = Path(__file__).resolve().parent / f"pistas_apoio_{classe.lower()}.json"
    try:
        tab = json.loads(f.read_text(encoding="utf-8")).get("pistas", {})
    except (OSError, ValueError):
        return None
    t = (track or "").lower()
    base = t.split(" - ")[0].strip()
    nome = next((k for k in tab if k.lower() in t or (base and base in k.lower())), None)
    if nome is None:
        return None
    return {"nome": nome, "apoio": tab[nome], "manual": True,
            "resumo": f"Os manuais do iRacing dão {nome} como pista de apoio {tab[nome]}. É daí que a asa parte; "
                      "depois afina-se pelo que o carro faz nas tuas voltas."}


# Fração da volta (em tempo) com o acelerador a fundo. Quase não depende da asa (ao contrário da velocidade máxima),
# por isso serve para saber que tipo de pista é sem cair na regra circular "asa alta -> pouca velocidade -> mais asa".
A_FUNDO = {"baixo": 0.68, "alto": 0.55}  # estimativa: Monza ~0,7; pistas lentas e sinuosas ~0,5


def perfil_auto(track: str, stints=None) -> dict | None:
    """Perfil de qualquer pista a partir das tuas voltas: quanto tempo a fundo e quais são as curvas lentas, médias e rápidas.

    É uma estimativa: diz o tipo de pista, não decide a asa sozinho (a asa decide-se em pista, pelo que o carro faz)."""
    import numpy as np

    from .diagnose import voltas_usadas

    st = next((s for s in reversed(stints or []) if getattr(s, "diag", None) is not None), None)
    if st is None:
        return None
    fr = []
    for l in voltas_usadas(st.laps):
        d = getattr(l, "data", None)
        if not d or "throttle" not in d or "t" not in d:
            continue
        dt = np.gradient(np.asarray(d["t"], float))
        fr.append(float(np.sum(dt[np.asarray(d["throttle"]) > 0.95]) / max(1e-6, float(np.sum(dt)))))
    if not fr:
        return None
    f = float(np.median(fr))
    apoio = "baixo" if f >= A_FUNDO["baixo"] else "alto" if f <= A_FUNDO["alto"] else "médio"
    diag = st.diag
    grupos = {}
    for c in diag.corners:
        grupos.setdefault(c["cls"], []).append(c["n"])
    onde = {k: diag.onde(v) for k, v in grupos.items() if v}
    return {"nome": track, "apoio": apoio, "auto": True, "a_fundo": f,
            "lentas": onde.get("lenta", ""), "medias": onde.get("media", ""), "rapidas": onde.get("rapida", ""),
            "resumo": f"Perfil estimado pelas tuas voltas: {f * 100:.0f}% do tempo a fundo, pista de apoio {apoio}. "
                      "É uma estimativa: as mudanças continuam a sair do que o carro faz em pista."}


# -- ajudas ------------------------------------------------------------------
def _com_valor(p: Param, raw: str) -> Param:
    return replace(p, value=parse_value(raw))


def _vistos(table, p: Param) -> list[float]:
    from .table import canon

    e = table.data.get(canon(p.pid), {})
    return e.get("values", []) if e.get("unit") == p.value.unit else []


def _valor_para(table, p: Param, alvo: float) -> tuple[str, str]:
    """O valor válido mais perto de 'alvo'. Devolve (texto, origem): 'manual'/'aprendido'/'provável', 'visto' ou 'cerca'."""
    lo, hi = table.limites(p)
    alvo = max(alvo, lo) if lo is not None else alvo  # nunca fora dos limites do jogo
    alvo = min(alvo, hi) if hi is not None else alvo
    info = table.info(p)
    if info.step:
        n = int(round((alvo - p.value.num) / info.step))
        tgt, note = table.target(p, n)
        if tgt is not None:
            return tgt.raw, note
    vistos = _vistos(table, p)
    for v in vistos:
        if abs(v - alvo) < 1e-6:
            dec = p.value.decimals
            return parse_value(f"{v:.{dec}f}{_unidade(p)}").raw, "visto"
    dec = p.value.decimals
    return f"{alvo:.{dec}f}{_unidade(p)}", "cerca"


def _cliques(table, pid: str, sentido: str) -> int | None:
    """+1 ou -1 para 'softer'/'stiffer' (barras) ou 'damping'/'undamping' (amortecedores), pelo manual do carro.

    O sentido muda de carro para carro (no Corvette a barra 6 é a mais macia e 0 cliques é o máximo de
    amortecimento). Se o ficheiro do carro não o disser, devolve None e a linha não aparece."""
    sp = table.spec.get("params", {}).get(pid, {})
    d = sp.get("stiffer" if sentido in ("stiffer", "softer") else "more_damping")
    if d not in ("up", "down"):
        return None
    s = 1 if d == "up" else -1
    return s if sentido in ("stiffer", "damping") else -s


def _unidade(p: Param) -> str:
    import re

    m = re.fullmatch(r"[+-]?\d+(?:\.\d+)?(\s*)(.*)", p.value.raw)
    return (m.group(1) + m.group(2)) if m else ""


# Para que serve cada parâmetro, em palavras simples (o "porquê" de cada linha diz o que a mudança faz).
SERVE = {
    "wing": "A asa empurra a traseira contra o chão. Mais asa: traseira mais presa nas curvas rápidas, mas menos velocidade nas retas.",
    "arb_f": "A barra da frente liga as duas rodas da frente. Mais macia (número mais alto): a frente agarra mais e o carro vira melhor; mais rígida: reage mais depressa mas sai mais de frente.",
    "arb_r": "A barra de trás liga as duas rodas de trás. Mais rígida (número mais baixo): o carro roda mais mas a traseira solta-se mais; mais macia: traseira mais presa.",
    "spring": "As molas seguram o peso do carro. Mais rígidas: carro mais estável e baixo nas curvas rápidas, mas com menos aderência nos corretores e nas curvas lentas.",
    "camber": "A cambagem é a inclinação da roda vista de frente. Mais negativa ajuda a curvar; em excesso, aquece só o lado de dentro do pneu e perde aderência a travar e a acelerar.",
    "pressure": "A pressão a frio decide a pressão a quente. Pressão a mais: o pneu fica duro e escorrega; a menos: fica mole e lento a reagir.",
    "toe_front": "A convergência é o ângulo das rodas vistas de cima. Mais negativa: o carro vira mais depressa à entrada mas gasta e aquece mais os pneus.",
    "toe_r": "A convergência de trás prende a traseira. Mais positiva: traseira mais estável, mas o carro roda menos e perde um pouco de velocidade.",
    "diff_preload": "A pré-carga do diferencial decide quanto as rodas de trás rodam juntas. Mais: carro estável a acelerar mas vira pior; menos: vira melhor com o pé fora do acelerador.",
    "diff_faces": "Os discos de fricção decidem a força com que o diferencial trava as rodas de trás uma à outra quando aceleras.",
    "bias": "A repartição de travagem diz quanto trava a frente. Mais à frente: travagem estável mas a frente bloqueia; mais atrás: o carro roda a travar.",
    "abs": "O ABS evita bloquear as rodas. Número mais alto: entra mais cedo.",
    "tc": "O controlo de tração corta a potência quando as rodas de trás patinam. Número mais alto: corta mais cedo.",
    "ride_height": "A altura ao solo muda a aerodinâmica e o equilíbrio. Frente mais baixa: mais apoio à frente.",
    "fuel": "O combustível pesa. Para comparar tempos deve ficar sempre igual.",
    "gear_stack": "O escalonamento da caixa decide a velocidade máxima em cada mudança.",
    "damper": "Os amortecedores controlam a velocidade a que o carro se move nas molas. Menos amortecimento na compressão rápida: o carro passa melhor nos corretores.",
}


def para_que_serve(pid: str) -> str:
    for k in ("toe_front", "toe_r", "ride_height", "diff_preload", "diff_faces", "gear_stack"):
        if pid.startswith(k):
            return SERVE[k]
    for k in ("spring", "camber", "pressure"):
        if pid.startswith(k):
            return SERVE[k]
    if pid[:3] in ("lsc", "hsc", "lsr", "hsr"):
        return SERVE["damper"]
    return SERVE.get(pid, "")


def _item(tema, nome, p, proposto, porque, confianca, fonte, origem="", pids=None):
    atual = p.value.raw if p is not None and p.value else "?"
    return {"tema": tema, "nome": nome, "pids": pids or ([p.pid] if p is not None else []), "atual": atual,
            "serve": para_que_serve((pids or [p.pid if p is not None else ""])[0]),
            "proposto": proposto, "muda": proposto.replace(" ", "") != atual.replace(" ", ""),
            "porque": porque, "confianca": confianca, "fonte": fonte, "origem": origem}


def _medias(st) -> dict:
    validas = sorted(l.lap_time for l in st.laps if l.meta.get("valid", True))
    if not validas:
        return {"n": 0}
    top = validas[: max(3, len(validas) // 2)]
    return {"n": len(validas), "melhor": validas[0], "media_top": statistics.mean(top),
            "track_c": (st.cond or {}).get("track_c")}


def melhor_stint(stints):
    """O stint com a melhor média das voltas limpas mais rápidas (pelo menos 3 voltas limpas).
    Só entre os que se comparam com o mais recente: um carro mais leve ganhava sempre."""
    bons = [(s, _medias(s)) for s in stints or []]
    bons = [(s, m) for s, m in bons if m["n"] >= 3]
    bons = [(s, m) for s, m in bons if not objetivo.diferenca(s, bons[-1][0])]
    return min(bons, key=lambda x: x[1]["media_top"]) if bons else (None, None)


def _n(x, dec=None) -> str:
    """Número em texto à portuguesa (vírgula decimal)."""
    t = f"{x:g}" if dec is None else f"{x:.{dec}f}"
    return t.replace(".", ",")


def _lap(s):
    m, x = divmod(s, 60)
    return f"{int(m)}:{x:06.3f}".replace(".", ",")


# -- regras ------------------------------------------------------------------
def _asa(params, table, pf, ref, cond, base_params, out, estado):
    wing = params.get("wing")
    t = table.spec.get("targets", {})
    md, am = t.get("max_downforce", {}), t.get("aero_model", {})
    if not (wing and wing.value.is_number and md.get("wing")):
        return
    k = am.get("pct_frente_por_grau_asa")
    if pf and pf.get("desvio_equilibrio_pct") and k:
        desvio = pf["desvio_equilibrio_pct"]
        if (cond or {}).get("track_c", 0) >= 40:
            desvio -= 0.25  # com calor o manual pede mais apoio: fica um pouco mais perto do máximo
        graus = desvio / abs(k)
        alvo = md["wing"] - graus
        # alinha com a grelha que o jogo já mostrou (p.ex. .5): o valor tem de existir
        vistos = _vistos(table, wing) or [wing.value.num]
        frac = vistos[0] % 1.0
        alvo = math.floor(alvo - frac + 0.5) + frac
        proposto, origem = _valor_para(table, wing, alvo)
        estado["asa_alvo"] = alvo
        shift_atual = (md["wing"] - wing.value.num) * abs(k)
        shift_novo = (md["wing"] - alvo) * abs(k)
        porque = (f"{pf['nome']} não pede o apoio todo, mas a traseira tem de aguentar as curvas rápidas ({pf['rapidas']}). "
                  f"Com {_n(alvo)}° passas ~{_n(shift_novo, 1)}% do apoio para a frente em relação à asa máxima ({_n(md['wing'])}°): "
                  "o carro roda melhor e ganha velocidade de ponta sem a traseira ficar leve.")
        if wing.value.num < alvo - 0.25:
            porque += (f" Com {wing.value.raw} eram ~{_n(shift_atual, 1)}% para a frente: é por isso que a traseira fugia nas curvas rápidas.")
        elif wing.value.num > alvo + 0.25:
            porque += f" Com {wing.value.raw} o carro estava preso à traseira e lento nas retas."
        if (cond or {}).get("track_c", 0) >= 40:
            porque += " Com a pista quente fica um pouco mais de asa (o manual diz que o calor pede mais apoio)."
        conf = "média"
        out.append(_item("Aerodinâmica", "Asa traseira", wing, proposto, porque, conf,
                         am.get("src", "") + " " + t.get("downforce_src", ""), origem))
    else:
        out.append(_item("Aerodinâmica", "Asa traseira", wing, wing.value.raw, "Não tenho dados que cheguem deste carro ou desta pista para mudar a asa: fica a tua.", "baixa", ""))


ASA_PASSO = 2.0  # graus de cada vez: 4 de uma vez soltou a traseira em pista (Monza, 20/12/2026)
NIVEL_EN = {"alto": "high", "médio": "medium", "baixo": "low"}


def _asas_do_jogo(table) -> dict:
    """{nível: asa} dos setups oficiais do iRacing já carregados na garagem com este carro, em qualquer pista."""
    import re

    from .biblioteca import carrega

    out = {}
    if getattr(table, "path", None) is None:
        return out
    for e in carrega(Path(table.path).parent.parent.parent, table.spec["id"]):
        nome, w = (e.get("nome") or "").lower(), e["params"].get("wing")
        if w is None or not w.value.is_number or "wet" in nome:
            continue
        for pt, en in NIVEL_EN.items():
            if re.search(rf"{en}[ _-]?(downforce|df)", nome):
                out.setdefault(pt, []).append(w.value.num)
    return {k: statistics.median(v) for k, v in out.items()}


def asa_manual(params, table, track: str, diag=None, stints=None) -> dict | None:
    """A asa de partida pelo nível de apoio que o manual dá à pista: {"apoio", "delta", "porque", "falta"}.

    O manual só diz o nível; os graus são os dos setups do próprio jogo para esse nível. As voltas do piloto
    mandam mais: não se tira asa com a traseira leve, nem se volta a uma asa já testada e pior."""
    from .alturas import _ja_testado, _nas_rapidas, plataforma
    from .params import to_raw_dict

    wing = params.get("wing")
    pm = perfil_manual(track, table.spec.get("class") or "GT3")
    if pm is None or wing is None or wing.value is None or not wing.value.is_number:
        return None
    if (perfil(track) or {}).get("desvio_equilibrio_pct") and table.spec.get("targets", {}).get("aero_model", {}).get("pct_frente_por_grau_asa"):
        return None  # asa já acertada em pista com este carro
    niveis = pm["apoio"].split("/")
    asas = _asas_do_jogo(table)
    out = {"apoio": pm["apoio"], "nome": pm["nome"], "delta": 0.0, "porque": "", "falta": [n for n in niveis if n not in asas]}
    if out["falta"]:
        return out
    lo, hi = min(asas[n] for n in niveis), max(asas[n] for n in niveis)
    w = wing.value.num
    d = lo - w if w < lo else hi - w if w > hi else 0.0
    d = max(-ASA_PASSO, min(ASA_PASSO, d))
    if abs(d) < 0.25:
        return out
    if diag is not None and _nas_rapidas(diag)[0] in (("solta", "leve") if d < 0 else ("frente",)):
        return out
    pl = plataforma(to_raw_dict(params))
    if pl and _ja_testado(stints, pl[0] + d, pl[1], pl[2], *pl):
        return out
    faixa = f"{_n(lo)}°" if hi - lo < 1e-9 else f"{_n(lo)} a {_n(hi)}°"
    out["delta"] = d
    out["porque"] = (f"O manual do iRacing dá {pm['nome']} como pista de apoio {pm['apoio']}, e os setups do jogo para esse apoio usam {faixa}."
                     + (" Vai por passos de 2 graus, para o carro não mudar demais de uma vez." if abs(d) >= ASA_PASSO and not lo <= w + d <= hi else "")
                     + " Depois as tuas voltas dizem se fica.")
    return out


def com_manual(cj: dict, m: dict | None, perde: bool = False) -> dict:
    """A decisão medida nas voltas, com a asa do manual quando a telemetria não pede nada."""
    if not m or not m["delta"] or cj["estado"] not in ("fica", "por_medir") or (perde and m["delta"] > 0):
        return cj
    return {**cj, "estado": "muda", "titulo": "Menos asa, como a pista pede" if m["delta"] < 0 else "Mais asa, como a pista pede",
            "porque": m["porque"], "asa": m["delta"], "frente": 0.0, "tras": 0.0}


def _traseira_solta(last) -> str:
    """Prova na telemetria de que a traseira foge (sobreviragem do carro, não da condução), ou ''."""
    d = getattr(last, "diag", None)
    if d is None:
        return ""
    if getattr(d, "fugas", None):
        return f"a traseira fugiu {len(d.fugas)} vez(es) no último stint"
    os_ = [x for x in d.symptoms if x.kind == "OS" and x.driver_share < 0.5]
    return f"{os_[0].label.lower()} ({d.onde(os_[0].corners)})" if os_ else ""


TESTE_MAX = 2  # até 2 parâmetros mudados desde as últimas voltas: é um teste teu; mais do que isso, é outro setup


NAO_E_TESTE = ("ride_height", "fuel", "corner_weight", "cross_weight")  # mudam sozinhos com outros cliques ou com o combustível
VOLTA_ATRAS = ("piorou", "igual no tempo, pior no comportamento")  # só isto manda desfazer uma mudança


def _raw(ps, pid):
    p = (ps or {}).get(pid)
    return p.value.raw if p is not None and p.value is not None else None


def _grupo(pid: str) -> str:
    """Esquerda e direita do mesmo eixo contam como um só ajuste (cambagem da frente = 1 mudança)."""
    for a, b in (("_lf", "_f"), ("_rf", "_f"), ("_lr", "_r"), ("_rr", "_r")):
        if pid.endswith(a):
            return pid[: -len(a)] + b
    return pid


def _diferentes(a, b, pids) -> dict:
    """pid -> valor em a, para os pids ajustáveis que mudaram entre a e b."""
    out = {}
    for pid in pids:
        pa = (b or {}).get(pid)
        if pa is None or not getattr(pa, "adjustable", False):
            continue  # temperaturas, pressões a quente, desgaste, alturas medidas: não são cliques
        va, vb = _raw(a, pid), _raw(b, pid)
        if va is not None and vb is not None and va.replace(" ", "") != vb.replace(" ", "") and not pid.startswith(NAO_E_TESTE):
            out[pid] = va
    return out


def _em_teste(params, stints, pids=None) -> dict:
    """O que está a ser testado e ainda não tem resposta das voltas: pid -> valor de antes.

    Dois casos, em qualquer peça e em qualquer carro:
    1. mudaste na garagem depois das últimas voltas e ainda não há voltas com isso;
    2. as últimas voltas já foram com a mudança, mas a comparação com as de antes ainda não decide
       (o mesmo critério da app para qualquer mudança: advisor.evaluate, sem número fixo de voltas).
    Enquanto for assim, a folha não manda voltar ao melhor stint (Watkins Glen, 21/12/2026: pedia a barra em 3 outra vez;
    22/12/2026: com 3 voltas em 5 e o veredicto inconclusivo, pedia 4 enquanto o motor pedia mais rígida).
    Só "piorou" ou "pior no comportamento" desfazem. Mais de TESTE_MAX ajustes juntos é outro setup, não um teste."""
    if not stints:
        return {}
    pids = list(pids) if pids is not None else list(params)
    ultimo = stints[-1].params
    novo = _diferentes(ultimo, params, pids)  # caso 1
    if novo:
        conduzido = {(pid, _raw(s.params, pid)) for s in stints for pid in novo if _medias(s)["n"] >= 3}
        if len({_grupo(p) for p in novo}) > TESTE_MAX:
            return {}
        return {pid: v for pid, v in novo.items() if (pid, _raw(params, pid)) not in conduzido}
    if len(stints) < 2:
        return {}
    antes = stints[-2]
    feito = _diferentes(antes.params, ultimo, pids)  # caso 2
    if not feito or len({_grupo(p) for p in feito}) > TESTE_MAX:
        return {}
    from .advisor import evaluate

    ev = evaluate({"params": antes.params, "laps": antes.laps, "diag": getattr(antes, "diag", None)},
                  {"params": ultimo.params if hasattr(ultimo, "params") else ultimo, "laps": stints[-1].laps,
                   "diag": getattr(stints[-1], "diag", None)})
    if ev["verdict"] in VOLTA_ATRAS or ev["verdict"] == "melhorou":
        return {}  # já há resposta: manda o melhor stint (que é este, se melhorou)
    return feito


def _segura_testes(folha, params, stints) -> None:
    """Em todas as peças da folha: o que está em teste fica como está na garagem."""
    teste = _em_teste(params, stints)
    if not teste:
        return
    for it in folha:
        ps = [pid for pid in it.get("pids", []) if pid in teste]
        if not ps or it.get("por_testar"):
            continue
        if it["muda"]:
            it["proposto"] = it["atual"]
            it["muda"] = False
        antes = teste[ps[0]]
        it["porque"] = (f"Mudaste de {antes} para {it['atual']} e as voltas ainda não mostram se resultou. Fica assim: conduz à vontade "
                        "e a app diz-te assim que houver resposta. Só manda voltar atrás se as voltas o mostrarem.")
        it["confianca"], it["fonte"], it["origem"] = "alta", "As tuas voltas", "visto"
        it["por_testar"] = {"de": antes, "para": it["atual"]}


def _mecanica(params, table, base, med, estado, out, last=None, stints=None):
    """Barras, molas, diferencial, travões e eletrónica: o teu melhor stint, com a barra traseira corrigida pela asa."""
    nomes = {"arb_f": ("Suspensão", "Barra estabilizadora (frente)"), "arb_r": ("Suspensão", "Barra estabilizadora (trás)"),
             "spring_lf": ("Suspensão", "Molas (frente)"), "spring_lr": ("Suspensão", "Molas (trás)"),
             "diff_preload": ("Caixa e diferencial", "Pré-carga do diferencial"), "diff_faces": ("Caixa e diferencial", "Discos de fricção"),
             "bias": ("Travões e eletrónica", "Repartição de travagem"), "abs": ("Travões e eletrónica", "ABS"),
             "tc": ("Travões e eletrónica", "Controlo de tração"), "pads": ("Travões e eletrónica", "Pastilhas"),
             "pedal_ratio": ("Travões e eletrónica", "Relação do pedal")}
    stint_txt = (f"teu melhor stint ({_lap(med['melhor'])}, média das mais rápidas {_lap(med['media_top'])}, {med['n']} voltas limpas)"
                 if med else "")
    teste = _em_teste(params, stints, list(nomes))
    for pid, (tema, nome) in nomes.items():
        p = params.get(pid)
        if p is None or p.value is None:
            continue
        pids = [pid, pid.replace("_lf", "_rf").replace("_lr", "_rr")] if pid.startswith("spring") else [pid]
        if pid in teste:
            antes = teste[pid]
            it = _item(tema, nome, p, p.value.raw,
                       f"Mudaste de {antes} para {p.value.raw} e as voltas ainda não mostram se resultou. Fica assim: conduz à vontade e a app diz-te "
                       "assim que houver resposta. Só manda voltar atrás se as voltas o mostrarem.", "alta", "As tuas voltas", "visto", pids)
            it["por_testar"] = {"de": antes, "para": p.value.raw}
            out.append(it)
            continue
        bp = (base or {}).get(pid)
        alvo = bp.value.raw if bp is not None and bp.value else p.value.raw
        porque, conf, fonte = "", "média", ""
        if bp is not None and bp.value and bp.value.raw != p.value.raw:
            porque = f"É o valor do {stint_txt}."
            conf = "alta"
            fonte = "As tuas voltas"
        elif bp is not None:
            porque = "Igual ao teu melhor stint." if stint_txt else "Fica como está."
            conf = "alta" if stint_txt else "baixa"
            fonte = "As tuas voltas" if stint_txt else ""
        else:
            porque = "Fica como está: ainda não há voltas tuas para comparar."
            conf = "baixa"
        # Barra traseira: se a asa baixa em relação ao melhor stint, o apoio vai para a frente; a traseira precisa de ajuda.
        if pid == "arb_r" and bp is not None and bp.value.is_number and estado.get("asa_alvo") is not None:
            wb = (base or {}).get("wing")
            prova = _traseira_solta(last)
            if not prova and wb is not None and wb.value.is_number and estado["asa_alvo"] < wb.value.num - 0.75:
                porque = (porque + " Com menos asa a traseira pode ficar mais solta, mas as tuas voltas ainda não o mostram: "
                          "a barra só muda se a telemetria o pedir.").strip()
            if prova and wb is not None and wb.value.is_number and estado["asa_alvo"] < wb.value.num - 0.75:
                pb = _com_valor(p, bp.value.raw)
                n = _cliques(table, "arb_r", "softer")
                tgt, note = table.target(pb, n) if n else (None, "")
                if tgt is not None:
                    alvo = tgt.raw
                    porque = (f"No teu melhor stint estava em {bp.value.raw} com asa {wb.value.raw}. Com menos asa o apoio passa para a frente "
                              f"e a telemetria confirma: {prova}. Por isso a barra traseira fica 1 clique mais macia.")
                    conf = "média"
                    fonte = "Manual p. 18 (barra traseira mais rígida = mais sobreviragem) e as tuas voltas"
        if pid == "spring_lr" and bp is not None and bp.value.raw != p.value.raw:
            porque += " Com a mola mais rígida a traseira perde aderência mecânica nos corretores e nas curvas lentas."
            fonte = "As tuas voltas; manual p. 16 (molas mais rígidas = menos aderência mecânica)"
        if pid in ("abs", "tc"):
            sp = table.spec.get("params", {}).get(pid, {})
            if p.value.is_number and "dry" in sp and not (sp["dry"][0] <= parse_value(alvo).num <= sp["dry"][1]):
                porque += f" Em seco o manual recomenda {sp['dry'][0]} a {sp['dry'][1]}."
        out.append(_item(tema, nome, p, alvo, porque, conf, fonte, "visto", pids))


def _mudou_depois(params, medido, pre) -> bool:
    """As temperaturas do setup são do último stint; se já mexeste nestes valores depois disso, estão desatualizadas."""
    if not medido:
        return False
    return any(medido.get(k) is not None and p.value is not None and medido[k].value is not None and medido[k].value.raw != p.value.raw
               for k, p in params.items() if k.startswith(pre))


VOLTAS_TEMPERATURAS = 5  # o jogo mede as temperaturas ao entrar nas boxes: com menos voltas seguidas o pneu ainda não estabilizou.
# É uma defesa contra leituras de pneu frio, não um pedido ao piloto: a cambagem fica como está até haver uma leitura boa.


def _seguidas_ate_as_boxes(laps) -> int:
    """Voltas seguidas da última saída, que é a que aqueceu os pneus que o jogo mediu."""
    ls = [l for l in laps if l.meta.get("motivo") != "boxes"]
    ls.sort(key=lambda l: (l.meta.get("recorded_at", ""), l.meta.get("lap_index", 0)))
    return ls[-1].meta.get("volta_stint", len(ls)) if ls else 0



def _cambagem(params, table, out, medido=None, voltas=None):
    from .advisor import tyre_report

    ty = tyre_report(params, table)
    poucas = voltas is not None and voltas < VOLTAS_TEMPERATURAS
    if poucas:
        ty = {"available": False}
    if _mudou_depois(params, medido, "camber_"):
        ty = {"available": False}
        estava = " / ".join(dict.fromkeys(medido[k].value.raw for k in ("camber_lf", "camber_lr") if medido.get(k) is not None))
    for eixo, cs, nome in (("f", ("lf", "rf"), "dianteira"), ("r", ("lr", "rr"), "traseira")):
        ps = [params.get(f"camber_{c}") for c in cs]
        if not all(p is not None and p.value.is_number for p in ps):
            continue
        rows = [r for r in ty.get("rows", []) if r["c"] in cs] if ty.get("available") else []
        media = sum(p.value.num for p in ps) / 2
        if len(rows) == 2:
            spread = sum(r["spread"] for r in rows) / 2
            if spread > 10:
                k = max(1, min(6, round((spread - 6) / 3)))
                alvo = media + 0.1 * k
                porque = (f"No último stint o interior dos pneus {'da frente' if eixo == 'f' else 'de trás'} ficou {spread:.0f} °C mais quente do que o exterior "
                          "(o ideal é 0 a 10 °C): a roda está inclinada demais e só trabalha a borda de dentro, sobretudo a travar e a acelerar em reta.")
                conf = "alta" if spread > 13 else "média"
            elif spread < 0:
                alvo = media - 0.2
                porque = "O exterior dos pneus ficou mais quente do que o interior: falta cambagem negativa."
                conf = "média"
            else:
                alvo = media
                porque = f"Temperaturas boas (interior {spread:.0f} °C mais quente do que o exterior)."
                conf = "alta"
        elif poucas:
            alvo = media
            porque = ("Na última ida às boxes os pneus ainda não tinham estabilizado, por isso as temperaturas não servem. "
                      "Fica assim até a app ter uma leitura boa.")
            conf = "alta"
        elif medido and _mudou_depois(params, medido, "camber_"):
            alvo = media
            porque = (f"Já mudaste a cambagem depois das últimas voltas (estava em {estava}). Fica assim: "
                      "a app só volta a mexer depois de ler as temperaturas das próximas voltas.")
            conf = "alta"
        else:
            alvo = media
            porque = "Sem temperaturas do último stint: fica como está."
            conf = "baixa"
        alvo = round(alvo, 1)
        valores = [_valor_para(table, p, alvo) for p in ps]
        prop = valores[0][0]
        iguais = prop if all(v[0] == prop for v in valores) else " / ".join(v[0] for v in valores)
        it = _item("Pneus e geometria", f"Cambagem {nome}", ps[0], iguais, porque + " Os dois lados ficam iguais.", conf,
                   "Leitura das temperaturas (manual p. 12)", valores[0][1], [p.pid for p in ps])
        it["atual"] = " / ".join(p.value.raw for p in ps) if ps[0].value.raw != ps[1].value.raw else ps[0].value.raw
        it["muda"] = any(p.value.raw != v[0] for p, v in zip(ps, valores))
        out.append(it)


def _pressoes(params, table, ref, cond, out, exemplos=None):
    """Em seco a pressão a frio fica no mínimo do jogo. A pressão a quente de referência é só informação:
    as fontes não concordam no valor certo (150 a 184 kPa), e todas põem a pressão a frio no mínimo."""
    cs = ("lf", "rf", "lr", "rr")
    ps = [params.get(f"pressure_{c}") for c in cs]
    if not all(p is not None and p.value.is_number for p in ps):
        return
    quentes = {c: params.get(f"hot_pressure_{c}") for c in cs}
    alvo = (ref or {}).get("pressoes_quente_kpa")
    atual = ps[0].value.raw if len({p.value.raw for p in ps}) == 1 else " / ".join(p.value.raw for p in ps)
    pids = [p.pid for p in ps]
    medido = all(q is not None and q.value.is_number and q.value.unit == "kpa" for q in quentes.values()) \
        and any(abs(quentes[c].value.num - p.value.num) > 0.5 for c, p in zip(cs, ps))
    info = ""
    if medido:
        info = " A quente chegaste a " + ", ".join(f"{c.upper()} {quentes[c].value.num:.0f}" for c in cs) + " kPa"
        if alvo and all(c in alvo for c in cs):
            info += "; um piloto rápido andou em " + ", ".join(f"{c.upper()} {alvo[c]}" for c in cs) + " kPa (só para comparar)"
        info += "."
    sp = table.spec.get("params", {}).get("pressure_lf", {})
    lo, _ = table.limites(ps[0])
    # Só se mexe com prova: os setups de referência desta pista usam o mínimo, ou (sem exemplos) a regra do ficheiro do carro.
    from .biblioteca import intervalo

    iv = intervalo(exemplos or [], ps[0].pid, ps[0].value.unit) if exemplos else None
    if iv is not None and lo is not None and iv["max"] > lo + 1e-9:
        out.append({**_item("Pneus e geometria", "Pressão a frio (as 4)", ps[0], ps[0].value.raw,
                            "Fica como está: os setups de referência desta pista não estão todos no mínimo." + info,
                            "média", "Setups de referência", "visto", pids), "atual": atual})
        return
    if (cond or {}).get("wet") or lo is None or not sp.get("seco_no_minimo") or iv is None:
        falta = "" if iv is not None or (cond or {}).get("wet") else " Ainda não há setups de referência desta pista para confirmar se a pressão deve ir ao mínimo."
        out.append({**_item("Pneus e geometria", "Pressão a frio (as 4)", ps[0], ps[0].value.raw,
                            "Fica como está." + falta + info, "baixa", "", "visto", pids), "atual": atual})
        return
    prop, origem = _valor_para(table, ps[0], lo)
    it = _item("Pneus e geometria", "Pressão a frio (as 4)", ps[0], prop,
               f"Os {iv['n']} setups de referência desta pista usam o mínimo que o jogo aceita ({lo:g} kPa)." + info,
               "alta", sp.get("src", ""), origem, pids)
    it["atual"] = atual
    it["muda"] = any(p.value.num > lo + 1e-9 for p in ps)
    out.append(it)


def _aero_medida(params, table, cj, out):
    """Asa e alturas pelo que a telemetria mostrou (alturas.conjunto): as três linhas saem da mesma decisão."""
    conf = {"muda": "média", "fica": "alta", "por_medir": "baixa"}[cj["estado"]]
    if cj.get("falta"):
        conf = "baixa"
    porque = " ".join([*cj["viu"], cj["porque"]])
    wing = params["wing"]
    alvo, origem = _valor_para(table, wing, wing.value.num + cj["asa"]) if cj["asa"] else (wing.value.raw, "visto")
    fonte = "As tuas voltas (.ibt); " + table.spec.get("targets", {}).get("wing_equivalence", {}).get("src", "")
    out.append(_item("Aerodinâmica", "Asa traseira", wing, alvo, porque, conf, fonte, origem))
    for nome, d, cs in (("Altura ao solo (frente)", cj["frente"], ("lf", "rf")), ("Altura ao solo (trás)", cj["tras"], ("lr", "rr"))):
        ps = [params[f"ride_height_{c}"] for c in cs]
        k = ps[0].value.base()[0] / ps[0].value.num  # o piloto pode ter a garagem em polegadas
        vs = [_valor_para(table, p, p.value.num + d / k) if d else (p.value.raw, "visto") for p in ps]
        txt = cj["porque"] + " Muda os dois lados por igual e deixa esta mudança para o fim: a asa e as molas mexem nas alturas." if d else "Fica como está."
        it = _item("Aerodinâmica", nome, ps[0], " / ".join(dict.fromkeys(v[0] for v in vs)), txt, conf, fonte, vs[0][1], [p.pid for p in ps])
        it["atual"] = " / ".join(dict.fromkeys(p.value.raw for p in ps))
        it["muda"] = bool(d)
        out.append(it)


def _fica(params, out, alturas=True, amort=None):
    """O que fica como está, e porquê (para o piloto saber que foi visto)."""
    fixos = [
        ("toe_front_f", "Pneus e geometria", "Convergência dianteira", "Ajuda a curvar nas chicanes lentas. Menos negativa só se quiseres +1 km/h na reta.", "média", "Manual p. 14"),
        ("toe_lr", "Pneus e geometria", "Convergência traseira", "Segura a traseira nas travagens e nas curvas rápidas. Mexer aqui é a última coisa.", "média", "Manual p. 18"),
    ]
    if alturas:
        porque = "Ainda não há medições em pista com este setup que mostrem motivo para mexer."
        fixos += [("ride_height_lf", "Aerodinâmica", "Altura ao solo (frente)", porque, "baixa", ""),
                  ("ride_height_lr", "Aerodinâmica", "Altura ao solo (trás)", porque, "baixa", "")]
    for pid, tema, nome, porque, conf, fonte in fixos:
        p = params.get(pid)
        if p is not None and p.value:
            out.append(_item(tema, nome, p, p.value.raw, porque, conf, fonte, "visto"))
    damp = [params.get(x) for x in ("lsc_f", "hsc_f", "lsr_f", "hsr_f", "lsc_r", "hsc_r", "lsr_r", "hsr_r")]
    if all(d is not None and d.value for d in damp):
        f = " ".join(d.value.raw.split()[0] for d in damp[:4])
        r = " ".join(d.value.raw.split()[0] for d in damp[4:])
        it = _item("Suspensão", "Amortecedores (LSC HSC LSR HSR)", damp[0], "iguais",
                   _porque_amort(amort), "média" if (amort or {}).get("linhas") else "baixa", "Manual p. 20", "visto", [d.pid for d in damp])
        it["atual"] = f"frente {f} · trás {r}"
        it["proposto"] = it["atual"]
        it["muda"] = False
        out.append(it)


def _porque_amort(am: dict | None) -> str:
    if am and am["mudar"]:
        return f"{am['titulo']}. {am['porque']} Não mudes já: faz esta folha primeiro e, se continuar, vê o ecrã Afinar."
    if am and am["linhas"]:
        return f"{am['titulo']}. {am['porque']}"
    return "Ficam: ainda não os medi com este setup."


def _caixa(params, table, last, ref, out):
    gs = params.get("gear_stack")
    if gs is None:
        return
    sp = getattr(getattr(last, "diag", None), "speed", None) or {}
    red = table.spec.get("redline_rpm")
    vmax, rpm = sp.get("vmax_kmh"), sp.get("top_gear_max_rpm")
    if vmax and rpm and red and rpm > 1000:
        teto = vmax * red / rpm
        alvo_v = max(vmax, (ref or {}).get("vmax_kmh", 0)) + 6  # + aspiração
        if teto >= alvo_v:
            out.append(_item("Caixa e diferencial", "Escalonamento da caixa", gs, gs.value.raw,
                             f"Chegaste a {vmax:.0f} km/h a {rpm:.0f} rpm na última mudança: o limitador ({red} rpm) só chega aos ~{teto:.0f} km/h. "
                             f"Mesmo com menos asa e aspiração (~{alvo_v:.0f} km/h) não bates no limitador.",
                             "alta", "As tuas voltas; manual p. 19", "visto"))
            return
        tgt, note = table.target(gs, +1)
        if tgt is not None:
            out.append(_item("Caixa e diferencial", "Escalonamento da caixa", gs, tgt.text or tgt.raw,
                             f"A {vmax:.0f} km/h já estás a {rpm:.0f} rpm: com menos asa e aspiração bates no limitador (~{teto:.0f} km/h). "
                             "A caixa seguinte é mais longa.", "média", "Manual p. 19", note))
            return
    out.append(_item("Caixa e diferencial", "Escalonamento da caixa", gs, gs.value.raw,
                     "Sem voltas para medir as rotações: fica. A app avisa se bateres no limitador.", "baixa", "Manual p. 19", "visto"))


def _combustivel(params, stints, out, molhado=False):
    f = params.get("fuel")
    if f is None or not f.value.is_number:
        return
    c, _, _ = objetivo.consumo(stints, molhado)
    if c:
        porque = (f"Gastas {_n(c, 2)} L por volta: {f.value.raw} dá ~{int(f.value.base()[0] // c)} voltas. "
                  "Para os testes fica sempre igual, para os tempos serem comparáveis. O da corrida está no topo desta folha, quando a app sabe para que é o setup.")
        conf = "alta"
    else:
        porque = "Para os testes fica sempre igual, para os tempos serem comparáveis."
        conf = "média"
    out.append(_item("Combustível", "Combustível", f, f.value.raw, porque, conf, "As tuas voltas", "visto"))


ALVO = "alvo.json"  # plano escolhido com o piloto: manda sobre a folha calculada até ser apagado


def _com_plano(s, alvo) -> bool:
    return all(s.params.get(pid) is not None and s.params[pid].value is not None
               and s.params[pid].value.raw.replace(" ", "") == v.replace(" ", "") for pid, v in alvo["valores"].items())


def cumprido(alvo: dict, stints) -> bool:
    """O plano já tem resposta: as voltas com ele, comparadas com as de antes, já dizem se resultou ou não
    (o mesmo critério da app para qualquer mudança, sem número fixo de voltas). A partir daí manda a telemetria."""
    from .advisor import evaluate

    stints = list(stints or [])
    for i, s in enumerate(stints):
        if i == 0 or not _com_plano(s, alvo) or _com_plano(stints[i - 1], alvo):
            continue
        a, b = stints[i - 1], s
        ev = evaluate({"params": a.params, "laps": a.laps, "diag": getattr(a, "diag", None)},
                      {"params": b.params, "laps": b.laps, "diag": getattr(b, "diag", None)})
        if ev["verdict"] != "inconclusivo":
            return True
    return False


def feitas_alvo(alvo: dict, stints) -> int:
    """Voltas limpas já feitas com o plano no último stint (sem as de aquecimento)."""
    if not stints:
        return 0
    s, aquece = stints[-1], alvo.get("aquecimento", 0)
    if not _com_plano(s, alvo):
        return 0
    return sum(1 for l in s.laps if l.meta.get("valid", True) and not l.meta.get("motivo") and l.meta.get("volta_stint", aquece + 1) > aquece)


def ler_alvo(table, track: str, stints=None, tipo: str = "") -> dict | None:
    """O plano deste carro (setup/<carro>/alvo.json), se for para esta pista e este tipo de setup e ainda não tiver
    sido conduzido. O ficheiro tem um plano ou uma lista deles; um plano sem "tipo" é de corrida (são anteriores aos tipos)."""
    import json
    from pathlib import Path

    try:
        a = json.loads((Path(table.path).parent / ALVO).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    serve = lambda p: (isinstance(p, dict) and p.get("pista") and p["pista"].lower() in (track or "").lower() and p.get("valores")  # noqa: E731
                       and (not tipo or tipo == p.get("tipo", "corrida")))  # sem tipo escolhido ainda, o plano vale na mesma
    return next((p for p in (a if isinstance(a, list) else [a]) if serve(p) and not cumprido(p, stints)), None)


def aplica_alvo(folha: list, params: dict, alvo: dict) -> None:
    """Põe os valores do plano na folha: cada linha passa a dizer o que mudar do setup que está no carro para o plano."""
    v, pq = alvo["valores"], alvo.get("porque", {})
    usados = set()

    def igual(pid):
        p = params.get(pid)
        return p is not None and p.value is not None and p.value.raw.replace(" ", "") == v[pid].replace(" ", "")

    for it in folha:
        ps = it["pids"]
        if not ps or not all(pid in v for pid in ps):
            continue
        props = [v[pid] for pid in ps]
        it["proposto"] = props[0] if len(set(props)) == 1 else " / ".join(props)
        it["muda"] = not all(igual(pid) for pid in ps)
        it["porque"] = next((pq[pid] for pid in ps if pid in pq), alvo.get("porque_geral", "Valor do plano."))
        it["confianca"] = alvo.get("confianca", {}).get(ps[0], it["confianca"])
        it["fonte"], it["origem"] = alvo.get("fonte", "Plano escolhido"), "visto"
        av = next((alvo["aviso"][pid] for pid in ps if pid in alvo.get("aviso", {})), "")
        if av:
            it["aviso"] = av
        if it.get("por_testar"):
            it.pop("por_testar", None)
        usados.update(ps)
    for pid, val in v.items():
        p = params.get(pid)
        if pid in usados or p is None or p.value is None or igual(pid):
            continue
        folha.append(_item("Suspensão", p.name, p, val, pq.get(pid, alvo.get("porque_geral", "Valor do plano.")),
                           alvo.get("confianca", {}).get(pid, "média"), alvo.get("fonte", "Plano escolhido"), "visto"))


def afinacao(params: dict, folha: list, table, pf: dict | None, amort: dict | None = None) -> list[dict]:
    """Grupos de mudanças para o stint seguinte, pelo que o carro fizer. Valores calculados a partir da folha."""
    nova = dict(params)
    for it in folha:
        for pid in it["pids"]:
            p = params.get(pid)
            if p is not None and it["muda"] and it["proposto"] and "/" not in it["proposto"]:
                nova[pid] = _com_valor(p, it["proposto"])
    pf = pf or {}

    def passo(pid, n, nome=None, efeito=""):
        p = nova.get(pid)
        if p is not None and p.value is not None and n is None and efeito:
            # o manual não diz para que lado: fica o efeito que se procura, sem inventar cliques
            return {"pid": pid, "nome": nome or p.name, "de": p.value.raw, "para": efeito, "nota": "sentido por confirmar"}
        if p is None or p.value is None or not n:
            return None
        tgt, note = table.target(p, n)
        if tgt is None and p.base == "wing" and p.value.is_number:
            alvo = p.value.num + n * 1.0
            return {"pid": pid, "nome": nome or p.name, "de": p.value.raw, "para": f"{alvo:.1f}°", "nota": "grelha de 1° como os valores que o jogo já mostrou"}
        if tgt is None:
            return None
        return {"pid": pid, "nome": nome or p.name, "de": p.value.raw, "para": tgt.raw if tgt.is_number else (tgt.text or tgt.raw), "nota": note}

    grupos = [
        _foge_rapidas(nova, table, pf, passo),
        {"se": f"Sai de frente a meio das curvas ({pf.get('medias', 'curvas médias')})",
         "faz": [passo("arb_r", _cliques(table, "arb_r", "stiffer"), "Barra traseira (mais rígida)", "mais rígida"), passo("diff_preload", -1, "Pré-carga do diferencial")],
         "porque": "Barra traseira mais rígida faz a traseira rodar; menos pré-carga tira subviragem com o pé fora do acelerador (manual p. 19)."},
        {"se": "A traseira escorrega ao acelerar à saída das chicanes",
         "faz": [passo("tc", +1, "Controlo de tração"), passo("diff_preload", -1, "Pré-carga do diferencial")],
         "porque": "Mais TC corta a patinagem; menos pré-carga suaviza a passagem para o acelerador (manual p. 15 e 19)."},
    ]
    # amortecedores medidos: só a mudança com prova; por medir, fica a da teoria nas pistas de corretores altos
    if amort and amort["linhas"]:
        if amort["mudar"]:
            grupos.append({"se": "O carro salta ou perde-se nos corretores" if amort["situacao"] == "corretores" else "A traseira foge a travar",
                           "faz": amort["mudar"], "medido": True, "porque": f"{amort['titulo']}. {amort['porque']}"})
    elif pf.get("corretores") == "altos":
        grupos.append({"se": f"O carro salta ou perde a frente nos corretores ({pf.get('lentas', 'chicanes')})",
                       "faz": [passo(x, 3 * k if (k := _cliques(table, x, "undamping")) else None, f"Compressão rápida ({lado})", "menos amortecimento")
                               for x, lado in (("hsc_f", "frente"), ("hsc_r", "trás"))],
                       "porque": "Menos amortecimento de compressão rápida deixa a roda subir o corretor sem levantar o carro (manual p. 20). A app ainda não mediu os teus amortecedores: experimenta e compara."})
    for g in grupos:
        g["faz"] = [x for x in g["faz"] if x]
    return [g for g in grupos if g["faz"]]


def _foge_rapidas(nova: dict, table, pf: dict, passo) -> dict:
    """Traseira a fugir nas curvas rápidas: é falta de apoio atrás, e acima de ~170 km/h a barra quase não conta.

    Primeiro asa +1; se a asa já estiver no máximo, a traseira mais baixa que equivalha
    a asa +1 neste carro. Sem saber essa equivalência ou a altura mínima, não se sugere altura."""
    se = f"A traseira foge nas curvas rápidas ({pf.get('rapidas', 'curvas rápidas')})"
    wing = nova.get("wing")
    md = table.spec.get("targets", {}).get("max_downforce", {}).get("wing")
    if wing is not None and wing.value.is_number and (md is None or wing.value.num + 1 <= md + 1e-9):
        return {"se": se, "faz": [passo("wing", +1, "Asa")],
                "porque": "É falta de apoio atrás: mais asa põe apoio na traseira. A barra traseira não ajuda aqui, "
                          "porque a esta velocidade quem segura o carro é a aerodinâmica."}
    if wing is None:
        # carro sem asa: prende-se a traseira com a barra
        return {"se": se, "faz": [passo("arb_r", _cliques(table, "arb_r", "softer"), "Barra traseira (mais macia)", "mais macia")],
                "porque": "Este carro não tem asa para prender a traseira: uma barra mais macia atrás dá mais aderência às rodas de trás."}
    from .table import _mm, clicks_for_amount, equivalencia

    faz, eq = [], equivalencia(table.spec)
    if eq is None:
        return {"se": se, "faz": [], "porque": ""}
    mm = abs(eq[1])
    for pid in ("ride_height_lr", "ride_height_rr"):
        p = nova.get(pid)
        if p is None or not p.value.is_number or table.limites(p)[0] is None:
            continue
        n, _ = clicks_for_amount(table, p, -mm)
        if n is None:
            faz.append({"pid": pid, "nome": p.name, "de": p.value.raw, "para": f"{_mm(mm)} mm mais baixa", "nota": "passo por confirmar"})
            continue
        tgt, note = table.target(p, n)
        if tgt is not None:
            faz.append({"pid": pid, "nome": p.name, "de": p.value.raw, "para": tgt.raw, "nota": note})
    return {"se": se, "faz": faz,
            "porque": f"A asa já está no máximo: baixar a traseira {_mm(mm)} mm põe o equilíbrio aerodinâmico mais atrás, como asa +1."}


def _com_exemplos(folha: list, params: dict, exemplos: list) -> None:
    """Junta a cada linha entre que valores andam os setups de referência desta pista (prova externa)."""
    if not exemplos:
        return
    from .biblioteca import compara, texto_intervalo

    cmp = compara(params, exemplos)
    for it in folha:
        c = next((cmp[pid] for pid in it.get("pids", []) if pid in cmp), None)
        if c is None:
            continue
        p = params.get(it["pids"][0])
        it["exemplos"] = c
        it["porque"] = (it["porque"] + " " + texto_intervalo(c, p.value.decimals if p is not None else 1)).strip()


def _nao_sei(table, pf, exemplos, med, manual=None) -> list[str]:
    """O que a app ainda não sabe para este carro e pista: dito às claras em vez de inventar."""
    out = []
    if table.spec.get("generic"):
        out.append("Este carro ainda não tem ficheiro do manual na app: não sei para que lado cada clique mexe nas barras, "
                   "nos amortecedores e no controlo de tração. Aí a app diz o efeito que procuras (por exemplo, mais macia) e o jogo mostra-te o lado.")
    if pf is None:
        out.append("Ainda não sei o tipo desta pista: a app mede-o com as tuas voltas limpas.")
    if manual and manual["falta"]:
        out.append(f"O manual do iRacing pede apoio {manual['apoio']} nesta pista, mas não diz a asa em graus. Carrega na garagem, sem mexer em nada, "
                   f"o setup do jogo de apoio {' e o de apoio '.join(manual['falta'])} (pasta iRacing Setups) e a app passa a sabê-la.")
    if pf and pf.get("auto"):
        out.append("O tipo desta pista foi estimado pelas tuas voltas (não há perfil escrito para ela).")
    if not exemplos:
        out.append("Não há setups de referência deste carro nesta pista. Carrega na garagem o setup oficial do iRacing "
                   "(ou outro que tenhas) sem mexer em nada: a app guarda-o como exemplo e compara com o teu.")
    if not med:
        out.append("Ainda não há voltas tuas com este carro nesta pista: a folha fica como está até haver.")
    return out


def gerar(car: str, track: str, cond: dict, params: dict, table, stints=None, refs=None, aero: dict | None = None, tipo: str | None = None) -> dict:
    """A folha de setup completa. params = setup atual (com temperaturas do último stint, se houver).

    aero = decisão de alturas.conjunto; sem medições deste setup, a asa vem do perfil da pista.
    tipo = de que setup deste carro e pista (objetivo.TIPOS); sem ele, o que está aberto na app."""
    from .arranque import referencia, tempo_esperado

    cond = dict(cond or {})
    pf = perfil(track)  # perfil escrito (testado em pista) manda
    if pf is None:
        try:
            pf = perfil_auto(track, stints)
        except Exception:  # o perfil estimado nunca pode impedir a folha
            pf = None
    if perfil(track) is None:  # o apoio é o do manual; das voltas ficam as curvas lentas, médias e rápidas
        pm = perfil_manual(track, table.spec.get("class") or ("GT3" if "gt3" in car.lower() else ""))
        if pm:
            pf = {**{k: v for k, v in (pf or {}).items() if k != "auto"}, **pm}
    ref = referencia(car, track, refs)
    exemplos = []
    if getattr(table, "path", None) is not None:
        from .biblioteca import carrega

        exemplos = carrega(Path(table.path).parent.parent.parent, table.spec["id"], track)
    # um setup rápido que deu trabalho ao piloto não é o melhor para voltar, a não ser que ainda seja o que está no carro
    no_carro = conforto.impressao(params)
    base, med = melhor_stint([s for s in (stints or []) if (s.cond or {}).get("wet", False) == bool(cond.get("wet"))
                              and (getattr(s, "sente", "") in ("", "bem") or (s is stints[-1] and conforto.impressao(s.params) == no_carro))])
    base_params = base.params if base else None
    last = next((s for s in reversed(stints or []) if getattr(s, "diag", None) is not None), None)
    estado: dict = {}
    folha: list[dict] = []
    if cond.get("wet"):
        gama = [f"{n} {w[0]} a {w[1]}" for n, w in (("ABS", table.spec.get("params", {}).get("abs", {}).get("wet")),
                                                    ("TC", table.spec.get("params", {}).get("tc", {}).get("wet"))) if w]
        folha.append({"tema": "Pneus e geometria", "nome": "Chuva", "pids": [], "atual": "", "proposto": "", "muda": False,
                      "porque": "Pista molhada: esta folha é para seco. " + ", ".join(["Pneus Wet", *gama]) + ".", "confianca": "alta",
                      "fonte": "Manual p. 12 e 15", "origem": ""})
    gt3 = (table.spec.get("class") or ("GT3" if "gt3" in car.lower() else "")) == "GT3"
    manual = asa_manual(params, table, track, last.diag if last else None, stints) if gt3 and not cond.get("wet") else None
    medida = bool(aero and aero["estado"] != "nao_sei" and not cond.get("wet"))
    if medida:
        _aero_medida(params, table, aero, folha)
        # tirar asa sem baixar a traseira passa apoio para a frente; com as duas o equilíbrio fica igual
        estado["asa_alvo"] = params["wing"].value.num + (aero["asa"] if not aero["tras"] else 0.0)
    else:
        # só perfis escritos decidem a asa; o estimado e o do manual são informação
        _asa(params, table, pf if not ((pf or {}).get("auto") or (pf or {}).get("manual")) else None, ref, cond, base_params, folha, estado)
        if manual and manual["delta"]:
            wing = params["wing"]
            alvo, origem = _valor_para(table, wing, wing.value.num + manual["delta"])
            folha[:] = [it for it in folha if it["pids"] != ["wing"]]
            folha.append(_item("Aerodinâmica", "Asa traseira", wing, alvo, manual["porque"], "média", "Manual, Setup Tips; setups oficiais do jogo", origem))
            estado["asa_alvo"] = wing.value.num + manual["delta"]
    _mecanica(params, table, base_params, med, estado, folha, last, stints)
    medido = stints[-1].params if stints else None  # o setup com que as temperaturas foram medidas
    voltas = _seguidas_ate_as_boxes(stints[-1].laps) if stints else None
    _cambagem(params, table, folha, medido, voltas)
    _pressoes(params, table, ref, cond, folha, exemplos)
    _caixa(params, table, last, ref, folha)
    try:
        amort = amortecedores.estado(table, track, params, last.diag if last else None)
    except Exception:  # sem amortecedores a folha continua a valer
        import traceback

        traceback.print_exc()
        amort = None
    _fica(params, folha, alturas=not medida, amort=amort)
    _combustivel(params, stints, folha, bool(cond.get("wet")))
    _segura_testes(folha, params, stints)
    raiz = Path(table.path).parent.parent.parent if getattr(table, "path", None) is not None else None
    if tipo is None:
        tipo = objetivo.ativo(raiz, car, track) if raiz is not None else ""
    alvo = ler_alvo(table, track, stints, tipo)
    if alvo:
        aplica_alvo(folha, params, alvo)
    _com_exemplos(folha, params, exemplos)
    obj = objetivo.plano(objetivo.ler(raiz, car, track, tipo), stints, params, last, bool(cond.get("wet")))
    folha.sort(key=lambda it: ORDEM_TEMAS.index(it["tema"]) if it["tema"] in ORDEM_TEMAS else 99)
    mudancas = [it for it in folha if it["muda"]]
    tempo = tempo_esperado(ref, cond) if ref and cond else None
    return {"carro": car, "pista": track, "perfil": pf, "ref": ref, "condicoes": cond, "tempo": tempo,
            "base": {"melhor": med["melhor"], "media_top": med["media_top"], "n": med["n"], "track_c": med.get("track_c")} if med else None,
            "folha": folha, "mudancas": mudancas, "afinacao": afinacao(params, folha, table, pf, amort), "amortecedores": amort,
            "alvo": {"titulo": alvo.get("titulo", ""), "nota": alvo.get("nota", ""), "voltas": alvo.get("voltas"),
                     "aquecimento": alvo.get("aquecimento", 0), "depois": alvo.get("depois", ""),
                     "aplicado": not mudancas, "feitas": feitas_alvo(alvo, stints)} if alvo else None,
            "exemplos": [{"nome": e.get("nome", ""), "origem": e.get("origem", "")} for e in exemplos],
            "objetivo": obj,
            "nao_sei": _nao_sei(table, pf, exemplos, med, manual)}


def texto(folha: dict) -> str:
    """Versão em texto (para a consola e para mensagens)."""
    lin = [f"SETUP COMPLETO — {folha['carro']} em {folha['pista']}"]
    if folha.get("perfil"):
        lin.append(folha["perfil"]["resumo"])
    lin.append("")
    tema = None
    for it in folha["folha"]:
        if it["tema"] != tema:
            tema = it["tema"]
            lin.append(f"[{tema}]")
        seta = f"{it['atual']} → {it['proposto']}" if it["muda"] else f"{it['atual']} (fica)"
        lin.append(f"  {it['nome']}: {seta}   confiança {it['confianca']}")
        lin.append(f"     {it['porque']}")
    lin.append("")
    lin.append("EM PISTA, se o carro:")
    for g in folha["afinacao"]:
        lin.append(f"  - {g['se']}: " + "; ".join(f"{x['nome']} {x['de']} → {x['para']}" for x in g["faz"]))
    return "\n".join(lin)


def main(argv=None):
    """python -m driverdna.setup.setup_completo [pasta dos dados]: escreve a folha para o último carro e pista."""
    import sys
    from pathlib import Path

    from ..storage import load_laps
    from .engine import _latest_setup, build_stints
    from .diagnose import analyse_stint
    from .table import SetupTable

    root = Path((argv or sys.argv[1:] or ["dados"])[0])
    grupos = build_stints(load_laps(root))
    if not grupos:
        print("Ainda não há voltas com setup.")
        return 1
    (car, track), stints = max(grupos.items(), key=lambda kv: kv[1][-1].start)
    table = SetupTable(root, car)
    for st in stints:
        table.registar(st.params)
        st.diag = analyse_stint(st.laps, L=table.spec.get("wheelbase_m", 2.7), max_rpm=table.spec.get("redline_rpm", 0))
    params = _latest_setup(root, table, stints[-1].params, sempre=True)
    print(texto(gerar(car, track, stints[-1].cond, params, table, stints)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
