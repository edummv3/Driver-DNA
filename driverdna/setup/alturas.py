"""Alturas reais do carro em pista, lidas dos ficheiros .ibt do iRacing.

Em direto o jogo não dá a altura ao solo; só a grava no ficheiro de telemetria
de cada saída (Documentos\\iRacing\\telemetry). Quando sais do carro, a app lê o
ficheiro e guarda um resumo em <dados>/setup/<carro>/alturas.json:

- reta: pé a fundo, perto da velocidade máxima (decide o arrasto);
- curva: curvas acima de 150 km/h (decide o apoio);
- travagem: o nariz desce; é aqui que o carro toca no chão.

Ler funciona com qualquer carro que grave as alturas. Sugerir (conjunto) precisa de
saber quanto a altura vale em asa nesse carro (wing_equivalence no ficheiro do carro);
sem isso a app mostra o que mediu e diz que não sabe.

As alturas são a média esquerda/direita, em mm, como o manual manda usar na
calculadora aerodinâmica. Os ficheiros .ibt nunca são alterados.
"""

from __future__ import annotations

import json
import mmap
import re
import struct
import time
from pathlib import Path

import numpy as np

from . import amortecedores
from .params import from_raw_dict, read_setup, to_raw_dict
from .table import equivalencia

FICHEIRO = "alturas.json"
VERSAO = 2  # sobe quando o resumo muda: os ficheiros são lidos de novo
MIN_AMOSTRAS = 120  # 2 s a 60 Hz: com menos, a situação não conta
TOQUE_MM = 2.0  # frente do fundo a menos disto do chão: está a tocar ou quase
_TIPOS = {1: "?", 2: "<i4", 3: "<u4", 4: "<f4", 5: "<f8"}
_CANAIS = ("Speed", "Brake", "Throttle", "LatAccel", "IsOnTrack", "PlayerTrackSurface",
           "LFrideHeight", "RFrideHeight", "LRrideHeight", "RRrideHeight")
_NA_PISTA = 3  # irsdk.TrkLoc.on_track


# -- leitura do ficheiro -------------------------------------------------------
def _texto(linha: bytes) -> str:
    """O jogo mistura codificações: o nome de um piloto pode vir em cp1252 num ficheiro em UTF-8."""
    try:
        return linha.decode("utf-8")
    except UnicodeDecodeError:
        return linha.decode("cp1252", errors="replace")


def _cabecalho(fh) -> dict:
    """Carro, pista e setup de um .ibt, sem ler a telemetria."""
    b = fh.read(144)
    if len(b) < 144:
        raise ValueError("ficheiro incompleto")
    _, _, _, _, y_len, y_off, n_vars, v_off, _, linha = struct.unpack_from("<10i", b, 0)
    fh.seek(y_off)
    yml = "\n".join(map(_texto, fh.read(y_len).split(b"\0")[0].splitlines())) + "\n"
    return {"n_vars": n_vars, "v_off": v_off, "linha": linha, "dados": struct.unpack_from("<i", b, 52)[0],
            "fechado": struct.unpack_from("<i", b, 140)[0] > 0, "yaml": yml}


def _seccao(yml: str, nome: str) -> dict:
    """Só a secção pedida: os nomes dos outros pilotos podem ter carateres que estragam o YAML."""
    import yaml  # vem com o pyirsdk

    m = re.search(rf"^{nome}:[ \t]*\n((?:[ \t].*\n|\n)*)", yml, re.M)
    return (yaml.safe_load(f"{nome}:\n{m.group(1)}") or {}).get(nome) or {} if m else {}


def _carro(yml: str) -> str:
    yml = yml[yml.find("\nDriverInfo:") + 1:]  # nas classificações também há "- CarIdx:"
    idx = re.search(r"^ DriverCarIdx: *(\d+)", yml, re.M)
    if not idx:
        return ""
    m = re.search(rf"^ *- CarIdx: *{idx.group(1)}\n((?: {{3,}}.*\n)*)", yml, re.M)
    nome = re.search(r"^ *CarScreenName: *(.*?)$", m.group(1), re.M) if m else None
    return nome.group(1).strip().strip("\"'") if nome else ""


