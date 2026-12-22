"""Relatório de setup: um ficheiro HTML, sem internet, com um ecrã por tema.

    Mudar     o que mudar já na garagem (e onde está no carro)
    Folha     o setup inteiro, pela ordem e com os nomes da garagem do jogo
    Afinar    o que o piloto sente em pista e o que mudar por causa disso
    O carro   equilíbrio, pneus, alturas e retas
    Testes    o que cada mudança fez ao tempo

Só entra aqui o que serve para fazer o setup. As contas estão no engine, no advisor e no
setup_completo; este módulo só as mostra. Tudo tem de funcionar com qualquer carro e pista,
também quando ainda há poucos dados.
"""

from __future__ import annotations

import base64
import html
import json
import math
import re
import statistics
from pathlib import Path

import numpy as np

from ..pistas import curto
from ..referencia import sinais_setup
from ..ui import carro as desenho
from .advisor import ULTIMOS
from .conforto import SENTE, desfaz
from .diagnose import PHASES, THR, voltas_usadas
from .objetivo import CARGA_L, TIPOS, carga
from .setup_completo import para_que_serve
from .straights import _corner_before
from .table import ARRASTADOS, canon

UI = Path(__file__).resolve().parent.parent / "ui"
ECRAS = [("agora", "O que mudar"), ("folha", "Folha de setup"), ("afinar", "Afinar"), ("carro", "O carro"), ("testes", "Testes")]
SETA = "<svg class='seta' viewBox='0 0 22 14' aria-label='passa a'><path d='M1 7H20M14 1l6 6-6 6'/></svg>"
PH_TXT = {"entrada": "a entrar", "meio": "no meio", "saida": "a sair"}
CL_TXT = {"lenta": "das curvas lentas", "media": "das curvas médias", "rapida": "das curvas rápidas"}

# Nomes como aparecem na garagem do iRacing em português.
JOGO = {"tyre_type": "Tipo de pneus", "pressure": "Pressão de início", "arb": "Lâminas da barra estabilizadora", "toe_front": "Convergência total",
        "toe": "Convergência", "pedal_ratio": "Rácio do pedal do travão", "pads": "Pastilhas de travões", "bias": "Distribuição da pressão de travagem",
        "abs": "Definição do ABS", "tc": "Definição do TC", "ride_height": "Altura em relação ao solo", "bump_gap": "Folga do batente de suspensão",
        "spring": "Taxa da mola", "camber": "Camber", "fuel": "Nível do combustível", "wing": "Ângulo da asa traseira", "gear_stack": "Relação de caixa",
        "diff_faces": "Superfícies de fricção", "diff_preload": "Pré-carga do diferencial", "lsc": "Compressão a baixa velocidade",
        "hsc": "Compressão a alta velocidade", "lsr": "Extensão a baixa velocidade", "hsr": "Extensão a alta velocidade"}
# Nomes curtos, para títulos.
CURTO = {"tyre_type": "Tipo de pneus", "pressure": "Pressão a frio", "arb": "Barra estabilizadora", "toe_front": "Convergência", "toe": "Convergência",
         "pedal_ratio": "Rácio do pedal", "pads": "Pastilhas", "bias": "Distribuição de travagem", "abs": "ABS", "tc": "Controlo de tração",
         "ride_height": "Altura ao solo", "bump_gap": "Folga do batente", "spring": "Molas", "camber": "Camber", "fuel": "Combustível", "wing": "Asa traseira",
         "gear_stack": "Relação de caixa", "diff_faces": "Superfícies de fricção", "diff_preload": "Pré-carga do diferencial",
         "lsc": "Compressão lenta", "hsc": "Compressão rápida", "lsr": "Extensão lenta", "hsr": "Extensão rápida", "front_flap": "Asa dianteira"}
# Ajustes que só alguns carros têm, com o nome que o iRacing lhes dá por dentro.
OUTROS = {"Toe In": "Convergência", "Caster": "Cáster", "Brake Master Cyl": "Cilindro mestre do travão", "Throttle Shape": "Mapa do acelerador",
          "Final Drive": "Relação final", "Steering Ratio": "Rácio da direção", "Steering Pinion": "Pinhão da direção"}
SEPARADOR = {"TiresAero": "Pneus/Aerodinâmica", "Chassis": "Chassis", "Dampers": "Amortecedores"}
# Secções da folha, pela ordem do jogo: (separador, título, eixo, parâmetros)
SECCOES = [
    ("Pneus/Aerodinâmica", "Pneus", "", ["tyre_type", "pressure:f", "pressure:r"]),
    ("Chassis", "Dianteira", "f", ["arb_f", "toe_front_f", "pedal_ratio", "pads"]),
    ("Chassis", "Ajustes no carro", "", ["bias", "abs", "tc"]),
    ("Chassis", "Rodas dianteiras", "f", ["ride_height:f", "bump_gap:f", "spring:f", "camber:f", "toe:f"]),
    ("Chassis", "Rodas traseiras", "r", ["ride_height:r", "bump_gap:r", "spring:r", "camber:r", "toe:r"]),
    ("Chassis", "Traseira", "r", ["fuel", "arb_r", "wing"]),
    ("Chassis", "Mudanças e diferencial", "r", ["gear_stack", "diff_faces", "diff_preload"]),
    ("Amortecedores", "Amortecedores dianteiros", "f", ["lsc:f", "hsc:f", "lsr:f", "hsr:f"]),
    ("Amortecedores", "Amortecedores traseiros", "r", ["lsc:r", "hsc:r", "lsr:r", "hsr:r"]),
]


# -- texto -------------------------------------------------------------------
def _e(x) -> str:
    return html.escape(str(x), quote=True)


def _ok(x) -> bool:
    return x is not None and math.isfinite(x)


def _n(x, dec=1, unit="") -> str:
    return (f"{x:.{dec}f}".replace(".", ",").replace("-", "−") + unit) if _ok(x) else "–"


def _lap(t) -> str:
    if not _ok(t):
        return "–"
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:06.3f}".replace(".", ",")


def _v(raw) -> str:
    """O valor como se lê na garagem, sem repetições: '3 (ABS)' -> '3', '5 cliques' -> '5', '6.5 degrees' -> '6.5°'."""
    t = re.sub(r"^([+-]?\d+(?:\.\d+)?)\s*\(.*\)$", r"\1", str(raw).strip())
    t = re.sub(r"\s*(clicks?|cliques?)$", "", t)
    return re.sub(r"\s*(degrees|deg)$", "°", t)


def _maiuscula(t: str) -> str:
    return t[:1].upper() + t[1:]


def _lista(xs) -> str:
    xs = list(dict.fromkeys(xs))
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " e " + xs[-1] if xs else ""


def _partes(pid: str) -> tuple[str, str]:
    base, _, loc = pid.rpartition("_")
    return (base, loc) if base and loc in ("lf", "rf", "lr", "rr", "f", "r") else (pid, "")


def _eixo(pids) -> str:
    """'f', 'r' ou '' (carro todo)."""
    es = {("f" if loc in ("f", "lf", "rf") else "r" if loc else {"wing": "r", "gear_stack": "r", "diff_faces": "r", "diff_preload": "r"}.get(base, ""))
          for base, loc in map(_partes, pids)}
    return es.pop() if len(es) == 1 else ""


def _nome(pids, tabela=CURTO, params=None) -> str:
    base, loc = _partes(pids[0])
    nome = tabela.get(base) or (params[pids[0]].label if params and pids[0] in params else base)
    e = _eixo(pids)
    if base in ("wing", "gear_stack", "diff_faces", "diff_preload") or not loc or not e:
        return nome
    return f"{nome} {'à frente' if e == 'f' else 'atrás'}"


def _onde(pids, params) -> str:
    """'Chassis › Rodas traseiras › Camber': o separador, a secção e o nome que o jogo mostra."""
    base, loc = _partes(pids[0])
    p = params.get(pids[0])
    topo = p.path.split(".")[1 if p.path.startswith("CarSetup") else 0] if p is not None and "." in (p.path or "") else ""
    sec = next(((s, t) for s, t, e, xs in SECCOES for x in xs
                if x == pids[0] or (":" in x and x.split(":")[0] == base and x.split(":")[1] == _eixo(pids[:1]))), None)
    sep = SEPARADOR.get(topo) or topo or (sec[0] if sec else "")
    seccao = "as 4 rodas" if base == "pressure" and not _eixo(pids) else (sec[1] if sec and base != "tyre_type" else "")
    return " › ".join(x for x in (sep, seccao, JOGO.get(base) or (p.label if p else base)) if x)


def _serve(pid, table) -> str:
    t = para_que_serve(pid)
    sp = table.spec.get("params", {}).get(canon(pid), {})
    if _partes(pid)[0] == "arb":  # o texto está escrito para quando o número alto é o macio; noutros carros é ao contrário
        if not sp.get("stiffer"):
            t = re.sub(r" \(número mais (alto|baixo)\)", "", t)
        elif sp["stiffer"] == "up":
            t = re.sub(r"número mais (alto|baixo)", lambda m: "número mais " + ("baixo" if m[1] == "alto" else "alto"), t)
    if pid in ("abs", "tc") and not sp:
        t = re.sub(r" Número mais alto:.*", "", t)
    return t


def _cliques(n) -> str:
    k = abs(n)
    return f"{k} clique{'s' if k > 1 else ''} para a {'direita' if n > 0 else 'esquerda'}"


def _sintoma(kind, phase, cls) -> str:
    return (f"{'A traseira foge' if kind == 'OS' else 'A frente não vira'} "
            f"{ {'entrada': 'na entrada', 'meio': 'no meio', 'saida': 'na saída'}[phase]} {CL_TXT[cls]}")


def _freq(p) -> str:
    if not _ok(p):
        return ""
    k = round(p * 10)
    return "em quase todas as passagens" if k >= 10 else f"em {k} de cada 10 passagens" if k >= 1 else "de vez em quando"


# -- efeitos de uma mudança ----------------------------------------------------
# Contrapartidas do manual que não cabem nos efeitos por fase.
CUSTO = {"bias_fwd": "As rodas da frente bloqueiam mais facilmente.",
         "tc_up": "Se cortar demais, o carro acelera menos à saída.",
         "hsc_less": "O carro fica menos firme a alta velocidade.",
         "toe_r_in": "O carro responde um pouco menos ao volante.",
         "toe_f_out": "O carro fica menos estável em reta.",
         "camber_f_more": "Trava um pouco pior em linha reta.",
         "spring_f_soft": "O carro fica menos firme a alta velocidade.",
         "spring_r_soft": "O carro fica menos firme a alta velocidade."}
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


# -- o que mudar agora ---------------------------------------------------------
AVISO = {"sentido": "Ainda não sei para que lado é neste carro: não há manual na app e o jogo não o diz. Muda 1 passo e faz as voltas; se o carro fizer o contrário do que procuras, era o outro lado.",
         "por confirmar": "O valor final é o que o jogo mostrar: a app ainda não viu este passo na tua garagem.",
         "provável": "Confirma no jogo: este passo foi deduzido das tuas sessões.",
         "cerca": "Escolhe o valor mais próximo que o jogo deixar: a app ainda não viu este passo na tua garagem."}


