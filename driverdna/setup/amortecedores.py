"""Amortecedores: duros ou macios demais, medido na telemetria do próprio carro.

O histograma de velocidades (Penske, Segers) só diz se um lado está duro em relação ao outro.
Aqui mede-se o amortecimento em si. A força da suspensão de um eixo é a massa que ele leva vezes a
aceleração do carro por cima dele, por isso, com os canais do .ibt:

    aceleração por cima do eixo = k * curso + c * velocidade do amortecedor

Uma regressão dá k e c, e o amortecimento vem como fração do crítico (1 = o carro volta ao sítio sem
balançar): c / (2 * raiz(k)). Separa-se compressão e extensão, lenta (o carro a mergulhar e a levantar,
na travagem) e rápida (corretores e lombas). Não é preciso saber a massa nem as molas. A relação entre a
roda e o amortecedor não vem no jogo: conta como 1, o que dá um erro de uns 15%.

Só se muda alguma coisa com duas provas: o valor medido está fora do normal E o carro perde-se nessa
situação nas voltas do piloto.
"""

from __future__ import annotations

import math

import numpy as np

from .params import from_raw_dict

CANAIS = ("LFshockVel", "RFshockVel", "LRshockVel", "RRshockVel", "VertAccel", "PitchRate", "LongAccel")
BASES = ("lsc", "hsc", "lsr", "hsr", "bump_stiff", "rebound")
HZ = 60
# O iRacing (Commodore's Garage 22 e 29) põe a passagem de lenta a rápida entre 50 e 76 mm/s.
RAPIDA_MS = 0.06
MIN_S = 40  # segundos de pista: com menos, a conta não é de fiar
PANCADA_MS = 0.15  # corretor ou lomba a sério: o piso normal quase nunca lá chega
MIN_PANCADAS = 60  # amostras acima de PANCADA_MS para medir a parte rápida (1 s)
R2_MIN = 0.6
MIN_TOQUES = 8
CORRETORES_MAU, TRAVAGEM_MAU = 0.3, 0.25  # os mesmos limiares do advisor
PASSO = 2  # cliques de cada vez (a Penske manda 1 a 2 na rápida e 2 a 4 na lenta)

# Fração do crítico que se considera normal. As fontes (Kasprzak 0,5-0,7; Nowlan 0,5-0,7 na lenta e 0,3-0,4 na
# rápida; Woods e Jawad 0,2-0,5 em compressão e o triplo em extensão) não concordam, por isso as faixas são
# largas e provisórias: a confirmar com voltas reais.
NORMAL = {"comp_lenta": (0.2, 1.0), "ext_lenta": (0.35, 1.5), "comp_rapida": (0.1, 0.6), "ext_rapida": (0.15, 0.9)}
SITUACAO = {"comp_rapida": "corretores", "ext_rapida": "corretores", "comp_lenta": "travagem", "ext_lenta": "travagem"}
# A travar, a frente comprime e a traseira estende; o contrário não acontece nessa situação.
USA = [("frente", "comp_rapida"), ("frente", "ext_rapida"), ("tras", "comp_rapida"), ("tras", "ext_rapida"), ("frente", "comp_lenta"), ("tras", "ext_lenta")]
AJUSTE = {"comp_lenta": ("lsc", "bump_stiff"), "ext_lenta": ("lsr", "rebound"), "comp_rapida": ("hsc", "bump_stiff"), "ext_rapida": ("hsr", "rebound")}
NOME = {"comp_lenta": "Compressão lenta", "ext_lenta": "Extensão lenta", "comp_rapida": "Compressão rápida", "ext_rapida": "Extensão rápida"}
EIXO = {"frente": "à frente", "tras": "atrás"}


# -- medir -------------------------------------------------------------------------
def _sem_media(x: np.ndarray) -> np.ndarray:
    """Tira o que muda devagar (gravidade, apoio, subidas): fica o movimento da suspensão."""
    return x - np.convolve(x, np.ones(HZ) / HZ, "same")


def _trocos(d: dict) -> list[slice]:
    ok = np.asarray(d["IsOnTrack"], bool) & (np.asarray(d["PlayerTrackSurface"]) == 3) & (np.asarray(d["Speed"]) * 3.6 > 60)
    lim = np.flatnonzero(np.diff(np.concatenate([[0], ok.astype(int), [0]])))
    return [slice(a, b) for a, b in zip(lim[::2], lim[1::2]) if b - a >= 4 * HZ]


