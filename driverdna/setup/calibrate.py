"""Aprender os saltos de cada parâmetro diretamente na garagem do iRacing.

Como usar (uma vez por carro, ~5 minutos):
1. Abre o iRacing, entra numa sessão de treino com o carro e abre a Garagem.
2. Corre `setup-calibrar.bat` (ou: python -m driverdna setup-calibrar).
3. Em cada parâmetro, clica UMA vez na seta da direita e UMA vez na da
   esquerda (volta ao valor original). A janela mostra o salto aprendido.
   Nos parâmetros de molas, clica duas ou três vezes para cada lado: os
   valores das molas nem sempre saltam por igual.
4. Fecha a janela quando acabares. Fica guardado em dados/setup/<carro>/tabela.json.

O mesmo aprendizado acontece sozinho sempre que o gravador está aberto e
mudas alguma coisa na garagem.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .params import read_setup, to_path_dict, to_raw_dict
from .table import SetupTable


class SetupLearner:
    """Recebe setups lidos do jogo e atualiza a tabela do carro."""

    def __init__(self, root: Path, verbose: bool = True):
        self.root = Path(root)
        self.tables: dict[str, SetupTable] = {}
        self.verbose = verbose

    def __call__(self, car: str, params: dict, info: dict | None = None):
        t = self.tables.get(car)
        if t is None:
            t = self.tables[car] = SetupTable(self.root, car)
            if self.verbose:
                kind = "manual + aprendido" if not t.spec.get("generic") else "sem manual na app (só aprendido)"
                print(f"  Tabela de setup do {car}: {kind}")
        for msg in t.observe(params):
            if self.verbose:
                print("  Aprendido:", msg)
        # último setup lido (traz as temperaturas e pressões a quente depois de cada stint)
        p = t.path.parent / "ultimo_setup.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"setup": to_raw_dict(params), "paths": to_path_dict(params)}, ensure_ascii=False, indent=1), encoding="utf-8")
        if info:
            from .biblioteca import guarda

            try:
                if guarda(self.root, t.spec["id"], info.get("pista", ""), info, params) and self.verbose:
                    print(f"  Setup de referência guardado: {info.get('nome')}")
            except OSError:
                pass  # a biblioteca nunca pode impedir a gravação


def calibrate(root: Path):
    from ..sources.iracing import irsdk

    if irsdk is None:
        print("Falta a biblioteca do iRacing. Corre o instalar.bat.")
        return 1
    ir = irsdk.IRSDK()
    learner = SetupLearner(root)
    last_upd = -1
    print("Driver DNA - calibração do setup. Abre a garagem e clica uma vez para cada lado em cada parâmetro.")
    print("Ctrl+C para sair.")
    try:
        while True:
            if not (ir.is_initialized and ir.is_connected):
                ir.startup()
                if not (ir.is_initialized and ir.is_connected):
                    time.sleep(1.0)
                    continue
                print("Ligado ao iRacing.")
            upd = ir.session_info_update
            if upd != last_upd:
                last_upd = upd
                di = ir["DriverInfo"] or {}
                idx = di.get("DriverCarIdx")
                me = next((d for d in di.get("Drivers", []) if d.get("CarIdx") == idx), {})
                car = me.get("CarScreenName") or me.get("CarPath") or "?"
                params = read_setup(ir["CarSetup"] or {})
                if params:
                    learner(car, params)
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nCalibração terminada.")
    finally:
        ir.shutdown()
    return 0


def summary(table: SetupTable, params: dict) -> list[dict]:
    """Estado de cada parâmetro ajustável: passo, limites e de onde vêm."""
    rows = []
    for p in sorted(params.values(), key=lambda q: (q.theme, q.pid)):
        if not p.adjustable:
            continue
        i = table.info(p)
        rows.append({"pid": p.pid, "name": p.name, "theme": p.theme, "value": p.value.raw, "step": i.step,
                     "source": i.source, "lo": i.lo, "hi": i.hi, "lo_known": i.lo_known, "hi_known": i.hi_known,
                     "options": i.options, "neighbours": bool(i.neighbours), "n": i.n_obs,
                     "unit": p.value.unit})
    return rows