def _da_folha(m, res) -> dict:
    params, table = _no_carro(res), res["table"]
    pids = m["pids"] or [""]
    p, n = params.get(pids[0]), None
    if p is not None and p.value.is_number and "/" not in f"{m['atual']}{m['proposto']}" and m.get("origem") != "cerca":
        passo, novo = table.info(p).step, re.match(r"[+-]?\d+(?:\.\d+)?", m["proposto"])
        if passo and novo:
            k = (float(novo.group()) - p.value.num) / passo
            n = round(k) if abs(k - round(k)) < 0.05 and round(k) else None
    return {"pids": m["pids"], "nome": _nome(pids, params=params) if m["pids"] else m["nome"], "de": m["atual"], "para": m["proposto"], "n": n,
            "serve": _serve(pids[0], table), "porque": m["porque"], "bom": [], "troca": [], "aviso": m.get("aviso") or AVISO.get(m.get("origem"), "")}


SENTIDO = ("arb", "tc", "abs", "lsc", "hsc", "lsr", "hsr")  # noutros carros o número pode andar ao contrário


def _sentido_certo(pid, table) -> bool:
    base, sp = _partes(pid)[0], table.spec.get("params", {}).get(canon(pid), {})
    if base not in SENTIDO:
        return True
    return bool(sp.get("stiffer") or sp.get("more_damping") or (base in ("tc", "abs") and (sp.get("dry") or sp.get("max"))))


def _num(x: float) -> str:
    return f"{x:g}"


def _sem_passo(p, tgt, table) -> str:
    """Se a mudança pode pedir um valor que a app ainda não viu neste carro, diz-o (sem inventar limites)."""
    if p is None or p.value is None or not p.value.is_number:
        return ""
    i = table.info(p)
    if i.lo is None or i.hi is None or i.options:
        return ""
    vistos = f"de {_num(i.lo)} a {_num(i.hi)}" if i.lo != i.hi else f"só {_num(i.lo)}"
    se_nao = "Se o jogo não deixar, fica em {} e escolhe outra mudança em Afinar."
    if tgt is not None and tgt.is_number:
        if tgt.num > i.hi + 1e-9 and not i.hi_known:
            return f"Ainda não sei se este carro deixa ir acima de {_num(i.hi)}: na tua garagem já vi {vistos}. " + se_nao.format(p.value.raw)
        if tgt.num < i.lo - 1e-9 and not i.lo_known:
            return f"Ainda não sei se este carro deixa ir abaixo de {_num(i.lo)}: na tua garagem já vi {vistos}. " + se_nao.format(p.value.raw)
        return ""
    if tgt is None and ((p.value.num >= i.hi - 1e-9 and not i.hi_known) or (p.value.num <= i.lo + 1e-9 and not i.lo_known)):
        return (f"Ainda não sei se há mais um passo nesse sentido: na tua garagem já vi {vistos}. "
                + se_nao.format(p.value.raw))
    return ""


def _da_sugestao(s, res, porque) -> list[dict]:
    """Uma sugestão pode mexer nas duas rodas do eixo: mostra-se uma linha por eixo."""
    grupos: dict = {}
    for p, tgt, n, nota in s.changes:
        k = (canon(p.pid), p.value.raw, tgt.raw if tgt is not None else None, n)
        grupos.setdefault(k, []).append((p, tgt, n, nota))
    bom, troca = efeitos(s.remedy, s.targets)
    out = []
    for i, g in enumerate(grupos.values()):
        p, tgt, n, nota = g[0]
        pids = [x[0].pid for x in g]
        certo = _sentido_certo(p.pid, res["table"])
        efeito = re.sub(r".*\((.*)\)$", r"\1", s.remedy.action)
        if not certo:  # sem manual não se sabe para que lado anda o número: diz-se o efeito e o jogo mostra o lado
            tgt, n, nota = None, None, "sentido"
        aviso = AVISO.get(nota, "" if n is not None else _maiuscula(str(nota)))
        limite = _sem_passo(p, tgt, res["table"])
        out.append({"pids": pids, "nome": _nome(pids, params=res["params"]), "de": p.value.raw, "para": (tgt.text or tgt.raw) if tgt is not None and not tgt.is_number
                    else tgt.raw if tgt is not None else efeito, "n": n, "serve": _serve(p.pid, res["table"]), "porque": porque if not i else "",
                    "bom": bom if not i else [], "troca": troca if not i else [], "aviso": " ".join(x for x in (aviso, limite) if x)})
    return out


NAO_SE_SENTE = ("pressure", "tyre_type", "fuel", "gear_stack")  # não mudam o equilíbrio que o piloto disse que está bem


def _porque(t, diag) -> str:
    """O que levou à mudança: medido nas voltas, ou dito pelo piloto (aí os números só dizem onde se nota mais)."""
    if t.key.startswith("piloto"):
        return (f"Disseste que {'a traseira te dá trabalho' if t.kind == 'OS' else 'a frente não vira'}. "
                f"Pelas tuas voltas, é {PH_TXT[t.phase]} {CL_TXT[t.cls]} que o carro mais tende para isso.")
    return f"{_sintoma(t.kind, t.phase, t.cls)} ({diag.onde(t.corners)}), {_freq(t.consistency)}."


def agora(res) -> dict:
    """{'titulo', 'frase', 'itens', 'guardadas'}: a única lista de mudanças da app; os outros ecrãs usam a mesma.

    Com o piloto confortável, o que os números pediam fica em 'guardadas': vê-se, mas a app não o pede."""
    ag = _agora(res)
    testes = [it for it in (res.get("completo") or {}).get("folha") or [] if it.get("por_testar")]
    if res.get("sente") in ("traseira", "frente") and testes and not any(m["pids"] == it["pids"] for m in ag["itens"] for it in testes):
        em = _lista(f"{it['nome'].lower()} de {_v(it['por_testar']['de'])} para {_v(it['por_testar']['para'])}" for it in testes)
        onde = "depois" if ag["itens"] else "frase"
        ag[onde] = " ".join(x for x in (ag.get(onde), f"Continua por decidir o que já estavas a testar: {em}.") if x)
    if res.get("sente") != "bem" or (res.get("completo") or {}).get("alvo"):  # um plano escolhido com o piloto segue
        return ag
    fica = [m for m in ag["itens"] if m["pids"] and all(_partes(p)[0] in NAO_SE_SENTE for p in m["pids"])]
    guardadas = [m for m in ag["itens"] if m not in fica]
    if fica:
        return {"titulo": _titulo(fica), "itens": fica, "folha": True, "guardadas": guardadas,
                "frase": "Estás confortável, por isso o equilíbrio do carro fica como está. Isto não mexe nele."}
    return {"titulo": "Estás confortável, fica assim", "itens": [], "folha": False, "pronto": True, "guardadas": guardadas,
            "frase": "A app não te pede para mexer num carro em que estás à vontade. Se deixares de estar, diz aqui."}


