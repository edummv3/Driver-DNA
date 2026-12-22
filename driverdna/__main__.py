"""Driver DNA - protótipo.

    python -m driverdna gravar      grava voltas do iRacing (--sim lmu para o Le Mans Ultimate)
    python -m driverdna analisar    cria o relatório a partir das voltas gravadas
    python -m driverdna demo        gera voltas simuladas e o relatório de exemplo
    python -m driverdna setup       sugestões de setup a partir das voltas gravadas
    python -m driverdna setup-calibrar   aprende os saltos de cada parâmetro na garagem
    python -m driverdna setup-historico  deduz saltos do setup com as sessões antigas (.ibt)
    python -m driverdna setup-demo  relatório de setup com um Corvette e piloto virtuais
"""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent


def _analisar(dados: Path, saida: Path, abrir: bool) -> int:
    from .analysis import analyse
    from .report import render
    from .storage import load_laps

    laps = load_laps(dados)
    if not laps:
        print(f"Não há voltas em {dados}. Grava primeiro com: python -m driverdna gravar")
        return 1
    sessions = analyse(laps)
    path = render(sessions, saida, demo=any(l.meta.get("demo") for l in laps))
    print(f"{len(laps)} voltas lidas, {len(sessions)} sessões (carro + pista) analisadas.")
    for s in sessions:
        print(f"  {s.label}: melhor {s.best_lap:.3f} s, teórica {s.theoretical:.3f} s")
    print(f"Relatório: {path}")
    if abrir:
        webbrowser.open(path.resolve().as_uri())
    return 0


def _setup(dados: Path, saida: Path, abrir: bool, demo: bool = False) -> int:
    from .setup.engine import run
    from .setup.report import render
    from .storage import load_laps

    laps = load_laps(dados)
    com_setup = [l for l in laps if l.meta.get("setup")]
    if not com_setup:
        print(f"Não há voltas com setup gravado em {dados}. Grava com o gravador desta versão (gravar.bat).")
        return 1
    results = run(com_setup, dados)
    path = render(results, saida, demo=demo)
    for r in results:
        m = r["advice"]["main"] if r["advice"] else None
        print(f"  {r['car']} @ {r['track']}: {len(r['stints'])} stints, {len(r['history'])} testes")
        for m in [m, *r["advice"]["together"]] if m else []:
            p, tgt, n, note = m.changes[0]
            print(f"    Próxima mudança: {m.title} ({p.value.raw} -> {tgt.raw if tgt else '1 passo; o lado ainda não se sabe neste carro'})")
    print(f"Relatório de setup: {path}")
    if abrir:
        webbrowser.open(path.resolve().as_uri())
    return 0


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="driverdna", description="Driver DNA - protótipo")
    p.add_argument("comando", choices=["gravar", "analisar", "demo", "setup", "setup-calibrar", "setup-demo", "setup-historico"])
    p.add_argument("--dados", type=Path, default=BASE / "dados", help="pasta das voltas gravadas")
    p.add_argument("--saida", type=Path, default=BASE / "relatorio", help="pasta do relatório")
    p.add_argument("--nao-abrir", action="store_true", help="não abrir o relatório no browser")
    p.add_argument("--sim", choices=["iracing", "lmu"], default="iracing", help="simulador a gravar (por omissão iRacing)")
    p.add_argument("--pasta", type=Path, default=None, help="pasta com ficheiros .ibt (setup-historico)")
    p.add_argument("--carro", default="", help="só este carro (setup-historico), ex.: Corvette")
    a = p.parse_args(argv)

    if a.comando == "setup-historico":
        from .setup.historico import run as hist

        return hist(a.dados, a.pasta, a.carro)

    if a.comando == "gravar":
        if sys.platform != "win32":
            print("A gravação só funciona em Windows, com o simulador aberto.")
            return 1
        from .recorder import record

        if a.sim == "lmu":
            from .sources.lmu import LMUSource

            record(a.dados, [LMUSource()])
        else:
            from .sources.iracing import IRacingSource, irsdk

            if irsdk is None:
                print("Falta a biblioteca do iRacing. Corre o instalar.bat (ou: py -3 -m pip install pyirsdk).")
                return 1
            from .setup.calibrate import SetupLearner

            record(a.dados, [IRacingSource(on_setup=SetupLearner(a.dados))])
        return 0

    if a.comando == "setup":
        return _setup(a.dados, a.saida, not a.nao_abrir)

    if a.comando == "setup-calibrar":
        if sys.platform != "win32":
            print("A calibração só funciona em Windows, com o iRacing aberto.")
            return 1
        from .setup.calibrate import calibrate

        return calibrate(a.dados)

    if a.comando == "setup-demo":
        import shutil

        from .setup.demo import generate as gen_setup

        dados = BASE / "dados-setup-demo"
        shutil.rmtree(dados, ignore_errors=True)
        gen_setup(dados)
        return _setup(dados, BASE / "relatorio-demo", not a.nao_abrir, demo=True)

    if a.comando == "demo":
        from .demo import generate

        dados = a.dados if a.dados != BASE / "dados" else BASE / "dados-demo"
        n = generate(dados)
        print(f"{n} voltas simuladas criadas em {dados}")
        return _analisar(dados, a.saida if a.saida != BASE / "relatorio" else BASE / "relatorio-demo", not a.nao_abrir)

    return _analisar(a.dados, a.saida, not a.nao_abrir)


if __name__ == "__main__":
    sys.exit(main())
