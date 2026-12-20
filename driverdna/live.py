"""Ligação ao iRacing para a app: um só fio de trabalho que calibra e grava.

Enquanto a app está aberta, este fio tenta ligar-se ao iRacing. Ligado, aprende
sempre os saltos do setup na garagem (o mesmo que `setup-calibrar`) e, quando a
gravação está ligada, guarda as voltas (o mesmo que `gravar`). A janela só lê
os atributos públicos; nunca fala com o SDK.
"""

from __future__ import annotations

import json
import threading
import time
import traceback
from pathlib import Path

from .recorder import LapAssembler
from .setup.calibrate import SetupLearner
from .setup.table import ARRASTADOS, canon
from .sources.iracing import IRacingSource
from .storage import correcoes, save_lap

ALVO_VOLTAS = 8
SEM_DADOS_S = 3.0


def parametros(table, params: dict) -> list[tuple[str, bool]]:
    """[(nome, já aprendido)] do que se ensina na garagem. O que o manual já diz não entra,
    nem o combustível, nem as alturas, que mudam sozinhas com o resto."""
    out, vistos = [], set()
    for p in sorted(params.values(), key=lambda q: (q.theme, q.pid)):
        if not p.adjustable or p.value is None or not p.value.is_number or canon(p.pid) in vistos:
            continue
        info = table.info(p)
        if info.source == "manual" or p.base == "fuel" or p.base in ARRASTADOS:
            continue
        vistos.add(canon(p.pid))
        lado = {"lf": " (frente)", "rf": " (frente)", "lr": " (trás)", "rr": " (trás)"}.get(p.loc)
        out.append((p.label + lado if lado else p.name, info.source == "aprendido"))
    return out


def resumo(dados: Path) -> dict:
    """O que já está gravado, só pelos metadados (rápido)."""
    metas, corrige = [], correcoes(dados)
    for f in Path(dados).rglob("*.json"):
        if not f.with_suffix(".csv.gz").exists():
            continue
        try:
            metas.append(dict(json.loads(f.read_text(encoding="utf-8")), **corrige.get(f.stem, {})))
        except (OSError, ValueError):
            continue
    metas.sort(key=lambda m: (m.get("recorded_at", ""), m.get("lap_index", 0)))
    out = {"total": len(metas), "com_setup": sum(1 for m in metas if m.get("setup")), "seguidas": 0,
           "carro": "", "pista": "", "ultimas": metas[-5:][::-1]}
    if metas:
        u = metas[-1]
        out["carro"], out["pista"] = u.get("car", "?"), u.get("track", "?")
        chave = (u.get("car"), u.get("track"), u.get("setup_hash"))
        if u.get("setup"):
            for m in reversed(metas):  # voltas limpas seguidas com o setup atual
                if (m.get("car"), m.get("track"), m.get("setup_hash")) != chave:
                    break
                out["seguidas"] += bool(m.get("valid"))
    return out


class _Aprendiz(SetupLearner):
    def __init__(self, root: Path, ligacao: "Ligacao"):
        super().__init__(root, verbose=False)
        self.ligacao = ligacao

    def __call__(self, car: str, params: dict):
        super().__call__(car, params)
        t, lig, hora = self.tables[car], self.ligacao, time.strftime("%H:%M:%S")
        lig.carro = car
        lig.parametros = parametros(t, params)
        lig.setup_lido = True
        lig.leitura = hora
        lig._setup_atual, lig._arranque_t = (car, params, t), float("-inf")  # o ciclo refaz o plano já a seguir
        if t.evento:
            lig.eventos = [(hora, *t.evento)] + lig.eventos[:2]
        print(f"[setup {hora}] {t.evento}")