def _agora(res) -> dict:
    fc, adv, last = res.get("completo") or {}, res.get("advice"), res.get("last")
    mud = fc.get("mudancas") or []
    al = fc.get("alvo") or {}
    pedido = res.get("sente") in ("traseira", "frente") and not al
    if pedido:  # primeiro o que lhe dá trabalho; o resto da folha que mexe no equilíbrio espera
        mud = [m for m in mud if not any(_partes(p)[0] in EQUILIBRIO for p in m["pids"])]
    if al.get("aplicado"):
        # o plano já está no carro: agora são as voltas que decidem, sem número fixo
        feitas = f" Já tens {al['feitas']} volta{'s' if al['feitas'] != 1 else ''} com ele." if al.get("feitas") else ""
        return {"titulo": "Agora conduz", "itens": [], "folha": True,
                "frase": f"{al.get('titulo', '')} já está na garagem. Conduz à vontade sem mexer em mais nada: as primeiras "
                         f"{al.get('aquecimento', 2)} voltas de cada saída não contam (pneus frios) e a app diz-te assim que as voltas "
                         f"mostrarem se resultou.{feitas} " + al.get("depois", "")}
    testes = [it for it in fc.get("folha") or [] if it.get("por_testar")]
    if pedido and testes:
        volta, zona = desfaz(res["sente"], testes, res.get("stints") or [], res["table"].spec)
        if volta:
            incerto = any(it.get("sem_certeza") for it in volta)
            onde = f" Nas tuas voltas notou-se sobretudo {PH_TXT[zona[0]]} {CL_TXT[zona[1]]}." if zona else ""
            disse = f"Disseste: {SENTE[res['sente']].lower()}."

            def motivo(it) -> str:  # cada linha explica-se sozinha: no ecrã o porquê abre-se linha a linha
                esta = f"{it['nome'].lower()} de {_v(it['por_testar']['de'])} para {_v(it['por_testar']['para'])}"
                if incerto:
                    outras = _lista(x["nome"].lower() for x in volta if x is not it)
                    duvida = f"Mudaste também {outras} e não sei qual das duas é a causa" if outras else "Ainda não sei se é isso"
                    return f"{disse} Estás a testar {esta}. {duvida}, por isso volta primeiro ao valor de antes, que o jogo já aceitou e tu já conduziste."
                como = f" Neste carro sabe-se pelas tuas voltas: {it['como_se_sabe']}." if it.get("como_se_sabe") else ""
                return f"{disse} A mudança que estás a testar ({esta}) vai nesse sentido.{como}{onde} Volta ao valor de antes, que o jogo já aceitou."

            itens = [_da_folha({**it, "proposto": it["por_testar"]["de"], "porque": motivo(it), "aviso": "", "origem": "visto"}, res) for it in volta]
            fica = [it for it in testes if it["pids"] not in [v["pids"] for v in volta]]
            frase = (("São as duas mudanças que estás a testar: não sei qual é a causa, por isso volta ao setup que tinhas antes do teste." if len(itens) > 1 else
                      "Volta ao setup que tinhas antes do teste.") + " O resto fica como está.") if incerto else ("Só esta. " if len(itens) == 1 else "Só estas. ") + (
                f"Fica {_lista(it['nome'].lower() + ' em ' + _v(it['atual']) for it in fica)}: primeiro vê-se se era só isto." if fica else "O resto do setup fica como está.")
            return {"titulo": _titulo(itens), "frase": frase, "itens": itens, "folha": True}
    if testes and not mud and not pedido:  # o que lhe dá trabalho não espera pelo veredicto do tempo
        # já aplicaste uma mudança: a app não pede mais nada até haver voltas com ela
        feitas = _lista(f"{it['nome'].lower()} de {_v(it['por_testar']['de'])} para {_v(it['por_testar']['para'])}" for it in testes)
        return {"titulo": "Agora conduz", "itens": [], "folha": True,
                "frase": f"Já mudaste {feitas}. Conduz à vontade sem mexer em mais nada: a app compara com as voltas de antes "
                         "e diz-te assim que houver resposta. Só pede para voltar atrás se as voltas o mostrarem."}
    if not mud and not fc.get("folha"):
        # sem folha completa ficam as mudanças pela referência da pista e pelas condições
        ids = {"asa": ["wing"], "pressao_f": ["pressure_lf", "pressure_rf"], "pressao_r": ["pressure_lr", "pressure_rr"],
               "camber_f": ["camber_lf", "camber_rf"], "camber_r": ["camber_lr", "camber_rr"]}
        mud = [{"pids": ids.get(m["id"], []), "nome": m["titulo"], "atual": m["de"], "proposto": m["para"], "porque": m["porque"],
                "origem": m.get("nota")} for m in (res.get("arranque") or {}).get("mudancas", [])]
    mudou = res.get("mudou") or {}
    if mudou and not mud:
        # na garagem já está outro setup: o que as últimas voltas pediam era para o de antes
        agora_ = _no_carro(res)
        js = _juntas([(pid, a, agora_[pid].value.raw) for pid, a in mudou.items()])
        feitas = _lista(f"{_nome(p, params=agora_).lower()} de {_v(a)} para {_v(b)}" for p, a, b in js) if len(js) <= 3 else f"{len(js)} coisas"
        return {"titulo": "Agora conduz", "itens": [], "folha": True,
                "frase": f"Desde as últimas voltas mudaste {feitas}. Conduz com o carro assim: o que a app pedir a seguir sai das voltas com este setup."}
    if mud:
        itens = [_da_folha(m, res) for m in mud]
        frase = ("Faz todas antes de saíres: foram escolhidas para funcionar em conjunto." if len(itens) > 1 else "Só esta. O resto do setup fica como está.")
        if fc.get("alvo") and fc["alvo"].get("nota"):
            frase = f"{fc['alvo']['titulo']} {fc['alvo']['nota']}".strip()
        mais, depois = _acrescenta(res, itens)
        if mais:
            frase = "Faz todas antes de saíres."
        return {"titulo": _titulo(itens + mais), "frase": frase, "itens": itens + mais, "folha": True, "depois": depois}
    if last is None or adv is None:
        return {"titulo": "Conduz primeiro com este setup", "itens": [], "folha": False,
                "frase": "Ainda não há voltas limpas para saber o que este carro pede. A app avalia cada volta e diz aqui quando houver alguma coisa a mudar."}
    s = adv["main"]
    if s is None and adv.get("parado"):
        p = adv["parado"]
        alvo, risco = (("a frente virar melhor", "deixar a traseira solta demais") if p["lado"] < 0 else
                       ("prender a traseira", "pôr o carro a sair mais de frente"))
        return {"titulo": "Não mexas mais no setup", "itens": [], "folha": False,
                "frase": f"Já fizeste {p['n']} testes seguidos para {alvo} e nenhum mudou o carro ou o tempo de forma que se consiga medir. "
                         f"Insistir no mesmo sentido só arrisca {risco}."}
    if s is None and pedido:
        return {"titulo": "Ainda não tenho uma mudança segura para isso", "itens": [], "folha": False,
                "frase": f"Disseste: {SENTE[res['sente']].lower()}. Com os ajustes que conheço neste carro não encontrei uma mudança que ajude sem estragar outra coisa. "
                         "Em Afinar tens o que se pode experimentar."}
    if s is None:
        duvidas, zonas = getattr(last.diag, "por_confirmar", None) or [], getattr(last.diag, "por_medir", None) or []
        if duvidas or zonas:
            t = duvidas[0] if duvidas else None
            visto = (f"Parece que {_sintoma(t.kind, t.phase, t.cls)[0].lower()}{_sintoma(t.kind, t.phase, t.cls)[1:]}, mas ainda não se repete o suficiente para mexer no setup. " if t else
                     f"Até agora nada pede uma mudança, mas {PH_TXT[zonas[0][0]]} {CL_TXT[zonas[0][1]]} as tuas passagens ainda variam muito entre si. ")
            return {"titulo": "Ainda não há dados que cheguem para mudar", "itens": [], "folha": False,
                    "frase": visto + "Continua a conduzir: a app avalia cada volta e acrescenta aqui a mudança quando houver prova."}
        return {"titulo": "O setup está pronto, não mexas", "itens": [], "folha": False, "pronto": True,
                "frase": "O carro está equilibrado em todas as curvas que a app mediu."}
    porque = ""
    if s.targets:
        t = s.targets[0]
        porque = _porque(t, last.diag)
    itens = _da_sugestao(s, res, f"{porque} {_maiuscula(s.remedy.why)}.".strip())
    for x in adv["together"]:
        _, novo, zonas = x.junto
        pq = ("Trata de outro problema: " + "; ".join(_sintoma(t.kind, t.phase, t.cls).lower() for t in novo) + "." if novo else
              "Compensa a primeira, que sozinha podia piorar o carro " + "; ".join(f"{PH_TXT[p]} {CL_TXT[c]}" for p, c in zonas) + ".")
        itens += _da_sugestao(x, res, pq)
    return {"titulo": _titulo(itens), "itens": itens, "folha": False, "frase": porque if len(itens) == 1 else "Faz todas antes de saíres: a app mede o resultado do conjunto."}


EQUILIBRIO = ("wing", "front_flap", "ride_height", "arb", "spring", "diff_preload", "diff_faces", "toe", "toe_front")


def _acrescenta(res, itens) -> tuple[list, str]:
    """(mudanças que as voltas já provaram e se juntam às da folha, o que tem de esperar e porquê).

    Primeiro a asa e as molas, depois as barras: com a folha a mexer no equilíbrio, o que se mediu com o setup
    antigo deixa de valer e a mudança espera pela medida nova."""
    adv, last = res.get("advice") or {}, res.get("last")
    sugg = [s for s in [adv.get("main"), *(adv.get("together") or [])] if s is not None and s.targets]
    ja = {canon(pid) for m in itens for pid in m["pids"]}
    sugg = [s for s in sugg if s.remedy.base not in ULTIMOS and not any(canon(p.pid) in ja for p, *_ in s.changes)]
    if not sugg or last is None:
        return [], ""
    if res.get("mudou"):  # as voltas foram com outro setup, que já não é o da garagem
        return [], ""
    if any(_partes(pid)[0] in EQUILIBRIO for m in itens for pid in m["pids"]):
        nomes = _lista(dict.fromkeys(_nome([p.pid for p, *_ in s.changes], params=res["params"]).lower() for s in sugg))
        return [], f"As tuas voltas também apontam para mexer em {nomes}. Fica para depois: as mudanças acima mexem no mesmo equilíbrio e a app volta a medir."
    out = []
    for s in sugg:
        t = s.targets[0]
        out += _da_sugestao(s, res, f"{_porque(t, last.diag)} {_maiuscula(s.remedy.why)}.")
    return out, ""


def _titulo(itens) -> str:
    return "Muda uma coisa na garagem" if len(itens) == 1 else f"Muda {len(itens)} coisas na garagem"


def _valor(de, para) -> str:
    de, para = _v(de), _v(para)
    n = len(de) + len(para)
    txt = " txt" if n > 18 else " medio" if n > 6 else ""
    return f"<div class='valor{txt}'><s>{_e(de)}</s>{SETA}<span>{_e(para) if para else 'vê no jogo'}</span></div>"


def _mudanca(i, m, res, so: bool = False) -> str:
    """so: é a única mudança, por isso ocupa o ecrã todo e o porquê fica logo à vista."""
    onde = _onde(m["pids"], res["params"]) if m["pids"] else ""
    h = [f"<li class='mud'>{'' if so else f'<span class="num">{i}</span>'}<h2>{_e(m['nome'])}</h2>{_valor(m['de'], m['para'])}<div class='corpo-m'>"]
    if onde:
        h.append(f"<p class='onde'>{_e(onde)}{', ' + _cliques(m['n']) if m['n'] else ''}</p>")
    if m["porque"] and so:
        h.append(f"<p>{_e(m['porque'])}</p>")
    if m["serve"]:
        h.append(f"<p class='{'calmo' if so else ''}'>{_e(m['serve'])}</p>")
    if m["aviso"]:
        h.append(f"<p class='avisa'>{_e(m['aviso'])}</p>")
    det = [f"<p>{_e(m['porque'])}</p>"] if m["porque"] and not so else []
    if m["bom"]:
        det.append(f"<p><b>O que ganhas:</b> {_e(' '.join(m['bom']))}</p>")
    if m["troca"]:
        det.append(f"<p><b>Em troca:</b> {_e(' '.join(m['troca']))}</p>")
    if det:
        h.append(f"<details><summary>{'O que ganhas e o que perdes' if so else 'Porquê'}</summary>{''.join(det)}</details>")
    return "".join(h) + "</div></li>"


def _resultado(ev) -> tuple[str, str]:
    v, (antes, depois) = ev["verdict"], ev.get("sente") or ("", "")
    if depois == "bem" and v == "piorou":
        return "", "Mais lento, mas confortável"
    if v == "piorou" and antes in ("traseira", "frente"):
        return "", "Mais lento, mas o anterior dava trabalho"
    if depois == "bem" and antes in ("traseira", "frente"):
        return "bom", "Mais rápido e confortável" if v == "melhorou" else "Mais confortável"
    if depois in ("traseira", "frente") and v == "melhorou":
        return "", "Mais rápido, mas dá trabalho"
    if v == "melhorou":
        return "bom", "Resultou"
    if ev.get("revert"):
        return "mau", "Não resultou"
    if "melhor no comportamento" in v:
        return "bom", "Mesmo tempo, carro mais equilibrado"
    return "", "Sem conclusão"


def _juntas(changes) -> list[tuple[list, str, str]]:
    """Mudanças entre dois stints, uma linha por eixo e sem as alturas que o jogo arrasta com as outras."""
    vistas: dict = {}
    for pid, a, b in changes:
        vistas.setdefault(canon(pid), []).append((pid, a, b))
    todas = [([x[0] for x in g], g[0][1], g[0][2]) for g in vistas.values()]
    proprias = [t for t in todas if _partes(t[0][0])[0] not in ARRASTADOS]
    return proprias or todas


def _ultimo(res) -> str:
    if not res["history"]:
        return ""
    ev = res["history"][-1]
    cls, txt = _resultado(ev)
    if "confort" in txt or "trabalho" in txt:
        d = ev.get("delta")
        dif = f" ({_n(abs(d), 2)} s por volta)" if d is not None and ev["verdict"] in ("melhorou", "piorou") else ""
        return f"<div class='ultimo {cls}'><p>Última mudança: {_e(txt[0].lower() + txt[1:] + dif)}. <button data-ir='testes'>Ver testes</button></p></div>"
    if not cls:
        return ""
    varias = len(_juntas(ev["changes"])) > 1
    garagem = {pid: p.value.raw for pid, p in _no_carro(res).items() if p.value is not None}
    if ev.get("revert") and all(garagem.get(p) == a for pids, a, _ in _juntas(ev["changes"]) for p in pids):
        cls, txt, ic = "", "A última mudança não resultou e já voltaste atrás.", "M2 9l5 6L16 3"
    elif ev.get("revert"):
        volta = _lista(f"{_nome(p, params=res['params'])} em {_v(a)}" for p, a, _ in _juntas(ev["changes"]))
        txt = f"{'As últimas mudanças, em conjunto, não resultaram' if varias else 'A última mudança não resultou'}. Volta a pôr {volta}."
        ic = "M2 2l14 14M16 2L2 16"
    else:
        txt = f"{'As últimas mudanças, em conjunto, resultaram' if varias else 'A última mudança resultou'}: {_n(abs(ev.get('delta') or 0), 2)} s mais rápido por volta." if ev["verdict"] == "melhorou" else "A última mudança deixou o carro mais equilibrado, com o mesmo tempo."
        ic = "M2 9l5 6L16 3"
    return (f"<div class='ultimo {cls}'><svg viewBox='0 0 18 18' aria-hidden='true'><path d='{ic}' fill='none' stroke='currentColor' stroke-width='3'/></svg>"
            f"<p>{_e(txt)} <button data-ir='testes'>Ver testes</button></p></div>")