def _canais(fh, cab: dict, tamanho: int) -> dict:
    """{canal: valores} só dos canais precisos que o carro grava (alturas e amortecedores)."""
    fh.seek(cab["v_off"])
    b = fh.read(cab["n_vars"] * 144)
    onde = {}
    for i in range(cab["n_vars"]):
        tipo, desvio = struct.unpack_from("<ii", b, i * 144)
        onde[b[i * 144 + 16:i * 144 + 48].split(b"\0")[0].decode("ascii", "replace")] = (tipo, desvio)
    n = (tamanho - cab["dados"]) // cab["linha"]
    if n <= 0:
        return {}
    with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as m:
        return {c: np.ndarray((n,), _TIPOS[onde[c][0]], m, cab["dados"] + onde[c][1], (cab["linha"],)).copy()
                for c in (*_CANAIS, "CFSRrideHeight", *amortecedores.CANAIS) if c in onde}


def resume(d: dict) -> dict | None:
    """As alturas em reta, em curva rápida e a travar (mm). None se não houver andamento que chegue."""
    v = d["Speed"] * 3.6
    pista = d["IsOnTrack"].astype(bool) & (d["PlayerTrackSurface"] == _NA_PISTA) & (v > 60)
    if pista.sum() < MIN_AMOSTRAS:
        return None
    frente = (d["LFrideHeight"] + d["RFrideHeight"]) * 500.0
    tras = (d["LRrideHeight"] + d["RRrideHeight"]) * 500.0
    nariz = d["CFSRrideHeight"] * 1000.0 if "CFSRrideHeight" in d else frente  # o ponto mais baixo da frente
    lat, trav = np.abs(d["LatAccel"]), d["Brake"]
    topo = float(np.percentile(v[pista], 99.5))
    zonas = {"reta": pista & (v > 0.9 * topo) & (lat < 2) & (trav < 0.01) & (d["Throttle"] > 0.95),
             "curva": pista & (v > 150) & (lat > 10) & (trav < 0.05),
             "travagem": pista & (v > 150) & (trav > 0.5)}
    out = {}
    for nome, m in zonas.items():
        if m.sum() >= MIN_AMOSTRAS:
            out[nome] = {"kmh": round(float(np.median(v[m]))), "frente": round(float(np.median(frente[m])), 1),
                         "tras": round(float(np.median(tras[m])), 1), "nariz_min": round(float(np.percentile(nariz[m], 2)), 1)}
    if "reta" not in out:
        return None
    out["tras_min"] = round(float(np.percentile(tras[pista], 1)), 1)
    out["toque_pct"] = round(float((nariz[pista] < TOQUE_MM).mean() * 100), 2)
    out["minutos"] = round(float(pista.sum() / 3600), 1)
    return out


def ler(path: Path, entre_eixos: float = 2.7) -> dict:
    """O que interessa de um .ibt: {"carro", "pista", "fechado", "setup", "resumo", "amort"} (None no que não servir)."""
    from ..sources.iracing import nome_pista

    path = Path(path)
    with open(path, "rb") as fh:
        cab = _cabecalho(fh)
        out = {"carro": _carro(cab["yaml"]), "pista": nome_pista(_seccao(cab["yaml"], "WeekendInfo")), "fechado": cab["fechado"]}
        params = read_setup(_seccao(cab["yaml"], "CarSetup"))
        out["setup"] = {k: x for k, x in to_raw_dict(params).items() if k.startswith(("wing", "ride_height", "spring", "fuel", *amortecedores.BASES))}
        canais = _canais(fh, cab, path.stat().st_size) if params else {}
    out["resumo"] = resume(canais) if all(c in canais for c in _CANAIS) else None
    out["amort"] = amortecedores.medir(canais, entre_eixos)
    return out


# -- memória -------------------------------------------------------------------
def _ficheiros(pastas) -> list[Path]:
    if pastas is None:
        from .historico import default_folders

        pastas = default_folders()
    return [f for p in pastas for f in Path(p).glob("*.ibt")]


