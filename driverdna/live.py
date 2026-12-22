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
from .setup import objetivo
from .setup.calibrate import SetupLearner
from .setup.table import ARRASTADOS, canon
from .sources.iracing import IRacingSource
from .storage import correcoes, save_lap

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
    out = {"setups": _setups(dados, metas), "total": len(metas), "com_setup": sum(1 for m in metas if m.get("setup")), "seguidas": 0,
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


def _setups(dados: Path, metas: list) -> list[dict]:
    """Os setups em desenvolvimento (carro, pista e tipo), o último usado primeiro. metas: por ordem de tempo."""
    tipo, out = objetivo.tipo_das_voltas(dados), {}
    for m in metas:
        if not m.get("setup"):
            continue
        c, p, t = m.get("car", "?"), m.get("track", "?"), tipo(m)
        s = out.pop((c, p, t), None) or {"chave": f"{c}|{p}|{t}", "carro": c, "pista": p, "tipo": t, "voltas": 0, "melhor": None, "seguidas": 0, "hash": None}
        s["voltas"] += 1
        s["quando"] = m.get("feita_em") or m.get("recorded_at", "")
        if m.get("valid") and m.get("lap_time"):
            s["melhor"] = min(s["melhor"] or m["lap_time"], m["lap_time"])
        if s["hash"] != m.get("setup_hash"):  # voltas limpas seguidas com os mesmos valores na garagem
            s["hash"], s["seguidas"] = m.get("setup_hash"), 0
        s["seguidas"] += bool(m.get("valid"))
        s["ultima"] = {"tempo": m.get("lap_time"), "limpa": bool(m.get("valid")), "motivo": m.get("motivo", "")}
        out[(c, p, t)] = s
    return list(out.values())[::-1]


class _Aprendiz(SetupLearner):
    def __init__(self, root: Path, ligacao: "Ligacao"):
        super().__init__(root, verbose=False)
        self.ligacao = ligacao

    def __call__(self, car: str, params: dict, info: dict | None = None):
        super().__call__(car, params, info)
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
        self.gravar = True  # grava sempre: só ficam guardadas voltas completas, por isso estar na garagem não grava nada
        self.carro = ""
        self.setup_lido = False
        self.parametros: list[tuple[str, bool]] = []
        self.eventos: list[tuple[str, str, str]] = []  # (hora, "aprendido" | "varios", texto), o mais recente primeiro
        self.leitura = ""
        self.voltas_guardadas = 0  # sobe a cada volta escrita em disco
        self.erro = ""
        self.arranque: dict = {}  # o que mudar antes de sair para a pista (referência + condições)
        self.novo: dict = {}  # o mesmo, no formato do relatório: serve para um carro ou pista ainda sem voltas
        self.em_pista = None  # chamado com a informação da sessão mal se sabe o carro e a pista (Garage 61)
        self._setup_atual = None
        self._arranque_t = float("-inf")
        self._stints: tuple = (None, [], None)  # (carro, pista, tipo, voltas, marca dos .ibt), stints, tabela: para a folha completa
        self._decide = None  # params -> (alturas, decisão sobre asa e alturas) (engine.aero_medida)
        self._aero_feito: tuple = (None, (None, None))  # (chave, resultado de _decide): a conta lê as retas e é lenta
        self._a_calcular = False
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

    def refaz(self):
        """O piloto mudou alguma coisa na app: o painel refaz-se já, sem esperar pelos 20 s."""
        self._arranque_t = float("-inf")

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
        if self.em_pista:
            self.em_pista(meta)
        if meta.get("sessao"):
            try:
                objetivo.guarda_jogo(self.dados, car, track, meta["sessao"])
            except OSError:
                traceback.print_exc()
        try:
            objetivo.na_garagem(self.dados, car, track)
        except OSError:
            traceback.print_exc()
        try:
            from .setup.arranque import plano, texto_tempo

            pl = plano(car, track, meta.get("cond") or {}, params, table)
            completo = self._completo(car, track, meta.get("cond") or {}, params)
            from .setup.params import onde_pt

            mud = ([{"titulo": m["nome"], "de": m["atual"], "para": m["proposto"], "porque": m["porque"],
                     "onde": onde_pt(params, m.get("pids", [])), "serve": m.get("serve", ""), "jogo": params[m["pids"][0]].name.split(" (")[0] if m.get("pids") and m["pids"][0] in params else ""}
                    for m in completo["mudancas"]]
                   if completo else [{"titulo": m["titulo"], "de": m["de"], "para": m["para"], "porque": m["porque"]} for m in pl["mudancas"]])
            from .setup.report import sem_voltas

            self.novo = sem_voltas(car, track, pl["condicoes"], params, table, pl, completo, aero=self._aero(params)[1], tipo=objetivo.ativo(self.dados, car, track))
            self.arranque = {"pista": track, "carro": car, "completo": bool(completo), "mudancas": mud,
                             "avisos": [a["txt"] for a in pl["avisos"]], "tempo": texto_tempo(pl),
                             "fonte": (pl.get("ref") or {}).get("fonte", "")}
        except Exception:
            traceback.print_exc()

    def _completo(self, car: str, track: str, cond: dict, params: dict) -> dict | None:
        """A folha completa (setup_completo) com as voltas guardadas deste carro e pista.
        Ler e analisar as voltas demora: faz-se noutro fio, só quando há voltas novas, para não perder telemetria."""
        from . import referencia
        from .setup import alturas

        chave = (car, track, objetivo.ativo(self.dados, car, track), self.voltas_guardadas, alturas.marca(), referencia.marca(self.dados))
        if self._stints[0] != chave and not self._a_calcular:
            self._a_calcular = True
            threading.Thread(target=self._calcula_stints, args=(chave,), daemon=True, name="folha").start()
        if self._stints[0] != chave or self._stints[2] is None:
            return None
        from .setup.setup_completo import gerar

        aero = self._aero(params)[1]
        return gerar(car, track, cond, params, self._stints[2], self._stints[1], aero=aero, tipo=chave[2])

    def _aero(self, params: dict) -> tuple:
        """(alturas, decisão sobre asa e alturas) do setup no carro. Corre no fio da telemetria a cada 20 s,
        por isso só se refaz quando mudam as voltas, os .ibt ou o setup."""
        if not self._decide:
            return None, None
        from .setup.params import setup_hash

        chave = (self._stints[0], setup_hash(params))
        if self._aero_feito[0] != chave:
            self._aero_feito = (chave, self._decide(params))
        return self._aero_feito[1]

    def _calcula_stints(self, chave: tuple):
        car, track, tipo, *_ = chave
        stints, table, decide = [], None, None
        try:
            from .setup.engine import aero_medida, analisa, build_stints
            from .setup.table import SetupTable
            from .storage import load_laps

            table = SetupTable(self.dados, car)
            stints = build_stints(objetivo.separa(self.dados, load_laps(self.dados)).get((car, track, tipo), [])).get((car, track), [])
            analisa(stints, table, self.dados)  # a tabela só muda em memória: o aprendiz da garagem é o único que a escreve
            try:
                decide = aero_medida(table, car, track, stints)
            except Exception:  # sem alturas a folha continua a sair
                traceback.print_exc()
        except Exception:
            traceback.print_exc()
        self._decide = decide
        self._stints, self._a_calcular = (chave, stints, table), False
        self._arranque_t = float("-inf")  # o ciclo refaz o painel já com a folha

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
            tipo = objetivo.ler(self.dados, meta.get("car", ""), meta.get("track", ""))["tipo"]
            if tipo:  # para nunca comparar voltas de qualificação com voltas de corrida
                meta = dict(meta, objetivo=tipo)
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
        self._montador = None
        try:
            self._le()
        finally:
            if self._montador is not None:
                self._montador.flush()  # a última volta não se perde à espera do tempo oficial

    def _le(self):
        ultimo = time.monotonic()
        while not self._parar.is_set():
            montador = self._montador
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
                if self._montador is not None:
                    self._montador.flush()
                self._montador = None
                self.fonte.drain_rivals()
                self._parar.wait(0.05)
                continue
            if montador is None:
                montador = self._montador = LapAssembler(self._volta)
            meta = self.fonte.meta()
            if meta:
                montador.push(frame, meta)
            self.fonte.wait()