def _pergunta(res) -> str:
    """Como se sente o piloto com o setup que conduziu: um toque, e nunca impede de ver o resto."""
    if not res.get("pergunta"):
        return ""
    sente, e = res.get("sente"), res.get("esforco")
    dados = "".join(f" data-{k}='{_e(v)}'" for k, v in (("carro", res["car"]), ("pista", res["track"]), ("tipo", res.get("tipo", "")), ("setup", res["pergunta"])))
    bots = "".join(f"<button data-sente='{k}' aria-pressed='{'true' if k == sente else 'false'}'>{t}</button>" for k, t in SENTE.items())
    med = ""
    if e and e["antes"] is not None:  # só diz alguma coisa quando mudou de certeza de um setup para o outro
        med = f"Com este setup corriges {'mais' if e['agora'] > e['antes'] else 'menos'} o volante nas curvas: cerca de {e['agora']:.0f} vezes por volta, com o anterior eram {e['antes']:.0f}."
    return (f"<section class='sente' data-so-app hidden{dados}><h2>{'Como te sentes com o carro assim' if sente else 'Antes de mudares: como te sentes com o carro assim?'}</h2>"
            f"<div>{bots}</div>{f'<p>{_e(med)}</p>' if med else ''}<p data-sente-msg role='status'></p></section>")


def _pg_agora(res, ag) -> str:
    acesas = {i: [p for pid in m["pids"] for p in desenho.pecas_de(pid)] for i, m in enumerate(ag["itens"], 1)}
    so = len(ag["itens"]) == 1
    carro = desenho.desenha(res["car"], acesas, "O carro visto de cima, com as peças a mudar acesas", asa="wing" in res["params"])
    h = [f"<div class='agora{' uma' if so else ''}'><div>{_ultimo(res)}{_pergunta(res)}"]
    if not so:
        h.append(f"<h1>{_e(ag['titulo'])}</h1><p class='intro'>{_e(ag['frase'])}</p>")
    avisos = [a["txt"] for a in (res.get("arranque") or {}).get("avisos", [])]
    if avisos:
        h.append("<ul class='avisos'>" + "".join(f"<li>{_e(t)}</li>" for t in avisos) + "</ul>")
    if ag["itens"]:
        h.append("<ol class='mudas'>" + "".join(_mudanca(i, m, res, so) for i, m in enumerate(ag["itens"], 1)) + "</ol>")
        junto = " Feitas ao mesmo tempo, o resultado vale para o conjunto e não para cada uma." if len(ag["itens"]) > 1 else ""
        if so and ag["folha"]:
            h.append(f"<p class='nota'>{_e(ag['frase'])}</p>")
        h.append(f"<p class='depois'>Aplica na garagem e conduz. A app avalia cada volta e diz aqui se resultou.{junto}</p>")
        if ag.get("depois"):
            h.append(f"<p class='nota calmo'>{_e(ag['depois'])}</p>")
        al = (res.get("completo") or {}).get("alvo") or {}
        if al.get("depois") and al.get("depois") != ag.get("depois"):
            h.append(f"<p class='nota calmo'>{_e(al['depois'])}</p>")
    if ag.get("guardadas"):
        lis = "".join(f"<li>{_e(m['nome'])}: {_e(_v(m['de']))} para {_e(_v(m['para']) or 'vê no jogo')}. {_e(m['porque'])}</li>" for m in ag["guardadas"])
        h.append(f"<details class='saber'><summary>O que os números sugeriam</summary><ul>{lis}</ul></details>")
    fugas = getattr(getattr(res.get("last"), "diag", None), "fugas", None)
    if fugas:
        h.append(f"<p class='nota calmo'>A traseira fugiu {len(fugas)} {'vez' if len(fugas) == 1 else 'vezes'} neste stint.{'' if res.get('sente') == 'bem' else ' Primeiro prende-se a traseira, a velocidade vem depois.'}</p>")
    falta = list((res.get("completo") or {}).get("nao_sei") or [])
    aero = (res.get("aero_conjunto") or {}).get("falta")
    if aero:
        falta.append(f"Para acertar a asa e as alturas falta saber, neste carro: {_lista(aero)}.")
    saber = (f"<details class='saber'><summary>O que a app ainda não sabe</summary><ul>{''.join(f'<li>{_e(t)}</li>' for t in falta)}</ul></details>" if falta else "")
    return "".join(h) + f"{saber}</div>{carro}</div>"


# -- folha -----------------------------------------------------------------------
def _no_carro(res) -> dict:
    """O setup que está agora no carro (o último lido na garagem), que pode já não ser o do último stint."""
    return res.get("no_carro") or res["params"]


def _pg_folha(res, ag) -> str:
    params, table = _no_carro(res), res["table"]
    novo = {pid: m for m in ag["itens"] for pid in m["pids"]}
    porque = {pid: it["porque"] for it in (res.get("completo") or {}).get("folha", []) for pid in it["pids"]}
    secs, usados = [], set()

    def linha(pids, e):
        ps = [params[p] for p in pids if p in params and params[p].value is not None]
        if not ps:
            return ""
        usados.update(p.pid for p in ps)
        base = _partes(ps[0].pid)[0]
        nome = JOGO.get(base) or OUTROS.get(ps[0].label, ps[0].label)
        if base == "pressure":
            nome += " à frente" if e == "f" else " atrás"
        ax = " / ".join(dict.fromkeys(_v(p.value.raw) for p in ps))
        m = next((novo[p.pid] for p in ps if p.pid in novo), None)
        val = f"<s>{_e(_v(m['de']))}</s><b>{_e(_v(m['para']) or 'vê no jogo')}</b>" if m else f"<b>{_e(ax)}</b>"
        pq = (m or {}).get("porque") or porque.get(ps[0].pid, "")
        corpo = "".join(f"<p>{_e(t)}</p>" for t in (_serve(ps[0].pid, table), pq) if t)
        cls = f" muda {e or _eixo([ps[0].pid])}" if m else ""
        return f"<details class='lin{cls}' name='folha'><summary><span>{_e(nome)}</span><span>{val}</span></summary>{corpo}</details>"

    for sep, titulo, e, xs in SECCOES:
        ls = []
        for x in xs:
            base, _, eixo = x.partition(":")
            pids = [f"{base}_{c}" for c in (("lf", "rf") if eixo == "f" else ("lr", "rr"))] if eixo else [x]
            if eixo and not any(p in params for p in pids):
                pids = [f"{base}_{eixo}"]
            ls.append(linha(pids, eixo or e))
        if any(ls):
            topo = next((p.path.split(".")[0] for x in xs for p in params.values() if "." in p.path and
                         (p.pid == x or (":" in x and p.base == x.split(":")[0] and _eixo([p.pid]) == x[-1]))), "")
            sep = SEPARADOR.get(topo, topo) or sep  # noutros carros o separador tem outro nome
            secs.append(f"<section class='sec'><h2 class='{e}'><small>{_e(sep)}</small>{_e(titulo)}</h2>{''.join(ls)}</section>")
    # o que só alguns carros têm (asa dianteira, pushrod, terceira mola...): as duas rodas do eixo numa linha
    grupos: dict = {}
    for p in params.values():
        if (p.adjustable or p.base == "extra") and p.pid not in usados:
            e = "f" if p.base == "front_flap" or p.loc in ("f", "lf", "rf") else "r" if p.loc else ""
            grupos.setdefault(e, {}).setdefault(p.label if len(p.loc) == 2 else p.pid, []).append(p.pid)
    for e, t in (("f", "Mais à frente"), ("r", "Mais atrás"), ("", "Outros ajustes")):
        if e in grupos:
            secs.append(f"<section class='sec'><h2 class='{e}'>{t}</h2>{''.join(linha(pids, e) for pids in grupos[e].values())}</section>")
    n = len(ag["itens"])
    frase = (f"{'A linha pintada é a que muda' if n == 1 else f'As {n} linhas pintadas são as que mudam'}. O resto já está como deve ficar. " if n else
             "Está tudo como deve ficar. " if ag.get("pronto") else
             "Por agora fica assim: ainda não há prova nas tuas voltas para mudar mais nada. " if res.get("last") is not None else
             "É o que tens agora no carro. Depois das primeiras voltas a app marca aqui o que deve mudar. ")
    if not secs:
        return "<div class='vazio'><h2>Ainda não há folha</h2><p>Abre a garagem no iRacing com este carro para a app ler o setup.</p></div>"
    return (f"<div class='cab'><h1>Folha de setup</h1><p>{frase}Está pela ordem da garagem do jogo. Carrega numa linha para ver para que serve.</p></div>"
            f"{_objetivo(res, ag)}<div class='papel folha'>{''.join(secs)}</div>")


def _objetivo(res, ag) -> str:
    """O que o objetivo (qualificação, corrida, endurance) quer dizer, com o que é medido separado do que é teoria."""
    o = (res.get("completo") or {}).get("objetivo")
    if not o:
        return ""
    if not o["linhas"]:
        return ""
    rot = {"medido": "Medido nas tuas voltas", "nao_sei": "Ainda não sei", "teoria": "Só teoria, não muda a folha"}
    linhas = list(o["linhas"])
    if ag.get("pronto") and o["tipo"] != "qualificacao" and not o["evoluiu"]:  # só no fim, nunca antes de o setup estar pronto
        linhas.insert(-1, ("nao_sei", "O setup está pronto. Quando quiseres confirmá-lo, faz uma saída longa, como na corrida: a app vê se o carro muda do princípio para o fim."))
    fuel = _no_carro(res).get("fuel")
    teste = f"<p class='calmo'>Enquanto testas o setup, deixa os {_e(_v(fuel.value.raw))} que tens: só assim os tempos se comparam.</p>" if fuel is not None and fuel.value else ""
    return (f"<section class='obj'><h2>{_e(o['nome'])}</h2><dl>" + "".join(f"<div><dt class='{k}'>{rot[k]}</dt><dd>{''.join(f'<p>{_e(t)}</p>' for q, t in linhas if q == k)}</dd></div>" for k in rot if any(q == k for q, _ in linhas)) + f"</dl>{teste}</section>")


# -- afinar ------------------------------------------------------------------------
def _tipo(se: str) -> str:
    t = se.lower()
    return ("corretor" if "corretor" in t else "frente" if "de frente" in t else "tracao" if "acelerar" in t else "traseira" if "traseira" in t else "")