def _linhas(d: dict, tr: slice, eixo: str, entre_eixos: float, picada: int) -> tuple[np.ndarray, np.ndarray]:
    """(colunas, aceleração por cima do eixo) de um troço seguido em pista."""
    f = lambda k: np.asarray(d[k][tr], float)  # noqa: E731
    vs = [f(f"{c}shockVel") for c in (("LF", "RF") if eixo == "frente" else ("LR", "RR"))]
    v = (vs[0] + vs[1]) / 2
    curso = np.concatenate([[0.0], np.cumsum((v[1:] + v[:-1]) / 2)]) / HZ
    parte = lambda g: (g(vs[0]) + g(vs[1])) / 2  # noqa: E731  cada roda passa no corretor a seu tempo
    r = RAPIDA_MS
    cols = [curso, parte(lambda x: np.clip(x, 0, r)), parte(lambda x: np.clip(x, -r, 0)),
            parte(lambda x: np.maximum(x - r, 0)), parte(lambda x: np.minimum(x + r, 0)), f("LongAccel"), f("Speed") ** 2]
    a = f("VertAccel") + picada * (1 if eixo == "tras" else -1) * entre_eixos / 2 * np.gradient(f("PitchRate")) * HZ
    corta = slice(HZ // 2, -HZ // 2)
    return np.column_stack([_sem_media(c)[corta] for c in cols]), _sem_media(a)[corta]


def _ajusta(A: np.ndarray, y: np.ndarray) -> tuple[list, float]:
    """([comp. lenta, ext. lenta, comp. rápida, ext. rápida] em fração do crítico, r²)."""
    esc = np.std(A, axis=0)
    esc[esc < 1e-12] = 1.0  # canal parado
    co = np.linalg.lstsq(A / esc, y, rcond=None)[0] / esc
    r2 = 1 - float(np.sum((y - A @ co) ** 2)) / max(float(np.sum(y ** 2)), 1e-12)
    k, c = co[0], co[1:5]
    if k < 0:  # o canal conta ao contrário (positivo a estender): troca-se compressão com extensão
        k, c = -k, -c[[1, 0, 3, 2]]
    return [float(x / (2 * math.sqrt(k))) if k > 1 else math.nan for x in c], r2


def medir(d: dict, entre_eixos: float = 2.7) -> dict | None:
    """{"frente"/"tras": {comp_lenta, ext_lenta, comp_rapida, ext_rapida}} em fração do crítico; None se não der para confiar.

    Um valor só fica se as duas metades da saída disserem o mesmo; senão é None."""
    if not all(k in d for k in (*CANAIS, "Speed", "IsOnTrack", "PlayerTrackSurface")):
        return None
    trocos = _trocos(d)
    if sum(t.stop - t.start for t in trocos) < MIN_S * HZ:
        return None
    melhor = None
    for picada in (1, -1):  # o sinal do PitchRate não vem documentado: o certo é o que explica melhor o movimento
        out = {}
        for eixo in ("frente", "tras"):
            A, y = (np.concatenate(x) for x in zip(*(_linhas(d, t, eixo, entre_eixos, picada) for t in trocos)))
            out[eixo] = (A, y, *_ajusta(A, y))
        pior = min(out[e][3] for e in out)
        if melhor is None or pior > melhor[0]:
            melhor = (pior, out)
    if melhor[0] < R2_MIN:
        return None
    med = {"r2": round(melhor[0], 2)}
    for eixo, (A, y, z, _) in melhor[1].items():
        bloco = (np.arange(len(y)) // (10 * HZ)) % 2
        m1, m2 = (_ajusta(A[bloco == b], y[bloco == b])[0] for b in (0, 1))
        rapidas = [int((np.abs(np.asarray(d[c], float)) > PANCADA_MS).sum()) for c in (("LFshockVel", "RFshockVel") if eixo == "frente" else ("LRshockVel", "RRshockVel"))]
        med[eixo] = {}
        for nome, v, a, b in zip(("comp_lenta", "ext_lenta", "comp_rapida", "ext_rapida"), z, m1, m2):
            certo = math.isfinite(v) and abs(a - b) <= max(0.15, 0.35 * abs(v)) and (nome.endswith("lenta") or min(rapidas) >= MIN_PANCADAS)
            med[eixo][nome] = round(max(v, 0.0), 2) if certo else None
    return med if any(v is not None for e in ("frente", "tras") for v in med[e].values()) else None


# -- decidir -----------------------------------------------------------------------
def _estado(nome: str, v: float | None) -> tuple[str, float]:
    """('duro' | 'macio' | 'bem' | 'nao_sei', quantas vezes fora da faixa)."""
    if v is None:
        return "nao_sei", 0.0
    lo, hi = NORMAL[nome]
    return ("duro", v / hi) if v > hi else ("macio", lo / max(v, 0.01)) if v < lo else ("bem", 0.0)


def _sintomas(diag) -> dict:
    """{situação: frase} do que o carro faz mal nas voltas do piloto."""
    out = {}
    if diag is None:
        return out
    k, b = diag.kerbs or {}, (diag.braking or {}).get("entry_os_rate")
    if k.get("available") and k.get("hits", 0) >= MIN_TOQUES and k.get("upset_rate", 0) > CORRETORES_MAU:
        out["corretores"] = f"o carro perde-se em {k['upset_rate'] * 100:.0f}% das passagens com pancada na suspensão"
    if b is not None and math.isfinite(b) and b > TRAVAGEM_MAU:
        out["travagem"] = f"a traseira foge em {b * 100:.0f}% das travagens"
    return out


def _clique(eixo, nome, estado, params, table) -> tuple[dict | None, str]:
    """(mudança, motivo de não haver)."""
    from .setup_completo import _cliques

    sentido, efeito = ("undamping", "menos amortecimento") if estado == "duro" else ("damping", "mais amortecimento")
    p = next((params[pid] for b in AJUSTE[nome] if (pid := f"{b}_{eixo[0]}".replace("_t", "_r")) in params), None)
    if p is None or p.value is None:
        return None, "neste carro não encontro esse ajuste na garagem"
    m = {"pid": p.pid, "nome": f"{NOME[nome]} ({'frente' if eixo == 'frente' else 'trás'})", "de": p.value.raw}
    s = _cliques(table, p.pid, sentido)
    if s is None:
        return {**m, "para": efeito, "nota": "sentido por confirmar"}, ""
    for n in range(PASSO, 0, -1):
        tgt, nota = table.target(p, s * n)
        if tgt is not None:
            return {**m, "para": tgt.raw, "nota": nota}, ""
    return None, "esse ajuste já está no limite do jogo"


def _linhas_medidas(med: dict) -> list[dict]:
    out = []
    for eixo, nome in USA:
        v = med[eixo][nome]
        est, fora = _estado(nome, v)
        out.append({"eixo": eixo, "nome": nome, "situacao": SITUACAO[nome], "valor": v, "estado": est, "fora": fora})
    return out


def decide(med: dict | None, diag, params: dict, table) -> dict:
    """{"estado": "muda" | "fica" | "por_medir" | "nao_sei", "titulo", "porque", "linhas", "mudar", "situacao"}. No máximo uma mudança."""
    def res(estado, titulo, porque, linhas=(), mudar=(), situacao=""):
        return {"estado": estado, "titulo": titulo, "porque": porque, "linhas": list(linhas), "mudar": list(mudar), "situacao": situacao}

    if not med:
        return res("nao_sei", "Ainda não medi os amortecedores",
                   "Faz algumas voltas com a telemetria ligada (Alt+L) e sai do carro. Se já o fizeste, os dados não chegaram para uma medida de confiança.")
    linhas, sint = _linhas_medidas(med), _sintomas(diag)
    fora = sorted((x for x in linhas if x["fora"]), key=lambda x: -x["fora"])
    if not fora:
        if any(x["estado"] == "nao_sei" for x in linhas):
            return res("fica", "O que medi está normal", "Ainda falta medir uma parte: faltam corretores ou voltas parecidas entre si.", linhas)
        extra = " O problema que o carro tem vem de outro lado." if sint else ""
        return res("fica", "Os amortecedores estão bem", "Não estão duros nem macios demais, nem nos corretores nem a travar." + extra, linhas)
    provados = [x for x in fora if x["situacao"] in sint]
    if not provados:
        return res("fica", "Não mexas nos amortecedores", "Há um ajuste fora do normal, mas nas tuas voltas o carro não se perde por causa disso.", linhas)
    motivo = ""
    for x in provados:
        m, motivo = _clique(x["eixo"], x["nome"], x["estado"], params, table)
        if m:
            q = "dura" if x["estado"] == "duro" else "macia"
            onde = "Nos corretores" if x["situacao"] == "corretores" else "A travar"
            return res("muda", f"{NOME[x['nome']]} {EIXO[x['eixo']]} {q} demais", f"{onde}, {sint[x['situacao']]}.", linhas, [m], x["situacao"])
    return res("fica", "Não mexas nos amortecedores", f"Há um ajuste fora do normal e o carro sente-o, mas {motivo}.", linhas)


# -- ligação às saídas guardadas -----------------------------------------------------
def _cliques_de(params: dict) -> dict:
    return {pid: p.value.raw for pid, p in params.items() if pid.rsplit("_", 1)[0] in BASES and p.value is not None}


def estado(table, pista: str, params: dict, diag) -> dict:
    """A decisão para o setup que está no carro, com a saída mais recente nesta pista com os mesmos cliques e molas."""
    from .alturas import _guardado

    molas = lambda ps: {pid: p.value.raw for pid, p in ps.items() if pid.startswith("spring_") and p.value is not None}  # noqa: E731
    chave = lambda ps: (_cliques_de(ps), molas(ps))  # noqa: E731
    boas = [s for s in _guardado(table).values() if s.get("amort") and s.get("pista") == pista]
    iguais = [s for s in boas if chave(from_raw_dict(s["setup"])) == chave(params)]
    if boas and not iguais:
        return {**decide(None, diag, params, table), "estado": "por_medir", "titulo": "Ainda por medir com este setup",
                "porque": "As últimas voltas medidas foram com outros amortecedores ou outras molas. Faz umas voltas com este setup e sai do carro."}
    return decide(max(iguais, key=lambda s: s["quando"])["amort"] if iguais else None, diag, params, table)
