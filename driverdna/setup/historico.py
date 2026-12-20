"""Aprender os saltos do setup com as sessões antigas, sem ir à garagem.

O iRacing guarda um ficheiro .ibt por sessão (Documentos\\iRacing\\telemetry)
quando a telemetria está ligada (Alt+L em pista, ou sempre ligada nas
opções). Cada .ibt traz o setup usado nessa sessão. A app lê-os por ordem de
data e guarda os valores que cada parâmetro já teve:

- a diferença entre duas sessões nunca conta como clique, porque entre elas
  podem ter sido dados vários;
- com vários valores diferentes do mesmo parâmetro, a app calcula o passo mais
  provável (o maior divisor comum das diferenças). Fica marcado "provável" e a
  sugestão pede para confirmar o valor no jogo até haver um clique visto.

Nenhum valor é inventado: só se usam valores que o próprio jogo mostrou.
"""

from __future__ import annotations

import os
from pathlib import Path

from .params import read_setup
from .table import SetupTable


def default_folders() -> list[Path]:
    home = Path(os.path.expanduser("~"))
    cands = [home / "Documents" / "iRacing" / "telemetry", home / "OneDrive" / "Documents" / "iRacing" / "telemetry",
             home / "OneDrive" / "Documentos" / "iRacing" / "telemetry", home / "Documentos" / "iRacing" / "telemetry"]
    return [c for c in cands if c.is_dir()]


def read_ibt(path: Path):
    """(carro, CarSetup) de um ficheiro .ibt, ou None."""
    from ..sources.iracing import irsdk

    if irsdk is None:
        raise RuntimeError("Falta a biblioteca do iRacing (pyirsdk). Corre o instalar.bat.")
    ir = irsdk.IRSDK()
    try:
        if not ir.startup(test_file=str(path)):
            return None
        di = ir["DriverInfo"] or {}
        idx = di.get("DriverCarIdx")
        me = next((d for d in di.get("Drivers", []) if d.get("CarIdx") == idx), {})
        car = me.get("CarScreenName") or me.get("CarPath") or ""
        return car, (ir["CarSetup"] or {})
    except Exception:
        return None
    finally:
        try:
            ir.shutdown()
        except Exception:
            pass


def learn(root: Path, files, reader=read_ibt, car_filter: str = "") -> dict:
    """Passa os setups de cada ficheiro (por ordem de data) pela tabela do carro."""
    tables, ultimos = {}, {}
    files = sorted(files, key=lambda f: Path(f).stat().st_mtime)
    stats = {"files": len(files), "read": 0, "cars": {}}
    for f in files:
        got = reader(Path(f))
        if not got:
            continue
        car, cs = got
        if car_filter and car_filter.lower() not in car.lower():
            continue
        params = read_setup(cs)
        if not params:
            continue
        stats["read"] += 1
        stats["cars"][car] = stats["cars"].get(car, 0) + 1
        if car not in tables:
            tables[car] = SetupTable(root, car)
        tables[car].registar(params)
        ultimos[car] = params
    for t in tables.values():
        t.save()
    stats["tables"], stats["params"] = tables, ultimos
    return stats


def run(root: Path, folder: Path | None = None, car_filter: str = "") -> int:
    folders = [folder] if folder else default_folders()
    if not folders:
        print("Não encontrei a pasta de telemetria do iRacing (Documentos\\iRacing\\telemetry).")
        print("Indica-a com: python -m driverdna setup-historico --pasta \"C:\\...\\telemetry\"")
        return 1
    files = [f for d in folders for f in Path(d).glob("*.ibt")]
    print(f"{len(files)} ficheiros .ibt em: " + "; ".join(map(str, folders)))
    if not files:
        print("Sem sessões gravadas. No iRacing, liga a telemetria (Alt+L em pista) para a app aprender com as próximas.")
        return 1
    st = learn(root, files, car_filter=car_filter)
    print(f"Lidos {st['read']} setups.")
    from .calibrate import summary

    for car, t in st["tables"].items():
        n = st["cars"].get(car, 0)
        print(f"\n{car}: {n} sessões")
        rows = summary(t, st["params"][car])
        cnt = {}
        for r in rows:
            cnt[r["source"]] = cnt.get(r["source"], 0) + 1
        print("  " + ", ".join(f"{v} {k}" for k, v in sorted(cnt.items())))
        for r in rows:
            if r["source"] in ("provável", "por confirmar") and not r["options"]:
                print(f"  - {r['name']}: {r['source']}" + (f" (passo {r['step']:g} {r['unit']})" if r["step"] else ""))
    return 0