def marca(pastas=None) -> tuple:
    """Muda quando aparece ou acaba de ser escrito um ficheiro: serve para saber se há alturas novas para ler."""
    # O ficheiro da saída em curso é escrito sem parar: se a hora dele entrasse aqui, a app voltava a ler
    # todas as voltas a cada 20 s enquanto conduzes. Fica só o nome até o jogo parar de escrever.
    agora, feitos, a_escrever = time.time(), [], []
    for f in _ficheiros(pastas):
        try:
            m = f.stat().st_mtime
        except OSError:
            continue
        if agora - m > 10:
            feitos.append((m, f.name))
        else:
            a_escrever.append(f.name)
    return max(feitos, default=()), tuple(sorted(a_escrever))


def _guardado(table) -> dict:
    try:
        d = json.loads((table.path.parent / FICHEIRO).read_text(encoding="utf-8"))
        return d["sessoes"] if d.get("versao") == VERSAO else {}
    except (OSError, ValueError, KeyError, AttributeError):
        return {}


def atualiza(table, carro: str, pastas=None) -> int:
    """Lê os .ibt novos deste carro e guarda os resumos. Devolve quantos ficheiros leu.

    Um ficheiro que o jogo ainda está a escrever fica para depois; se o jogo foi abaixo e nunca o fechou, lê-se passados 10 minutos."""
    sessoes, lidos = _guardado(table), 0
    for f in _ficheiros(pastas):
        try:
            st = f.stat()
        except OSError:
            continue
        tag = [st.st_size, int(st.st_mtime)]
        if sessoes.get(f.name, {}).get("tag") == tag:
            continue
        try:
            if time.time() - st.st_mtime < 600:
                with open(f, "rb") as fh:  # o cabeçalho chega para saber se o jogo ainda o está a escrever
                    if not _cabecalho(fh)["fechado"]:
                        continue  # sem ler a telemetria toda (centenas de MB) a cada 20 s
            s = ler(f, table.spec.get("wheelbase_m", 2.7))
        except OSError:  # preso por outro programa: tenta-se na próxima
            continue
        except Exception:  # estragado ou de outra versão: fica visto e a app segue
            s = {"fechado": True}
        lidos += 1
        if not s["fechado"] and time.time() - st.st_mtime < 600:
            continue
        meu = s.get("carro") == carro
        # dos outros carros guarda-se só que já foram vistos, para não os abrir outra vez
        sessoes[f.name] = {"tag": tag, "quando": int(st.st_mtime), **({k: s[k] for k in ("pista", "setup", "resumo", "amort")} if meu else {})}
    if lidos:
        table.path.parent.mkdir(parents=True, exist_ok=True)
        p = table.path.parent / FICHEIRO
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"versao": VERSAO, "sessoes": sessoes}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)
    return lidos


def _mm(setup: dict, pid: str) -> float | None:
    p = from_raw_dict(setup).get(pid)
    x, un = p.value.base() if p is not None else (None, "")
    return x if un == "mm" else None


def _eixo(setup: dict, a: str, b: str) -> float | None:
    x, y = _mm(setup, a), _mm(setup, b)
    return (x + y) / 2 if x is not None and y is not None else None


def equilibrio(spec: dict, asa: float, frente: float, tras: float) -> float | None:
    """% do apoio à frente, a partir da calculadora do jogo e das equivalências da garagem. É uma estimativa."""
    t = spec.get("targets", {})
    am, eq = t.get("aero_model", {}), t.get("wing_equivalence", {})
    ref, k = am.get("ref"), am.get("pct_frente_por_grau_asa")
    if not (ref and k and equivalencia(spec)):
        return None
    graus = (asa - ref["wing"]) - (frente - ref["front_rh_mm"]) / eq["front_rh_mm_per_wing"] - (tras - ref["rear_rh_mm"]) / eq["rear_rh_mm_per_wing"]
    return round(ref["pct_frente"] + graus * k, 1)


def plataforma(setup: dict) -> tuple | None:
    """(asa, altura da frente, altura de trás) na garagem, a partir de {pid: texto}; None se faltar alguma."""
    asa = from_raw_dict(setup).get("wing")
    f, t = _eixo(setup, "ride_height_lf", "ride_height_rf"), _eixo(setup, "ride_height_lr", "ride_height_rr")
    return None if asa is None or asa.value.num is None or f is None or t is None else (asa.value.num, f, t)


