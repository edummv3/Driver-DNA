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


def guarda(root: Path, car_id: str, track: str, info: dict, params: dict) -> Path | None:
    """Guarda o setup carregado como exemplo, se vier de um ficheiro e não tiver sido mexido."""
    nome = (info or {}).get("nome") or ""
    if not nome or not params or str((info or {}).get("modificado", "0")) not in ("0", "False", "false"):
        return None
    raw = to_raw_dict(params)
    h = hashlib.sha1(json.dumps(raw, sort_keys=True).encode()).hexdigest()[:10]
    p = _pasta(root, car_id) / f"{_slug(track)}__{_slug(nome)}__{h}.json"
    if p.exists():
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"nome": nome, "origem": origem(nome), "pista": track, "visto_em": datetime.now().strftime("%Y-%m-%d"),
                             "setup": raw, "paths": to_path_dict(params)}, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def _mesma_pista(a: str, b: str) -> bool:
    a, b = (a or "").lower(), (b or "").lower()
    if not a or not b:
        return False
    base = lambda t: t.split(" - ")[0].strip()
    return a == b or base(a) == base(b)


def carrega(root: Path, car_id: str, track: str | None = None) -> list[dict]:
    """Exemplos deste carro (só desta pista, se track for dado). Cada um com 'params' já lidos."""
    out = []
    for f in sorted(_pasta(root, car_id).glob("*.json")):
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if track is not None and not _mesma_pista(e.get("pista", ""), track):
            continue
        e["params"] = from_raw_dict(e.get("setup", {}), e.get("paths"))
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
