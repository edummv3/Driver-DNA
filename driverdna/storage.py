"""Guardar e ler voltas em disco.

Cada volta fica num CSV comprimido com os canais e num JSON com os metadados:

    dados/<sim>/<carro>/<pista>/<data>_<n>.csv.gz
    dados/<sim>/<carro>/<pista>/<data>_<n>.json
"""

from __future__ import annotations

import csv
import gzip
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

SKIP = ("lap", "ok", "motivo", "last_lap")
CORRECOES = "voltas-corrigidas.json"


def _slug(text: str) -> str:
    text = re.sub(r"[^\w\-. ]+", "", str(text), flags=re.UNICODE).strip()
    return re.sub(r"\s+", "_", text)[:60] or "desconhecido"


@dataclass
class Lap:
    meta: dict
    data: dict = field(default_factory=dict)  # canal -> np.ndarray

    @property
    def lap_time(self) -> float:
        return float(self.meta["lap_time"])

    @property
    def group(self) -> tuple:
        """Chave do grupo carro + pista + simulador."""
        return (self.meta["sim"], self.meta["car"], self.meta["track"])


def save_lap(root: Path, meta: dict, samples: list[dict], rivals: list | None = None) -> Path:
    folder = Path(root) / _slug(meta["sim"]) / _slug(meta["car"]) / _slug(meta["track"])
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{meta['recorded_at'].replace(':', '').replace('-', '')}_{meta['lap_index']:03d}"
    channels = [k for k in samples[0] if k not in SKIP]
    with gzip.open(folder / f"{stem}.csv.gz", "wt", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(channels)
        for s in samples:
            w.writerow([f"{s[c]:.7g}" if isinstance(s[c], float) else s[c] for c in channels])
    if rivals:
        # outros carros da mesma classe: tempo, carIdx, distância na volta (m), superfície
        with gzip.open(folder / f"{stem}.rivals.csv.gz", "wt", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["t", "idx", "dist", "surf"])
            w.writerows(rivals)
    (folder / f"{stem}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return folder / f"{stem}.json"


def load_rivals(lap: "Lap"):
    """Amostras dos outros carros gravadas com esta volta (np.ndarray t, idx, dist, surf) ou None."""
    f = lap.meta.get("_file")
    if not f:
        return None
    p = Path(f).with_suffix("")
    p = p.with_name(p.name + ".rivals.csv.gz")
    if not p.exists():
        return None
    with gzip.open(p, "rt") as fh:
        rows = list(csv.reader(fh))[1:]
    return np.array(rows, dtype=float) if rows else None


def correcoes(root: Path) -> dict:
    """{nome da volta: campos a corrigir}. Fica à parte para nunca mexer nas voltas gravadas."""
    try:
        return json.loads((Path(root) / CORRECOES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load_laps(root: Path) -> list[Lap]:
    laps, corrige = [], correcoes(root)
    for meta_path in sorted(Path(root).rglob("*.json")):
        csv_path = meta_path.with_suffix(".csv.gz")
        if not csv_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta.update(corrige.get(meta_path.stem, {}))
        meta["_file"] = str(meta_path)
        with gzip.open(csv_path, "rt") as fh:
            rows = list(csv.reader(fh))
        header, body = rows[0], rows[1:]
        if not body:
            continue
        arr = np.array(body, dtype=float)
        data = {name: arr[:, i] for i, name in enumerate(header)}
        laps.append(Lap(meta=meta, data=data))
    return laps