def igual(a: tuple | None, b: tuple | None) -> bool:
    """A mesma asa e as mesmas alturas. A cambagem e o combustível mexem as alturas umas décimas: até 1 mm é o mesmo setup."""
    return a is not None and b is not None and abs(a[0] - b[0]) < 0.01 and abs(a[1] - b[1]) <= 1 and abs(a[2] - b[2]) <= 1


def ultimas(table, pista: str, atual: tuple | None = None) -> dict | None:
    """As alturas da sessão mais recente nesta pista, de preferência com a asa e as alturas que estão no carro."""
    boas = [s for s in _guardado(table).values() if s.get("resumo") and s.get("pista") == pista]
    if not boas:
        return None
    s = max(boas, key=lambda x: (igual(plataforma(x["setup"]), atual), x["quando"]))
    asa = from_raw_dict(s["setup"]).get("wing")
    out = {**s["resumo"], "quando": s["quando"], "asa": asa.value.num if asa is not None else None,
           "estatica_frente": _eixo(s["setup"], "ride_height_lf", "ride_height_rf"),
           "estatica_tras": _eixo(s["setup"], "ride_height_lr", "ride_height_rr")}
    for z in ("reta", "curva"):
        if z in out and out["asa"] is not None:
            out[z] = {**out[z], "equilibrio_pct": equilibrio(table.spec, out["asa"], out[z]["frente"], out[z]["tras"])}
    return out


# -- asa e alturas em conjunto -------------------------------------------------
LENTO_KMH = 4.0  # diferença na reta que já não é ruído nem um pouco de aspiração
LEVE_GRAUS = -0.175  # traseira a ficar leve nas rápidas: metade do que já conta como sobreviragem (diagnose.THR)
TOQUE_PCT = 0.3  # % do tempo com a frente a tocar: acima disto não é só um corretor
FOLGA_LEGAL_MM = 0.5  # as alturas da garagem mudam umas décimas com o combustível e as molas
NORDSCHLEIFE_MM = 70.0  # altura mínima dos GT3 no Nordschleife (manual do Corvette p. 21)
TRAS_MIN_MM = 15.0  # depois de baixar, a traseira ainda tem de ficar a esta distância do chão
IGUAL_S = 0.1  # diferença de média que conta como pior num setup já testado


def _nas_rapidas(diag) -> tuple[str, float | None]:
    """('solta' | 'leve' | 'frente' | 'neutro' | '', graus) nas curvas rápidas, pelas voltas do piloto."""
    sint = [s for s in diag.symptoms if s.cls == "rapida" and s.driver_share < 0.5]
    xs = [x for (_, cl), x in diag.balance.items() if cl == "rapida" and x == x]
    med = float(np.median(xs)) if xs else None
    if any(s.kind == "OS" for s in sint):
        return "solta", med
    if any(s.kind == "US" for s in sint):
        return "frente", med
    if med is None:
        return "", None
    return ("leve" if med <= LEVE_GRAUS else "neutro"), med


def _perde_na_reta(diag, retas: dict | None, ref: dict | None) -> tuple[float, str] | None:
    """(km/h, frase) se o carro perde velocidade na reta: contra os outros da sessão ou, sem eles, contra a referência."""
    if retas and retas.get("available"):
        carro = [r for r in retas["rows"] if r["cause"] in ("carro", "carro e condução")]
        if not carro:
            return None  # comparação direta: não é o carro, a referência já não conta
        w = min(carro, key=lambda r: r["gain_gap"])
        return abs(w["gain_gap"]), f"Perdes {abs(w['gain_gap']):.0f} km/h ao longo da reta para os outros carros da sessão."
    v = retas["vmax_sem_vacuo"] if retas and "vmax_sem_vacuo" in retas else diag.speed.get("vmax_kmh")
    vref = (ref or {}).get("vmax_kmh") if (ref or {}).get("vmax_sem_vacuo") else None  # com vácuo não prova nada
    if v and vref and vref - v >= LENTO_KMH:
        return vref - v, f"Sem vácuo chegas a {v:.0f} km/h; o piloto de referência, também sem vácuo, chega a {vref:.0f}."
    return None