class Ligacao(threading.Thread):
    """Estados: 'fechado' (sem iRacing), 'espera' (aberto, sem dados), 'ligado'."""

    def __init__(self, dados: Path, fonte=None):
        super().__init__(daemon=True, name="iracing")
        self.dados = Path(dados)
        self.estado = "fechado"
        self.gravar = False
        self.carro = ""
        self.setup_lido = False
        self.parametros: list[tuple[str, bool]] = []
        self.eventos: list[tuple[str, str, str]] = []  # (hora, "aprendido" | "varios", texto), o mais recente primeiro
        self.leitura = ""
        self.voltas_guardadas = 0  # sobe a cada volta escrita em disco
        self.erro = ""
        self.arranque: dict = {}  # o que mudar antes de sair para a pista (referência + condições)
        self._setup_atual = None
        self._arranque_t = float("-inf")
        self._parar = threading.Event()
        self._escritas: list[threading.Thread] = []
        self._aprendiz = _Aprendiz(self.dados, self)
        self.fonte = fonte or IRacingSource()
        self.fonte.on_setup = self._aprendiz

    def terminar(self, timeout: float = 10.0):
        self._parar.set()
        self.join(timeout)
        for t in self._escritas:
            t.join(timeout)

    def atualiza_arranque(self):
        """Mal se sabe o carro, a pista e o tempo: o que mudar já no setup."""
        if not self._setup_atual:
            return
        self._arranque_t = time.monotonic()
        car, params, table = self._setup_atual
        meta = self.fonte.meta() or {}
        track = meta.get("track", "")
        if not track:
            return
        try:
            from .setup.arranque import plano, texto_tempo

            pl = plano(car, track, meta.get("cond") or {}, params, table)
            self.arranque = {"pista": track, "carro": car,
                             "mudancas": [{"titulo": m["titulo"], "de": m["de"], "para": m["para"], "porque": m["porque"]} for m in pl["mudancas"]],
                             "avisos": [a["txt"] for a in pl["avisos"]], "tempo": texto_tempo(pl),
                             "fonte": (pl.get("ref") or {}).get("fonte", "")}
        except Exception:
            traceback.print_exc()

    # -- voltas ------------------------------------------------------------
    def _volta(self, meta: dict, samples: list):
        rows, drivers = self.fonte.drain_rivals()
        if rows:
            meta = dict(meta, rivals=drivers)
        # Escrever uma volta demora; fora deste fio não se perdem dados no início da volta seguinte.
        t = threading.Thread(target=self._escreve, args=(meta, samples, rows or None), name="volta")
        self._escritas = [x for x in self._escritas if x.is_alive()] + [t]
        t.start()

    def _escreve(self, meta, samples, rows):
        try:
            save_lap(self.dados, meta, samples, rivals=rows)
            self.voltas_guardadas += 1
            self.erro = ""
        except Exception as exc:
            traceback.print_exc()
            self.erro = f"Não consegui guardar a volta: {exc}"

    # -- ciclo -------------------------------------------------------------
    def run(self):
        from .setup import engine  # noqa: F401  carregado já, para não atrasar a leitura a meio de uma volta

        while not self._parar.is_set():
            try:
                self._ciclo()
            except Exception as exc:
                traceback.print_exc()
                self.erro = f"Houve um problema a ler o iRacing: {exc}"
            finally:
                self.fonte.close()
            self._parar.wait(1.0)
        self.estado = "fechado"

    def _ciclo(self):
        if not self.fonte.connect():
            self.estado, self.setup_lido = "fechado", False
            return
        if self.estado == "fechado":
            self.estado = "espera"
        montador = None
        ultimo = time.monotonic()
        while not self._parar.is_set():
            frame = self.fonte.read()
            if frame is None:
                if time.monotonic() - ultimo > SEM_DADOS_S:
                    self.estado = "espera"
                    return  # volta a ligar do zero; se o jogo fechou, passa a 'fechado'
                self.fonte.wait()
                continue
            ultimo = time.monotonic()
            if self.estado != "ligado":
                self.estado, self.erro = "ligado", ""
            if self._setup_atual and time.monotonic() - self._arranque_t > 20:
                self.atualiza_arranque()  # o tempo muda durante a sessão
            if not self.gravar:
                montador = None
                self.fonte.drain_rivals()
                self._parar.wait(0.05)
                continue
            if montador is None:
                montador = LapAssembler(self._volta)
            meta = self.fonte.meta()
            if meta:
                montador.push(frame, meta)
            self.fonte.wait()