def _pg_afinar(res, ag) -> str:
    gs = (res.get("completo") or {}).get("afinacao") or []
    if not gs:
        return ("<div class='vazio'><h2>Ainda não há sugestões para afinar</h2><p>Este carro tem poucos ajustes que a app conheça. "
                "Muda um clique em cada ajuste na garagem e carrega em Aplicar: a app aprende os valores que o jogo aceita.</p></div>")
    sint = getattr(getattr(res.get("last"), "diag", None), "symptoms", None) or []
    viu = {"traseira": any(s.kind == "OS" and s.cls == "rapida" for s in sint), "frente": any(s.kind == "US" and s.phase == "meio" for s in sint),
           "tracao": any(s.kind == "OS" and s.phase == "saida" for s in sint)}
    tipos = [_tipo(g["se"]) for g in gs]
    medido = [bool(g.get("medido") or viu.get(t)) for g, t in zip(gs, tipos)]
    ativo = next((i for i, m in enumerate(medido) if m), 0)  # os amortecedores vêm no fim da lista: são o último passo
    bot, pan = [], []
    for i, (g, t) in enumerate(zip(gs, tipos)):
        m = re.match(r"(.*?)\s*\((.*)\)$", g["se"])
        se, onde = m.groups() if m else (g["se"], "")
        onde = "" if onde.startswith("curvas") or onde == "chicanes" else onde
        nota = "<small class='medido'>A app mediu isto nas tuas voltas</small>" if medido[i] else ""
        bot.append(f"<button role='tab' data-abre='a{i}' aria-selected='{'true' if i == ativo else 'false'}'>{desenho.sintoma(t)}"
                   f"<span>{_e(se)}{f'<small>{_e(onde)}</small>' if onde else ''}{nota}</span></button>")
        its = []
        vistos = set()
        for x in g["faz"]:
            pid = x.get("pid", "")
            if pid and canon(pid) in vistos:  # as duas rodas do eixo mudam por igual: uma linha chega
                continue
            vistos.add(canon(pid))
            k = len(its) + 1
            para = "mais intervenção" if pid == "tc" and not _sentido_certo(pid, res["table"]) else x["para"]
            its.append(f"<li class='mud'><span class='num {_eixo([pid]) if pid else ''}'>{k}</span><h2>{_e(_nome([pid], params=res['params']) if pid else x['nome'])}</h2>{_valor(x['de'], para)}"
                       f"<div class='corpo-m'>" + (f"<p class='onde'>{_e(_onde([pid], res['params']))}</p>" if pid else "") + "</div></li>")
        pq = re.sub(r"\s*\(manual[^)]*\)", "", g["porque"])
        pan.append(f"<div class='papel' data-painel='a{i}'{'' if i == ativo else ' hidden'}><h1>{'Muda isto' if len(its) == 1 else f'Muda estas {len(its)} coisas'}</h1>"
                   f"<ol class='mudas'>{''.join(its)}</ol><p class='depois'>{_e(pq)}</p></div>")
    antes = "Primeiro faz o que está em O que mudar e conduz. " if ag["itens"] else ""
    return (f"<div class='cab'><h1>O que sentes em pista?</h1><p>{antes}Escolhe o que mais te incomoda e muda só isso.</p></div>"
            f"<div class='afinar' data-grupo><div class='sints' role='tablist'>{''.join(bot)}</div><div>{''.join(pan)}</div></div>")


# -- o carro -------------------------------------------------------------------------
def _estado(v, osr) -> tuple[str, str, float]:
    """(classe, texto, força 0-1) do equilíbrio numa zona."""
    if _ok(osr) and osr >= THR["os_event_rate"]:
        return "r", "traseira foge", min(1.0, 0.4 + osr)
    if not _ok(v):
        return "", "sem dados", 0.0
    if abs(v) <= THR["resid"]:
        return "ok", "equilibrado", 0.0
    return ("f", "sai de frente", min(1.0, v / 2.5)) if v > 0 else ("r", "traseira foge", min(1.0, -v / 2.5))