def _num(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def conjunto(params: dict, table, al: dict | None, diag, retas=None, ref=None, stints=None) -> dict:
    """O que mudar na asa e nas alturas, ao mesmo tempo, pelo que a telemetria mostrou.

    Não há asa certa por pista: só se mexe quando as voltas mostram um motivo, e o equilíbrio das curvas rápidas
    decide o que se mexe. Devolve {"estado": "muda" | "fica" | "por_medir" | "nao_sei", "titulo", "porque", "viu", "asa", "frente", "tras"},
    em que asa (graus) e frente/tras (mm) são as diferenças a aplicar."""
    def res(estado, titulo, porque, viu=(), asa=0.0, frente=0.0, tras=0.0):
        return {"estado": estado, "titulo": titulo, "porque": porque, "viu": list(viu), "asa": asa, "frente": frente, "tras": tras}

    if not al:
        return res("nao_sei", "Ainda não li as alturas",
                   "O iRacing só grava as alturas no ficheiro de telemetria. Faz umas voltas com a telemetria ligada (Alt+L) e sai do carro.")
    viu = [f"Em reta ({al['reta']['kmh']} km/h) andas a {_num(al['reta']['frente'])} mm à frente e {_num(al['reta']['tras'])} mm atrás."]
    if "curva" in al:
        viu.append(f"Nas curvas rápidas, {_num(al['curva']['frente'])} mm à frente e {_num(al['curva']['tras'])} mm atrás.")
    if "travagem" in al:
        viu.append(f"A travar, o ponto mais baixo da frente fica a {_num(al['travagem']['nariz_min'])} mm do chão.")
    t = table.spec.get("targets", {})
    eq = equivalencia(table.spec)
    wing, atras = params.get("wing"), params.get("ride_height_lr")
    if eq is None or wing is None or not wing.value.is_number:
        return res("nao_sei", "Alturas medidas, sem sugestão",
                   "Para este carro ainda não sei quanto a altura vale em graus de asa, por isso não invento uma mudança.", viu)
    atual, medido = plataforma(to_raw_dict(params)), (al["asa"], al["estatica_frente"], al["estatica_tras"])
    if atual is None or None in medido:
        return res("nao_sei", "Alturas medidas, sem sugestão", "Não consegui ler a asa ou as alturas da garagem.", viu)
    _, ef, et = atual
    if diag is None or not igual(atual, medido):
        return res("por_medir", "Ainda por medir com este setup",
                   "As últimas voltas medidas foram com outra asa ou outras alturas. A app volta a medir quando conduzires com este setup.", viu)

    dt, df = eq[1], -eq[0]  # mm que valem 1 grau de asa
    lo_t = table.limites(atras)[0]
    if ef >= NORDSCHLEIFE_MM - 1:  # setup do Nordschleife, onde o mínimo dos GT3 é outro
        lo_t = max(lo_t or 0, NORDSCHLEIFE_MM)
    falta = [] if lo_t is not None else ["a altura mínima da traseira"]  # o que não sei deste carro: diz-se, não se adivinha
    asa_min = t.get("min_drag", {}).get("wing")
    falta += [] if asa_min is not None else ["até onde a asa pode descer"]
    pode_asa = asa_min is not None and wing.value.num - 1 >= asa_min - 1e-9
    pode_tras = lo_t is not None and et - dt >= lo_t + FOLGA_LEGAL_MM and al["tras_min"] - dt >= TRAS_MIN_MM
    estado, med = _nas_rapidas(diag)
    if estado in ("leve", "neutro") and any(cl == "rapida" for _, cl in getattr(diag, "por_medir", ())):
        estado = ""  # ainda varia demais de volta para volta para se tirar apoio com base nisto
    perde = _perde_na_reta(diag, retas, ref)
    if al["toque_pct"] >= TOQUE_PCT:
        viu.append(f"A frente toca no chão {_num(al['toque_pct'])}% do tempo.")
        # frente mais alta tira apoio à frente: 1 grau de asa a menos repõe o equilíbrio, se a traseira o aguentar
        asa = -1.0 if pode_asa and estado not in ("solta", "leve", "frente") else 0.0
        return res("muda", "Sobe a frente", "O carro bate no chão e perde a frente quando isso acontece."
                   + (" Com 1 grau de asa a menos o equilíbrio fica igual." if asa else ""), viu, asa=asa, frente=df)
    frases = {"solta": "Nas curvas rápidas a traseira foge.", "leve": "Nas curvas rápidas a traseira já está a ficar leve.",
              "frente": "Nas curvas rápidas o carro sai de frente.", "neutro": "Nas curvas rápidas o carro está equilibrado."}
    if estado:
        viu.append(frases[estado])
    if perde:
        viu.append(perde[1])
    if not perde:
        return res("fica", "Asa e alturas ficam", "A frente não toca no chão e não tenho prova de que percas velocidade na reta: "
                   "só conto velocidades sem vácuo. Anda numa sessão com outros carros para a app te comparar.", viu)
    if not estado:
        return res("fica", "Asa e alturas ficam", "Perdes na reta, mas ainda não tenho curvas rápidas que cheguem para saber se podes tirar apoio.", viu)
    out = None
    if estado in ("solta", "leve"):
        if pode_tras:
            out = res("muda", "Baixa a traseira e deixa a asa",
                      f"Traseira {dt:g} mm mais baixa tira arrasto e põe o equilíbrio mais atrás, como 1 grau de asa a mais: "
                      "ganhas na reta e a traseira fica mais presa. Em troca, perdes um pouco de apoio total.", viu, tras=-dt)
    elif estado == "frente":
        if pode_asa:
            out = res("muda", "Menos asa, alturas iguais",
                      "Menos 1 grau de asa tira arrasto e passa apoio para a frente, que é o que te falta nas curvas rápidas.", viu, asa=-1.0)
    elif pode_asa and pode_tras:
        out = res("muda", "Menos asa e traseira mais baixa",
                  f"As duas tiram arrasto. Menos asa solta a traseira e {dt:g} mm a menos atrás voltam a prendê-la: o equilíbrio fica igual. "
                  "Em troca, perdes um pouco de apoio nas curvas rápidas.", viu, asa=-1.0, tras=-dt)
    elif pode_asa:
        out = res("muda", "Menos asa e frente mais alta",
                  f"Menos 1 grau de asa tira arrasto; a frente {_num(df)} mm mais alta mantém o equilíbrio. "
                  + ("A traseira já não pode descer mais." if lo_t is not None else "Não baixo a traseira porque não sei a altura mínima deste carro."), viu, asa=-1.0, frente=df)
    if out is None and falta:
        return {**res("fica", "Asa e alturas ficam", f"Perdes na reta, mas neste carro ainda não sei {' nem '.join(falta)}. "
                      "Prefiro dizer-te isso a sugerir um valor que o jogo pode não aceitar.", viu), "falta": falta}
    if out is None:
        return res("fica", "Asa e alturas ficam", "Perdes na reta, mas a asa ou a traseira já estão no limite do que posso baixar com segurança.", viu)
    pior = _ja_testado(stints, wing.value.num + out["asa"], ef + out["frente"], et + out["tras"], wing.value.num, ef, et)
    if pior:
        return res("fica", "Asa e alturas ficam", f"A telemetria apontava para \"{out['titulo'].lower()}\", mas já o testaste e a média foi {pior:.2f} s pior.".replace(".", ",", 1), viu)
    return out


def _ja_testado(stints, asa, frente, tras, asa0, frente0, tras0) -> float | None:
    """Segundos a que ficou esta combinação, se já foi andada em condições parecidas e foi pior do que a atual."""
    from .objetivo import diferenca
    from .setup_completo import _medias

    def media(a, f, r):
        ms = []
        for s in stints or []:
            if igual(plataforma(to_raw_dict(s.params)), (a, f, r)) and not (s.cond or {}).get("wet"):
                m = _medias(s)
                if m["n"] >= 3:
                    ms.append((m["media_top"], m.get("track_c"), s))
        return ms

    pares = [(n - v) for n, cn, sn in media(asa, frente, tras) for v, cv, sv in media(asa0, frente0, tras0)
             if (cn is None or cv is None or abs(cn - cv) <= 6) and not diferenca(sv, sn)]
    d = float(np.median(pares)) if pares else 0.0
    return d if d > IGUAL_S else None
