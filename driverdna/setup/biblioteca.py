"""Biblioteca de setups de referência: exemplos reais, para qualquer carro e pista.

Os ficheiros .sto do iRacing estão codificados e não se leem diretamente. Mas
sempre que carregas um setup na garagem, o jogo mostra os valores pelo SDK
(CarSetup) e diz o nome do ficheiro (DriverInfo.DriverSetupName) e se já lhe
mexeste (DriverSetupIsModified). A app guarda cada setup carregado SEM
alterações como exemplo:

- os setups oficiais do iRacing (há para todos os carros e, por temporada,
  para as pistas das séries oficiais; são grátis);
- os setups que compraste ou que te deram (ficam só no teu PC, nunca são
  partilhados);
- os setups partilhados no Garage 61 ou pela tua equipa.

Com isto a app sabe, para cada parâmetro e pista, entre que valores andam
setups reais e competitivos, e usa isso como prova: uma mudança só é sugerida
se a tua telemetria mostrar um problema, ou se o teu valor estiver fora de
tudo o que os exemplos usam. Se não houver exemplos, diz que não sabe.
"""

from __future__ import annotations

import hashlib
import json
import re
import statistics
from datetime import datetime
from pathlib import Path

from .params import from_raw_dict, to_path_dict, to_raw_dict

PASTA = "biblioteca"


def _slug(x: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (x or "").lower()).strip("_")[:80] or "setup"


def _pasta(root: Path, car_id: str) -> Path:
    return Path(root) / "setup" / car_id / PASTA


def origem(nome: str) -> str:
    """De onde vem o setup, pelo nome do ficheiro (o jogo não diz quem o fez)."""
    n = (nome or "").lower()
    if "iracing" in n or n.startswith(("baseline", "fixed")) or "_sprint" in n or "_endurance" in n or "_wet" in n:
        return "iRacing (oficial)"
    for k, v in (("go ", "GO Setups"), ("go_", "GO Setups"), ("vrs", "VRS"), ("cda", "Coach Dave"), ("hymo", "HYMO"),
                 ("p1doks", "P1doks"), ("grid", "Grid and Go"), ("sambo", "Sambo"), ("g61", "Garage 61")):
        if n.startswith(k) or f" {k.strip()} " in f" {n} ":
            return v
    return "outro"


MEXIDO_HORAS = 12  # o mesmo ficheiro com outros valores dentro deste tempo: foste tu que mexeste


def nome_valido(nome: str) -> bool:
    """Só nomes de ficheiros de setup. Enquanto carrega, o jogo diz 'INVALID_LOADTYPE' (visto a 21/12/2026)."""
    n = (nome or "").strip()
    return bool(n) and not n.upper().startswith("INVALID") and n.lower().endswith(".sto")


def ajuste(params: dict) -> str:
    """Impressão digital só do que se ajusta na garagem (sem temperaturas, desgaste nem pressões a quente)."""
    adj = {k: p.value.raw for k, p in params.items() if getattr(p, "adjustable", False) and p.value is not None}
    return hashlib.sha1(json.dumps(adj, sort_keys=True).encode()).hexdigest()[:10]


def _quando(e: dict, f: Path) -> datetime:
    try:
        return datetime.fromisoformat(e["lido_em"])
    except (KeyError, TypeError, ValueError):
        return datetime.fromtimestamp(f.stat().st_mtime)