def _mapa(res) -> str:
    diag = res["last"].diag
    boas = [l for l in res["last"].laps if l.meta.get("valid", True) and "x" in l.data and "z" in l.data]
    if not boas or not diag.corners:
        return ""
    l = min(boas, key=lambda q: q.lap_time)
    d, L = l.data["dist"], l.meta.get("track_length") or float(l.data["dist"][-1])
    g = np.arange(0, L, 12.0)
    x, z = np.interp(g, d, l.data["x"]), np.interp(g, d, l.data["z"])
    if np.ptp(z) > np.ptp(x):  # deitado, para caber
        x, z = z, -x
    W, pad = 600, 70
    sc = (W - 2 * pad) / max(np.ptp(x), 1)
    H = np.ptp(z) * sc + 2 * pad
    X, Z = pad + (x - x.min()) * sc, pad + (z.max() - z) * sc
    linha = lambda a, b: " ".join(f"{X[i % len(X)]:.1f},{Z[i % len(X)]:.1f}" for i in range(int(a // 12), int(b // 12) + 1))  # noqa: E731
    h = [f"<svg viewBox='0 0 {W} {H:.0f}' class='mapa' role='img' aria-label='Mapa da pista com o equilíbrio em cada curva'>",
         f"<polygon class='asf' points='{linha(0, L - 12)}'/>"]
    cx, cz, ditos = X.mean(), Z.mean(), set()
    txt = []
    for c in diag.corners:
        for ph, a, b in (("entrada", -100, -34), ("saida", 34, 100), ("meio", -34, 34)):
            cls, nome, f = _estado(c.get(ph), c.get("os_" + ph))
            if cls:
                h.append(f"<polyline class='tro {cls}' style='stroke-opacity:{0.45 + 0.55 * f if cls != 'ok' else 1:.2f}' points='{linha(c['apex_m'] + a, c['apex_m'] + b)}'/>")
        nome = diag.nomes.get(c["n"]) or f"Curva {c['n']}"
        if nome in ditos:
            continue
        ditos.add(nome)
        i = int(c["apex_m"] // 12) % len(X)
        # para o lado de fora da pista que tiver mais espaço livre
        tx0, tz0 = X[(i + 2) % len(X)] - X[i - 2], Z[(i + 2) % len(X)] - Z[i - 2]
        k = math.hypot(tx0, tz0) or 1
        lados = [(-tz0 / k * q, tx0 / k * q) for q in (1, -1)]
        livre = lambda v: float(np.min(np.hypot(X - X[i] - v[0] * 46, Z - Z[i] - v[1] * 46)))  # noqa: E731
        dx, dz = max(lados, key=lambda v: (round(livre(v) / 12), v[0] * (X[i] - cx) + v[1] * (Z[i] - cz)))
        r = 1.0
        tx, ty = X[i] + dx * 16, Z[i] + dz * 22 + 5
        anc = "middle" if abs(dx / r) < 0.45 else "start" if dx > 0 else "end"
        larg = len(nome) * 7.6
        tx = min(tx, W - 4 - larg) if anc == "start" else max(tx, larg + 4) if anc == "end" else min(max(tx, larg / 2 + 4), W - larg / 2 - 4)
        txt.append(f"<text x='{tx:.0f}' y='{ty:.0f}' text-anchor='{anc}'>{_e(nome)}</text>")
    return "".join(h + txt) + "</svg>"


def _equilibrio(res) -> str:
    diag = res["last"].diag
    nomes = {}
    for c in diag.corners:
        v = c.get("apex_kmh")
        cl = "lenta" if v < 120 else "media" if v < 170 else "rapida"
        nomes.setdefault(cl, []).append(diag.nomes.get(c["n"]) or f"curva {c['n']}")
    linhas, piores = [], []
    for cl, t in (("lenta", "Lentas"), ("media", "Médias"), ("rapida", "Rápidas")):
        cels = ""
        for ph in PHASES:
            cls, txt, f = _estado(diag.balance.get((ph, cl)), diag.os_rate.get((ph, cl)))
            cels += f"<td><span class='eq {cls}'>{txt}</span>" + (f"<svg width='76' height='6' aria-hidden='true' style='display:block;margin-top:4px'><rect width='76' height='6' rx='3' fill='#3a3846'/>"
                    f"<rect width='{8 + 68 * f:.0f}' height='6' rx='3' fill='var(--{'frente' if cls == 'f' else 'tras'})'/></svg>" if cls in ("f", "r") else "") + "</td>"
            if cls in ("f", "r"):
                piores.append((f, cls, ph, cl))
        linhas.append(f"<tr><td><b>{t}</b><small>{_e(_lista(nomes.get(cl, [])[:4]))}</small></td>{cels}</tr>")
    if piores:
        _, cls, ph, cl = max(piores)
        tit = f"{'A traseira foge' if cls == 'r' else 'O carro sai de frente'}, sobretudo { {'entrada': 'na entrada', 'meio': 'no meio', 'saida': 'na saída'}[ph]} {CL_TXT[cl]}"
    else:
        tit = "O carro está equilibrado"
    mapa = _mapa(res)
    tab = (f"<div class='rolar'><table><tr><th>Curvas</th><th>Entrada</th><th>Meio</th><th>Saída</th></tr>{''.join(linhas)}</table></div>"
           "<div class='legenda'><span><i style='background:var(--frente)'></i>sai de frente</span><span><i style='background:var(--tras)'></i>traseira foge</span>"
           "<span>Lentas até 120 km/h, rápidas acima de 170</span></div>")
    return f"<div class='cab'><h1>{tit}</h1></div>" + (f"<div class='dois'><div>{mapa}</div><div>{tab}</div></div>" if mapa else tab) + _aderencia(res)


def _aderencia(res) -> str:
    """Quanto da aderência se usa a meio de cada curva e de quem é a margem (setup/aderencia.py)."""
    ad = res.get("aderencia")
    if not ad:
        return ""
    if ad["falta"]:
        return f"<section class='ader'><h2>Aderência em cada curva: ainda não sei</h2><p class='calmo'>{_e(ad['falta'])}</p></section>"
    diag = res["last"].diag
    nomes = [diag.nomes.get(c["n"]) or f"Curva {c['n']}" for c in ad["curvas"]]
    for i, n in enumerate(list(nomes)):  # numa chicane as duas curvas têm o mesmo nome
        if nomes.count(n) > 1:
            iguais = [k for k, x in enumerate(nomes) if x == n]
            for q, k in enumerate(iguais, 1):
                nomes[k] = f"{n}, {q}.ª curva"
    foge = {"frente": ("f", "o carro sai de frente"), "traseira": ("r", "a traseira foge")}

    def linha(c, nome):
        cls, mal = foge.get(c["eq"], ("", ""))
        txt = {"conducao": "Condução: " + (c["causa"] or "ainda tens margem"), "setup": f"Setup: {mal}", "limite": "Já no teu máximo",
               "nao_sei": f"Não sei: {c['causa']}"}[c["tipo"]]
        return (f"<tr><td><b>{_e(nome)}</b><small>{c['kmh']:.0f} km/h</small></td><td class='usa'><i><u style='width:{100 * c['usa']:.0f}%'></u></i>"
                f"<span>{100 * c['usa']:.0f}%</span></td><td class='{cls if c['tipo'] == 'setup' else ''}'>{_e(txt)}</td></tr>")

    pares = sorted(((c, n) for c, n in zip(ad["curvas"], nomes) if c["usa"] is not None), key=lambda x: x[0]["usa"])
    if not pares:
        return ""
    ordem = [x for x in pares if x[0]["tipo"] in ("conducao", "setup")] + [x for x in pares if x[0]["tipo"] not in ("conducao", "setup")]
    n_c, n_s = (sum(c["tipo"] == t for c, _ in pares) for t in ("conducao", "setup"))
    em = lambda n: f"{n} curva{'s' if n > 1 else ''}"  # noqa: E731
    tit = (f"Podes ganhar em {em(n_c)} com a condução e em {em(n_s)} com o setup" if n_c and n_s else f"Podes ganhar em {em(n_c)} com a condução" if n_c else
           f"O setup está a prender-te em {em(n_s)}" if n_s else "Já usas quase toda a aderência que mostraste" if all(c["tipo"] == "limite" for c, _ in pares) else "Ainda não dá para dizer de quem é a margem")
    tab = lambda xs: f"<div class='rolar'><table>{''.join(linha(*x) for x in xs)}</table></div>"  # noqa: E731
    resto = [("A fundo, não precisam de mais", "fundo"), ("Ainda não sei", "nao_sei")]
    notas = [f"{t}: {_lista([n if k == 'fundo' else f'{n} ({c['causa']})' for c, n in zip(ad['curvas'], nomes) if c['tipo'] == k and c['usa'] is None])}." for t, k in resto
             if any(c["tipo"] == k and c["usa"] is None for c in ad["curvas"])]
    return (f"<section class='ader'><h2>{tit}</h2><p class='calmo'>Aderência usada a meio da curva. 100% é o máximo que já tiraste deste carro com este setup, não o limite do pneu.</p>"
            f"{tab(ordem[:8])}{f'<details class="saber"><summary>Ver as outras curvas</summary>{tab(ordem[8:])}</details>' if ordem[8:] else ''}"
            f"{''.join(f'<p class="nota calmo">{_e(t)}</p>' for t in notas)}</section>")


def _cor_temp(v, lo, hi) -> str:
    f = (v - lo) / max(hi - lo, 1)
    a, b, c = (150, 212, 240), (250, 226, 150), (255, 128, 96)
    p, q, k = (a, b, f * 2) if f < 0.5 else (b, c, f * 2 - 1)
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(p, q))


def _pneus(res) -> str:
    ty = (res.get("advice") or {}).get("tyres") or {}
    rows = {r["c"]: r for r in ty.get("rows", [])}
    if not ty.get("available") or not rows:
        return ("<div class='vazio'><h2>Ainda não há temperaturas dos pneus</h2>"
                "<p>O iRacing só as mostra quando entras nas boxes. Aparecem aqui da próxima vez que lá fores.</p></div>")
    temps = [r[k] for r in rows.values() for k in ("inner", "mid", "outer")]
    lo, hi = min(temps), max(temps)
    h = ["<svg viewBox='0 0 520 470' class='pneus' role='img' aria-label='Temperaturas e pressões dos quatro pneus'>",
         "<path d='M206 30H314L326 120V340L314 430H206L194 340V120Z' fill='#2a2933'/>"
         "<text class='c' x='260' y='22' text-anchor='middle'>frente</text>"]
    for c, (x, y) in {"lf": (40, 34), "rf": (330, 34), "lr": (40, 254), "rr": (330, 254)}.items():
        r = rows.get(c)
        if r is None:
            continue
        ks = ("outer", "mid", "inner") if c in ("lf", "lr") else ("inner", "mid", "outer")
        for i, k in enumerate(ks):
            h.append(f"<path d='{_faixa(x + i * 50, y, i)}' fill='{_cor_temp(r[k], lo, hi)}'/><text class='t' x='{x + i * 50 + 25}' y='{y + 82}' text-anchor='middle'>{r[k]:.0f}°</text>")
        for i, k in enumerate(ks):
            if k != "mid":
                h.append(f"<text class='c' x='{x + i * 50 + 25}' y='{y + 170}' text-anchor='middle'>{'dentro' if k == 'inner' else 'fora'}</text>")
        h.append(f"<text x='{x + 75}' y='{y + 192}' text-anchor='middle'>{_e(r['hot'])} a quente</text>")
    h.append("</svg>")
    folha = {pid: it for it in (res.get("completo") or {}).get("folha", []) for pid in it["pids"]}
    conc = []
    for tit, pid, cs in (("Camber à frente", "camber_lf", ("lf", "rf")), ("Camber atrás", "camber_lr", ("lr", "rr")), ("Pressão", "pressure_lf", ())):
        it = folha.get(pid)
        if it is None:
            continue
        val = f"passa de {_v(it['atual'])} para {_v(it['proposto'])}" if it["muda"] else f"fica em {_v(it['atual'])}"
        pq = re.split(r" (?:A quente chegaste|Os dois lados ficam iguais)", it["porque"])[0]  # as pressões a quente já estão no desenho
        conc.append(f"<div><h2>{tit} {_e(val)}</h2><p>{_e(pq)}</p></div>")
    difs = [r["spread"] for r in rows.values()]
    tit = ("Os pneus trabalham demais do lado de dentro" if max(difs) > 10 else "Os pneus trabalham demais do lado de fora" if min(difs) < 0 else "Os pneus estão a trabalhar bem")
    return (f"<div class='cab'><h1>{tit}</h1><p>O bom é o lado de dentro ficar até 10 °C mais quente do que o de fora.</p></div>"
            f"<div class='dois'>{''.join(h)}<div class='conc'>{''.join(conc)}</div></div>")


def _faixa(x, y, i) -> str:
    """Um terço do piso do pneu, com o canto de fora arredondado."""
    if i == 0:
        return f"M{x + 16} {y}H{x + 48}V{y + 150}H{x + 16}Q{x} {y + 150} {x} {y + 134}V{y + 16}Q{x} {y} {x + 16} {y}Z"
    if i == 2:
        return f"M{x + 2} {y}H{x + 34}Q{x + 50} {y} {x + 50} {y + 16}V{y + 134}Q{x + 50} {y + 150} {x + 34} {y + 150}H{x + 2}Z"
    return f"M{x + 1} {y}H{x + 49}V{y + 150}H{x + 1}Z"


ESTADO_ALT = {"muda": "Há alturas a mudar", "fica": "As alturas estão bem", "nao_sei": "Ainda não dá para concluir",
              "por_medir": "Ainda por medir com este setup"}


def _alturas(res) -> str:
    """Alturas reais em pista. Campos: res['alturas'] (mm; reta, curva, travagem) e res['aero_conjunto']."""
    a, cj = res.get("alturas") or {}, res.get("aero_conjunto") or {}
    diag = getattr(res.get("last"), "diag", None)
    if not a and getattr(diag, "aero", {}).get("available"):
        a = {"reta": {"frente": diag.aero["front_mm"], "tras": diag.aero["rear_mm"]}}
    zonas = [(k, t, alvo) for k, t, alvo in (("curva", "Nas curvas rápidas", "max_downforce"), ("reta", "Em reta", "min_drag"), ("travagem", "A travar", "")) if a.get(k)]
    if not zonas:
        return ("<div class='vazio'><h2>Ainda não há alturas medidas em pista</h2><p>A altura na garagem não é a que o carro tem a andar, porque o ar empurra-o para baixo. "
                "Quando houver leitura, vês aqui a altura real à frente e atrás e se está na faixa certa.</p></div>")
    alvos = res["spec"].get("targets", {})
    desenhos = []
    for k, t, alvo in zonas:
        z, al = a[k], alvos.get(alvo) or {}
        desenhos.append(_lado(z, al, t))
    # as alturas em reta e em curva já estão nos desenhos
    viu = "".join(f"<li>{_e(x)}</li>" for x in cj.get("viu", []) if not x.startswith(("Em reta (", "Nas curvas rápidas, ")))
    toque = f"<p>A frente vai a menos de 2 mm do chão em {_n(a['toque_pct'], 1)}% do tempo.</p>" if (a.get("toque_pct") or 0) >= 0.5 else ""
    tit = cj.get("titulo") or ESTADO_ALT.get(cj.get("estado"), "A altura real do carro em pista")
    return (f"<div class='cab'><h1>{_e(tit)}</h1>{f'<p>{_e(cj.get('porque'))}</p>' if cj.get('porque') else ''}</div>"
            f"<div class='dois'><div class='conc'>{''.join(desenhos)}</div><div class='conc'>{f'<ul class="lista-m">{viu}</ul>' if viu else ''}{toque}</div></div>")


def _lado(z, al, titulo) -> str:
    """Carro de lado, com a altura à frente e atrás em escala aumentada e a faixa certa por baixo de cada eixo."""
    k, chao = 1.0, 172
    yf, yr = chao - z["frente"] * k, chao - z["tras"] * k
    tol = al.get("tol_mm", 0)
    vel = f", a {z['kmh']:.0f} km/h" if z.get("kmh") else ""
    h = [f"<svg viewBox='0 0 560 236' class='lado' role='img' aria-label='{_e(titulo)}: frente {_n(z['frente'], 0)} mm, trás {_n(z['tras'], 0)} mm'>",
         f"<text x='0' y='18'>{_e(titulo)}<tspan class='c'>{vel}</tspan></text>"]
    for x, m in ((92, al.get("front_rh_mm")), (468, al.get("rear_rh_mm"))):
        if m:
            h.append(f"<rect x='{x - 46}' y='{chao - (m + tol) * k:.1f}' width='92' height='{max(2 * tol * k, 4):.1f}' fill='var(--bom)' opacity='.75'/>")
    h.append(f"<path d='M40 {yf:.1f}L520 {yr:.1f}L522 {yr - 40:.1f}Q470 {yr - 52:.1f} 420 {yr - 56:.1f}Q340 {yr - 92:.1f} 262 {(yf + yr) / 2 - 92:.1f}Q214 {yf - 78:.1f} 176 {yf - 50:.1f}Q90 {yf - 44:.1f} 44 {yf - 20:.1f}Z' fill='#35333f' stroke='#75717f' stroke-width='2'/>"
             f"<path d='M196 {yf - 54:.1f}Q226 {yf - 78:.1f} 262 {(yf + yr) / 2 - 82:.1f}Q320 {yr - 82:.1f} 372 {yr - 60:.1f}Z' fill='#1d1c24'/>"
             f"<path d='M486 {yr - 46:.1f}V{yr - 78:.1f}M462 {yr - 80:.1f}H526' stroke='#75717f' stroke-width='6'/>"
             f"<path d='M0 {chao}H560' stroke='var(--calmo)' stroke-width='2'/>")
    for x, y, v, m, e in ((92, yf, z["frente"], al.get("front_rh_mm"), "frente"), (468, yr, z["tras"], al.get("rear_rh_mm"), "tras")):
        ok = m and abs(v - m) <= tol
        h.append(f"<path d='M{x} {y:.1f}V{chao}' stroke='var(--{e})' stroke-width='5'/><text x='{x}' y='200' text-anchor='middle' style='fill:var(--{e})'>{_n(v, 0, ' mm')}</text>")
        if m:
            h.append(f"<text class='c' x='{x}' y='222' text-anchor='middle'>{'na faixa certa' if ok else f'certo: {m - tol:.0f} a {m + tol:.0f} mm'}</text>")
    if z.get("equilibrio_pct"):
        h.append(f"<text class='c' x='280' y='200' text-anchor='middle'>{_n(z['equilibrio_pct'], 1)}% do apoio à frente</text>")
    return "".join(h) + "</svg>"


AMORT = {("frente", "comp_rapida"): "A frente a subir o corretor", ("frente", "ext_rapida"): "A frente a descer do corretor",
         ("tras", "comp_rapida"): "A traseira a subir o corretor", ("tras", "ext_rapida"): "A traseira a descer do corretor",
         ("frente", "comp_lenta"): "A frente a mergulhar", ("tras", "ext_lenta"): "A traseira a levantar"}


def _amortecedores(res) -> str:
    """Duros ou macios demais, medido na telemetria (setup/amortecedores.py)."""
    am = (res.get("completo") or {}).get("amortecedores") or {}
    if not am.get("linhas"):
        return (f"<div class='vazio'><h2>{_e(am.get('titulo') or 'Ainda não medi os amortecedores')}</h2>"
                f"<p>{_e(am.get('porque') or 'Faz algumas voltas com a telemetria ligada (Alt+L) e sai do carro.')}</p></div>")
    blocos = []
    for sit, tit in (("corretores", "Nos corretores"), ("travagem", "A travar")):
        ls = "".join(f"<tr><td>{AMORT[(x['eixo'], x['nome'])]}</td><td class='n {'res' if x['fora'] else ''}'>"
                     f"{ {'duro': 'dura demais', 'macio': 'macia demais', 'bem': 'bem', 'nao_sei': 'ainda não sei'}[x['estado']]}</td></tr>"
                     for x in am["linhas"] if x["situacao"] == sit)
        blocos.append(f"<div><h2>{tit}</h2><table>{ls}</table></div>")
    fim = " A mudança a fazer está no ecrã Afinar." if am["mudar"] else ""
    return (f"<div class='cab'><h1>{_e(am['titulo'])}</h1><p>{_e(am['porque'])}{fim}</p></div><div class='dois'>{''.join(blocos)}</div>")


def _nome_reta(row, diag):
    corner, _ = _corner_before(row["start_m"], diag)
    return f"Reta depois de {diag.onde([corner])}" if corner else f"Reta aos {row['start_m']:.0f} m"


def _asa_a_seguir(res):
    """Se o carro perde nas retas por arrasto, o que mudar a seguir (com valor válido)."""
    rows = [r for r in res["straight"]["rows"] if r["cause"] in ("carro", "carro e condução")]
    if not rows:
        return ""
    params, table, lim = res["params"], res["table"], res["last"].diag.speed.get("limiter_s_per_lap")
    if _ok(lim) and lim > 0.3:
        gs = params.get("gear_stack")
        tgt = table.target(gs, +1)[0] if gs else None
        return (f"Bates no limitador {_n(lim, 1)} s por volta: a caixa é curta. " +
                (f"A seguir experimenta a relação de caixa {tgt.text or tgt.raw}." if tgt else "A seguir experimenta uma relação de caixa mais longa."))
    wing = params.get("wing")
    vals = [t for t in (table.target(wing, k)[0] for k in (-1, 1)) if t is not None and t.num is not None and wing.value.num is not None and t.num < wing.value.num] if wing else []
    if not wing:
        return "O carro tem arrasto a mais. Neste carro não há asa para baixar: vê as alturas."
    return (f"O carro tem arrasto a mais. A seguir experimenta menos asa ({_v(wing.value.raw)} para {_v(vals[0].raw)})" if vals else
            f"O carro tem arrasto a mais. A seguir experimenta 1 clique a menos de asa (agora {_v(wing.value.raw)})") + ": ganhas velocidade, mas a traseira fica mais solta nas curvas rápidas."


def _retas(res) -> str:
    cmp, diag = res.get("straight") or {}, res["last"].diag
    if not cmp.get("available"):
        return ("<div class='vazio'><h2>Ainda não há outros carros para comparar</h2>"
                "<p>Conduz numa sessão com carros da tua classe e a app compara a tua velocidade com a deles, sem contar as voltas em que vais no vácuo.</p></div>")
    rows = cmp["rows"]
    mas = sorted([r for r in rows if r["verdict"] != "igual ou melhor"], key=lambda r: r["gap_end"])
    quem = "carros iguais ao teu" if cmp["pool"] == "mesmo carro" else "carros da tua classe"
    seg = _asa_a_seguir(res)
    tit = "Nas retas és tão rápido como os outros" if not mas else f"Perdes velocidade em {len(mas)} {'reta' if len(mas) == 1 else 'retas'}"
    h = [f"<div class='cab'><h1>{tit}</h1><p>{_e(seg) + ' ' if seg else ''}Comparado com {cmp['n_cars']} {quem} nesta sessão, sem aspiração.</p></div>"]
    causa = {"carro": "é o setup", "condução": "é a saída da curva"}
    for r in (mas or sorted(rows, key=lambda r: -r["ref_end"]))[:4]:
        topo, lo = max(r["ref_end"], r["my_end"]), min(r["ref_end"], r["my_end"]) * 0.85
        w = lambda v: (v - lo) / (topo - lo) * 100  # noqa: E731
        c = f", {causa.get(r['cause'], 'setup e saída da curva')}" if r in mas else ""
        h.append(f"<div class='reta'><div class='q'><span>{_e(_nome_reta(r, diag) + c)}</span><span>{_n(r['gap_end'], 0, ' km/h')}</span></div>"
                 f"<div class='b'><span>Tu</span><i class='eu' style='width:{w(r['my_end']):.0f}%'></i><span>{r['my_end']:.0f} km/h</span>"
                 f"<span>Outros</span><i style='width:{w(r['ref_end']):.0f}%'></i><span>{r['ref_end']:.0f} km/h</span></div></div>")
    return "".join(h)


def _de_outro(res, tipos) -> str:
    """O que a volta de outro piloto acrescenta a este ecrã; vazio se não houver nada que se repita."""
    diag = res["last"].diag if res.get("last") else None
    cmp = getattr(diag, "referencia", None)
    if not cmp or cmp.get("erro"):
        return ""
    notas = [f"<b>{_e(s['titulo'])}.</b> {_e(s['texto'])}" for s in sinais_setup(cmp) if s["tipo"] in tipos]
    if "apoio" in tipos:
        notas += [f"<b>{_e(_maiuscula(diag.onde(s.corners)))}: é da entrada, não do setup.</b> {_e(_maiuscula(s.driver_cause))}." for s in diag.symptoms if getattr(s, "pela_referencia", False)]
    return f"<ul class='de-outro'>{''.join(f'<li>{n}</li>' for n in notas)}</ul>" if notas else ""


def _garage61(res) -> str:
    """Ligação à Garage 61, fechada até alguém precisar. Só dentro da app; o token nunca passa pelo relatório."""
    alvo = f"data-carro='{_e(res['car'])}' data-pista='{_e(res['track'])}'"
    cmp = getattr(res["last"].diag, "referencia", None) if res.get("last") else None
    estado = _e(cmp["erro"]) if cmp and cmp.get("erro") else ("A usar uma volta de outro piloto nesta pista." if cmp else "")
    tira = f"<button data-tira-ref {alvo}>Deixar de usar</button>" if cmp and (cmp.get("info") or {}).get("origem") != "garage61" else ""
    return ("<details class='saber' data-so-app hidden><summary>Garage 61</summary><p>A app usa voltas de pilotos mais rápidos para perceber melhor o que é do carro e o que é teu.</p>"
            f"{f'<p>{estado} {tira}</p>' if estado else ''}<div class='g61' data-g61></div>"
            f"<label class='bot-ref'>Dar uma volta em ficheiro (CSV)<input type='file' accept='.csv,text/csv' data-ref {alvo}></label><p data-ref-msg role='status'></p></details>")


def _pg_carro(res) -> str:
    falta = f"<div class='vazio'><h2>Ainda não há voltas que cheguem</h2><p>Conduz com o mesmo setup e a app mostra aqui o que o carro faz em cada curva.</p></div>"
    tem = res.get("last") is not None
    temas = [("eq", "Equilíbrio", _de_outro(res, ("apoio", "mecanica")) + _equilibrio(res) if tem else falta), ("pn", "Pneus", _pneus(res)), ("al", "Alturas", _alturas(res)), ("am", "Amortecedores", _amortecedores(res)), ("re", "Retas", _de_outro(res, ("arrasto", "tudo")) + _retas(res) if tem else falta)]
    return ("<div data-grupo><div class='temas' role='tablist'>" +
            "".join(f"<button role='tab' data-abre='{k}' aria-selected='{'false' if i else 'true'}'>{t}</button>" for i, (k, t, _) in enumerate(temas)) + "</div>" +
            "".join(f"<div data-painel='{k}'{' hidden' if i else ''}>{c}</div>" for i, (k, _, c) in enumerate(temas)) + f"</div>{_garage61(res)}")


# -- testes ------------------------------------------------------------------------------
def _grafico_voltas(stints) -> str:
    grupos = [(s, [l.lap_time for l in s.laps if l.meta.get("valid", True)]) for s in stints]
    grupos = [(s, t) for s, t in grupos if t][-7:]
    if not grupos:
        return ""
    todos = [t for _, ts in grupos for t in ts]
    lo, hi = min(todos), min(max(todos), statistics.median(todos) + 2.5)
    passo = next(p for p in (0.1, 0.2, 0.5, 1.0, 2.0) if (hi - lo) / p <= 6 or p == 2.0)
    lo, hi = math.floor(lo / passo) * passo, math.ceil(hi / passo) * passo + 1e-6
    W, H, esq, topo, base = 1160, 320, 84, 34, 46
    y = lambda t: topo + (hi - min(t, hi)) / (hi - lo) * (H - topo - base)  # noqa: E731  mais rápido fica em baixo
    h = [f"<svg viewBox='0 0 {W} {H}' class='voltas-g' role='img' aria-label='Tempo de cada volta limpa, por setup'>"]
    t = lo
    while t <= hi:
        h.append(f"<path class='g' d='M{esq} {y(t):.1f}H{W}'/><text x='{esq - 12}' y='{y(t) + 5:.1f}' text-anchor='end'>{_lap(t)[:-2]}</text>")
        t += passo
    larg = (W - esq) / len(grupos)
    cargas = [carga(s) for s, _ in grupos]
    sabidas = [q for q in cargas if q is not None]
    difere = bool(sabidas) and max(sabidas) - min(sabidas) > CARGA_L  # tempos com pesos diferentes: diz-se ao pé de cada um
    for i, (s, ts) in enumerate(grupos):
        x0 = esq + i * larg + larg * 0.14
        dx = min(34, larg * 0.72 / max(len(ts) - 1, 1))
        med = statistics.median(sorted(l.lap_time for l in voltas_usadas(s.laps)))
        fim = x0 + max(dx * (len(ts) - 1), 40)
        h.append(f"<g{' class=ult' if i == len(grupos) - 1 else ''}>" + "".join(f"<circle cx='{x0 + k * dx:.1f}' cy='{y(v):.1f}' r='6.5'><title>{_lap(v)}</title></circle>" for k, v in enumerate(ts)) +
                 f"<path class='med' d='M{x0 - 10:.1f} {y(med):.1f}H{fim + 10:.1f}'/></g>"
                 f"<text class='v' x='{x0 - 10:.1f}' y='18'>{_lap(med)}</text>")
        c = s.cond.get("track_c")
        rot = "setup atual" if i == len(grupos) - 1 else f"setup {i + 1}"
        h.append(f"<text x='{x0 - 10:.1f}' y='{H - 14}'>{rot}{(f', {c:.0f} °C' if difere else f', pista {c:.0f} °C') if _ok(c) else ''}{f', {cargas[i]:.0f} L' if difere and cargas[i] is not None else ''}</text>")
    return "".join(h) + "</svg>"


def _pg_testes(res) -> str:
    hist = res["history"]
    graf = _grafico_voltas(res["stints"])
    if not hist:
        return (f"<div class='cab'><h1>Ainda não mudaste nada</h1><p>Quando mudares o setup e conduzires, a comparação aparece aqui.</p></div>{graf}")
    linhas = []
    for ev in reversed(hist[-6:]):
        cls, txt = _resultado(ev)
        mud = _juntas(ev["changes"])
        lis = "".join(f"<li>{_e(_nome(p, params=res['params']))} {_e(_v(a))} para {_e(_v(b))}</li>" for p, a, b in mud[:7])
        lis += f"<li class='calmo'>e mais {len(mud) - 7}</li>" if len(mud) > 7 else ""
        d = ev.get("delta")
        dt = f"{'+' if d > 0 else '−'}{_n(abs(d), 2)} s" if d is not None else "–"
        ca, cb = (ev.get("cond_before") or {}), (ev.get("cond_after") or {})
        nota = ""
        if ev.get("incomparavel"):
            nota = ev["incomparavel"]
        elif ev.get("revert"):
            nota = "Volta ao valor anterior."
        elif not cls:
            if (ev.get("why") or "").startswith("Condições"):
                nota = f"A pista mudou de {ca['track_c']:.0f} para {cb['track_c']:.0f} °C." if _ok(ca.get("track_c")) and _ok(cb.get("track_c")) and ca.get("wet") == cb.get("wet") else "Um foi em seco e o outro em molhado."
            elif d is None:
                nota = "Ainda não há voltas limpas dos dois lados, com os pneus quentes."
            else:
                nota = "A diferença ainda é menor do que a variação normal das tuas voltas."
        if len(mud) > 1 and cls:
            nota = f"{nota} Vale para as {len(mud)} mudanças juntas, não para cada uma.".strip()
        linhas.append(f"<tr><td><ul class='lista-m'>{lis or '<li>Nada</li>'}</ul></td><td class='n'><b>{dt}</b></td><td><span class='res {cls}'>{txt}</span>{f'<small>{_e(nota)}</small>' if nota else ''}</td></tr>")
    return (f"<div class='cab'><h1>O que cada setup fez ao teu tempo</h1><p>Cada ponto é uma volta limpa e o traço é o teu ritmo com esse setup. Mais abaixo é mais rápido.</p></div>{graf}"
            f"<div class='rolar'><table><tr><th>O que mudaste, do mais recente para trás</th><th class='n'>Tempo por volta</th><th style='padding-left:28px'>Resultado</th></tr>"
            f"{''.join(linhas).replace('</td><td><span', '</td><td style=padding-left:28px><span')}</table></div>")


# -- página ---------------------------------------------------------------------------------
def estilo(fonte: str | None = None) -> str:
    """CSS da app. fonte: endereço da letra; sem ele vai dentro do ficheiro, para o relatório abrir sozinho."""
    if fonte is None:
        fonte = "data:font/woff2;base64," + base64.b64encode((UI / "saira.woff2").read_bytes()).decode()
    face = f"@font-face{{font-family:Saira;src:url('{fonte}') format('woff2');font-weight:100 900;font-stretch:50% 125%;font-display:block}}"
    return face + (UI / "estilo.css").read_text(encoding="utf-8")


def _chave(r) -> str:
    return f"{r['car']}|{r['track']}|{r.get('tipo', '')}"


def estado(res, ag) -> str:
    """Em que ponto está o setup, em poucas palavras (para a lista de setups)."""
    n = len(ag["itens"])
    if n:
        return "1 mudança por fazer" if n == 1 else f"{n} mudanças por fazer"
    if ag.get("pronto") and res.get("sente") == "bem":
        return "Confortável, fica assim"
    if ag.get("pronto"):
        o = (res.get("completo") or {}).get("objetivo") or {}
        return "Pronto, falta confirmar" if o.get("tipo") in ("corrida", "endurance") and not o.get("evoluiu") else "Pronto"
    return "Ainda sem voltas limpas" if res.get("last") is None else "Setup afinado" if (res.get("advice") or {}).get("parado") else "A medir"


def tracado(res) -> dict | None:
    """O desenho da pista numa linha, deitado, pela volta mais rápida: {'d', 'w', 'h'}."""
    voltas = [l for s in res.get("stints") or [] for l in s.laps if l.meta.get("valid", True) and {"x", "z", "dist"} <= set(l.data)]
    if not voltas:
        return None
    l = min(voltas, key=lambda q: q.lap_time)
    g = np.linspace(l.data["dist"][0], l.data["dist"][-1], 240)
    x, z = np.interp(g, l.data["dist"], l.data["x"]), np.interp(g, l.data["dist"], l.data["z"])
    if np.ptp(z) > np.ptp(x):
        x, z = z, -x
    k = 200 / max(np.ptp(x), 1)
    pts = zip((x - x.min()) * k + 8, (z.max() - z) * k + 8)
    return {"d": "M" + "L".join(f"{a:.1f} {b:.1f}" for a, b in pts) + "Z", "w": 216, "h": round(float(np.ptp(z)) * k + 16)}


def _melhor(res) -> float | None:
    ts = [l.lap_time for s in res.get("stints") or [] for l in s.laps if l.meta.get("valid", True)]
    return min(ts) if ts else None


def _faixa_topo(res, todas, demo) -> str:
    """A faixa com a cor do tipo: que setup é este, sempre à vista, e a saída para os outros."""
    nome, volta_a = curto(res["track"])
    o = (res.get("completo") or {}).get("objetivo") or {}
    m, t = tracado(res), _melhor(res)
    c = (res["stints"][-1].cond if res.get("stints") else res.get("cond")) or {}
    cond = f"Pista a {c['track_c']:.0f} °C, {'molhado' if c.get('wet') else 'seco'}" if _ok(c.get("track_c")) else ""
    ops = "".join(f"<option value='{_e(_chave(r))}'{' selected' if r is res else ''}>{_e(', '.join(x for x in (curto(r['track'])[0], r['car'], TIPOS.get(r.get('tipo', ''), '')) if x))}</option>" for r in todas)
    outros = f"<select data-so-ficheiro aria-label='Outro setup' data-sessao>{ops}</select>" if len(todas) > 1 else "<span data-so-ficheiro>Driver DNA</span>"
    seps = "".join(f"<button role='tab' data-ir='{k}' aria-selected='false'>{x}</button>" for k, x in ECRAS)
    mapa = f"<svg class='pista' viewBox='0 0 {m['w']} {m['h']}' aria-hidden='true'><path d='{m['d']}'/></svg>" if m else ""
    return (f"<header class='faixa-s'><div class='dentro'><div class='quem'><button class='todos' data-so-app data-todos hidden>Todos os setups</button>{outros}"
            f"<h1>{_e(nome)}{f' <small>{_e(volta_a)}</small>' if volta_a else ''}</h1><p>{_e(res['car'])}</p></div>{mapa}"
            f"<div class='feito'><b>{_e('Exemplo' if demo else o.get('nome') or 'Tipo por escolher')}</b>{f'<p>{_e(cond)}</p>' if cond else ''}"
            + ("<p>Não são voltas tuas</p>" if demo else f"<p class='melhor'>Melhor volta <b>{_lap(t)}</b></p>" if t else "") +
            f"</div></div></header><div class='barra'><nav class='seps' role='tablist' aria-label='Ecrãs'>{seps}</nav><p class='vivo' data-vivo role='status'></p></div>")


def _sessao(res, todas, demo) -> str:
    if demo:
        res = {**res, "pergunta": ""}  # não são voltas do piloto
    ag = agora(res)
    pags = {"agora": lambda: _pg_agora(res, ag), "folha": lambda: _pg_folha(res, ag), "afinar": lambda: _pg_afinar(res, ag), "carro": lambda: _pg_carro(res), "testes": lambda: _pg_testes(res)}
    return (f"<div class='sessao {_e(res.get('tipo') or 'sem-tipo')}' data-chave='{_e(_chave(res))}'{'' if res is todas[0] else ' hidden'}>{_faixa_topo(res, todas, demo)}<main>" +
            "".join(f"<section data-ecra='{k}'{' hidden' if k != 'agora' else ''}>{f()}</section>" for k, f in pags.items()) + "</main></div>")


def documento(results: list, demo: bool = False) -> str:
    corpo = "".join(_sessao(r, results, demo) for r in results) or (
        "<main><div class='vazio'><h2>Ainda não há voltas</h2><p>Entra em pista no iRacing com a app aberta.</p></div></main>")
    return ("<!DOCTYPE html><html lang='pt-PT'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>Driver DNA, setup</title><style>{estilo()}</style></head><body>{corpo}"
            f"<script>{(UI / 'relatorio.js').read_text(encoding='utf-8')}</script></body></html>")


def sem_voltas(car, track, cond, params, table, arranque, completo, aero=None, tipo="") -> dict:
    """Carro ou pista ainda sem voltas: os mesmos ecrãs, só com o que se sabe pela garagem e pelo tempo que faz."""
    return {"car": car, "track": track, "tipo": tipo, "cond": cond, "spec": table.spec, "table": table, "stints": [], "last": None, "advice": None, "history": [],
            "params": params, "straight": {}, "arranque": arranque, "completo": completo, "alturas": None, "aero_conjunto": aero}


def render(results: list, out_dir: Path, demo: bool = False) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    results = sorted((r for r in results if r.get("stints")), key=lambda r: r["stints"][-1].start, reverse=True)  # a sessão mais recente primeiro
    path = out_dir / "driver-dna-setup.html"
    path.write_text(documento(results, demo), encoding="utf-8")
    ficha = {_chave(r): {"estado": estado(r, agora(r)), "mapa": tracado(r)} for r in results}  # para a lista de setups da app
    path.with_suffix(".json").write_text(json.dumps(ficha, ensure_ascii=False), encoding="utf-8")
    return path