def guarda(root: Path, car_id: str, track: str, info: dict, params: dict) -> Path | None:
    """Guarda o setup carregado como exemplo, se vier de um ficheiro e não tiver sido mexido.

    O jogo nem sempre marca o setup como mexido (DriverSetupIsModified ficou 0 depois de mudares a
    cambagem e a barra, 21/12/2026). Por isso, se o mesmo ficheiro já foi lido nesta pista há menos de
    MEXIDO_HORAS com outros valores, a leitura nova é tua e não conta como exemplo."""
    nome = (info or {}).get("nome") or ""
    if not nome_valido(nome) or not params or str((info or {}).get("modificado", "0")) not in ("0", "False", "false"):
        return None
    h = ajuste(params)
    agora = datetime.now()
    pasta = _pasta(root, car_id)
    for f in pasta.glob(f"{_slug(track)}__{_slug(nome)}__*.json"):
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if e.get("nome") != nome or not _mesma_pista(e.get("pista", ""), track):
            continue
        if ajuste(from_raw_dict(e.get("setup", {}), e.get("paths"))) == h:
            return f  # já está
        if (agora - _quando(e, f)).total_seconds() < MEXIDO_HORAS * 3600:
            return None  # o mesmo ficheiro com outros valores: mexeste-lhe
    p = pasta / f"{_slug(track)}__{_slug(nome)}__{h}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"nome": nome, "origem": origem(nome), "pista": track, "visto_em": agora.strftime("%Y-%m-%d"),
                             "lido_em": agora.isoformat(timespec="seconds"),
                             "setup": to_raw_dict(params), "paths": to_path_dict(params)}, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def _mesma_pista(a: str, b: str) -> bool:
    a, b = (a or "").lower(), (b or "").lower()
    if not a or not b:
        return False
    base = lambda t: t.split(" - ")[0].strip()
    return a == b or base(a) == base(b)


def carrega(root: Path, car_id: str, track: str | None = None) -> list[dict]:
    """Exemplos deste carro (só desta pista, se track for dado). Cada um com 'params' já lidos."""
    lidos = []
    for f in _pasta(root, car_id).glob("*.json"):
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not nome_valido(e.get("nome", "")):
            continue
        if track is not None and not _mesma_pista(e.get("pista", ""), track):
            continue
        e["params"] = from_raw_dict(e.get("setup", {}), e.get("paths"))
        lidos.append((_quando(e, f), f.name, e))
    # O mesmo ficheiro lido outra vez: só conta a primeira leitura. Os mesmos valores repetidos não contam
    # duas vezes, e outros valores pouco depois são mudanças tuas (as leituras antigas não traziam essa proteção).
    out, vistos = [], {}
    for quando, _, e in sorted(lidos, key=lambda x: (x[0], x[1])):
        k = (e.get("pista", ""), e.get("nome", ""))
        h = ajuste(e["params"])
        antes = vistos.get(k, [])
        if any(h == h0 for _, h0 in antes):
            continue
        if any((quando - q0).total_seconds() < MEXIDO_HORAS * 3600 for q0, _ in antes):
            continue
        vistos.setdefault(k, []).append((quando, h))
        out.append(e)
    return out


def intervalo(exemplos: list[dict], pid: str, unit: str) -> dict | None:
    """Entre que valores os exemplos têm este parâmetro (só na mesma unidade)."""
    vals, nomes = [], []
    for e in exemplos:
        q = e["params"].get(pid)
        if q is not None and q.value is not None and q.value.is_number and q.value.unit == unit:
            vals.append(q.value.num)
            nomes.append(e.get("nome", ""))
    if not vals:
        return None
    return {"n": len(vals), "min": min(vals), "max": max(vals), "mediana": statistics.median(vals), "nomes": nomes}


def compara(params: dict, exemplos: list[dict]) -> dict:
    """{pid: {'teu', 'min', 'max', 'mediana', 'n', 'fora'}} para os parâmetros ajustáveis com exemplos."""
    out = {}
    for pid, p in params.items():
        if not getattr(p, "adjustable", False) or p.value is None or not p.value.is_number:
            continue
        iv = intervalo(exemplos, pid, p.value.unit)
        if iv is None:
            continue
        v = p.value.num
        fora = "abaixo" if v < iv["min"] - 1e-9 else "acima" if v > iv["max"] + 1e-9 else ""
        out[pid] = {**iv, "teu": v, "fora": fora}
    return out


def texto_intervalo(c: dict | None, dec: int = 1) -> str:
    """'Nos 4 setups de referência desta pista: 6,5 a 7,5 (o teu: 9,5, acima).'"""
    if not c:
        return ""
    f = lambda x: (f"{x:.{dec}f}".rstrip("0").rstrip(".") if dec else f"{x:.0f}").replace(".", ",")
    rng = f(c["min"]) if abs(c["max"] - c["min"]) < 1e-9 else f"{f(c['min'])} a {f(c['max'])}"
    s = f"Nos {c['n']} setups de referência desta pista: {rng}"
    if c.get("fora"):
        s += f" (o teu está {c['fora']} de todos)"
    return s + "."
