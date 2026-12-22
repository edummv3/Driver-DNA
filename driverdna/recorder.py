"""Gravador: junta os frames de um simulador em voltas completas e guarda-as."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from .storage import save_lap

FORA_MAX_S = 1.0  # rodas fora durante menos do que isto, sem incidente, não estraga a volta
PARADO_MS = 0.5  # abaixo disto, nas boxes ou na garagem, o carro está parado: não se guardam amostras
ESPERA_OFICIAL_S = 3.0  # o iRacing publica o tempo oficial da volta pouco depois da meta: espera-se até isto
OFICIAL_MAX_DIF = 0.15  # o tempo oficial tem de bater com o contado pelas amostras (senão é de outra volta)


class LapAssembler:
    """Recebe frames e devolve voltas completas.

    Uma volta só é guardada se começou numa passagem pela meta que vimos
    (descarta a volta a meio quando se liga o gravador) e se tem a distância
    esperada. Voltas com incidente, boxes ou muito tempo fora de pista ficam
    marcadas como inválidas (com o motivo), mas são guardadas. Uma saída curta
    que o simulador não penaliza não invalida a volta.
    """

    def __init__(self, on_lap):
        self.on_lap = on_lap
        self.samples: list[dict] = []
        self.current_lap = None
        self.lap_started_at_line = False
        self.motivo = None
        self.fora_s = 0.0
        self.lap_count = 0
        self.volta_stint = 0  # voltas desde a última passagem pelas boxes (a volta de saída é a 1)
        self.session_stamp = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        self.pendente = None  # (volta, amostras, hora da meta, tempo oficial que havia antes)

    def _oficial(self, frame: dict):
        """Junta à volta acabada o tempo oficial do iRacing assim que ele chega; sem ele, fica o contado e diz-se."""
        out, s, t_cross, antes = self.pendente
        v = frame.get("last_lap") or 0.0
        if v > 0 and abs(v - antes) > 1e-6 and abs(v - out["lap_time"]) < OFICIAL_MAX_DIF:
            out["lap_time_amostras"] = out["lap_time"]
            out["lap_time"], out["tempo_oficial"] = round(v, 3), True
        elif frame["t"] - t_cross < ESPERA_OFICIAL_S:
            return
        else:
            out["tempo_oficial"] = False
        self.pendente = None
        self.on_lap(out, s)

    def flush(self):
        """Ao fechar: guarda a volta que ainda esperava pelo tempo oficial."""
        if self.pendente:
            out, s, _, _ = self.pendente
            out["tempo_oficial"] = False
            self.pendente = None
            self.on_lap(out, s)

    def push(self, frame: dict, meta: dict):
        if self.pendente:
            self._oficial(frame)
        lap = frame["lap"]
        if self.current_lap is None:
            self.current_lap = lap
        if lap != self.current_lap:
            # Passagem pela meta: fecha a volta anterior.
            if self.lap_started_at_line and self.samples:
                self._finish(frame["t"], meta)
            self.samples = []
            self.current_lap = lap
            self.lap_started_at_line = True
            self.motivo, self.fora_s = None, 0.0
        if not frame["ok"]:
            motivo = frame.get("motivo") or "outro"
            if motivo != "fora":
                self.motivo = self.motivo or motivo
            elif self.samples:
                self.fora_s += max(0.0, frame["t"] - self.samples[-1]["t"])
            if motivo == "boxes" and self.samples and abs(frame.get("speed", 1.0)) < PARADO_MS:
                # Parado nas boxes ou na garagem (pode ser uma hora): a volta já não conta e as
                # amostras paradas só enchiam a memória e o ficheiro da volta.
                return
        self.samples.append(frame)

    def _finish(self, t_cross: float, meta: dict):
        s = self.samples
        lap_time = t_cross - s[0]["t"]
        length = meta.get("track_length") or 0.0
        covered = s[-1]["dist"] - s[0]["dist"]
        complete = len(s) > 100 and (length <= 0 or covered > 0.95 * length)
        if not complete or lap_time <= 0:
            return
        self.lap_count += 1
        motivo = self.motivo or ("fora" if self.fora_s > FORA_MAX_S else None)
        # A app grava o dia todo: o aquecimento dos pneus conta-se desde a saída das boxes, não desde que a app abriu.
        self.volta_stint = 1 if motivo == "boxes" else self.volta_stint + 1
        out = dict(meta)
        out.update(
            lap_time=round(lap_time, 3),
            valid=motivo is None,
            lap_number=int(self.current_lap),
            lap_index=self.lap_count,
            recorded_at=self.session_stamp,
            volta_stint=self.volta_stint,
            feita_em=datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            samples=len(s),
        )
        if motivo:
            out["motivo"] = motivo
        if "fuel" in s[0]:
            out["fuel_used"] = round(s[0]["fuel"] - s[-1]["fuel"], 3)
        wear = {k: round(s[0]["wear" + k] - s[-1]["wear" + k], 5) for k in ("fl", "fr", "rl", "rr") if "wear" + k in s[0]}
        if wear:
            out["wear_lap"] = wear
        if "last_lap" in s[-1]:  # iRacing: espera pelo tempo oficial
            self.pendente = (out, s, t_cross, s[-1]["last_lap"])
            return
        self.on_lap(out, s)


def _fmt(t: float) -> str:
    m, s = divmod(t, 60)
    return f"{int(m)}:{s:06.3f}"


def record(root: Path, sources, idle_print_s: float = 5.0):
    """Ciclo principal: procura um simulador ativo e grava voltas até Ctrl+C."""
    root = Path(root)
    print(f"Driver DNA - gravador. As voltas ficam em: {root.resolve()}")
    names = " ou ".join(src.sim for src in sources)
    print(f"A procurar o {names}... (Ctrl+C para sair)")
    active = None
    assembler = None
    last_msg = 0.0
    misses = 0

    def on_lap(meta, samples):
        if hasattr(active, "drain_rivals"):
            rows, drivers = active.drain_rivals()
            if rows:
                meta = dict(meta, rivals=drivers)
                save_lap(root, meta, samples, rivals=rows)
                rows = None
            else:
                save_lap(root, meta, samples)
        else:
            save_lap(root, meta, samples)
        tag = "válida" if meta["valid"] else "inválida (fora de pista, incidente ou boxes)"
        print(f"  Volta {meta['lap_number']}: {_fmt(meta['lap_time'])}  [{tag}]  {meta['car']} @ {meta['track']}")

    try:
        while True:
            if active is None:
                for src in sources:
                    if src.connect():
                        active = src
                        assembler = LapAssembler(on_lap)
                        print(f"Ligado ao {src.sim}. Conduz e as voltas completas são gravadas.")
                        break
                else:
                    if time.time() - last_msg > idle_print_s:
                        print(f"  ...o {names} ainda não está aberto ou o carro não está em pista")
                        last_msg = time.time()
                    time.sleep(1.0)
                    continue
            frame = active.read()
            if frame is None:
                misses += 1
                if misses > 300:  # ~3 s sem dados novos: simulador em pausa, no menu ou fechado
                    print(f"Sem dados do {active.sim}. À espera de um simulador em pista...")
                    assembler.flush()
                    active.close()
                    active = None
                    misses = 0
                else:
                    active.wait()
                continue
            misses = 0
            meta = active.meta()
            if meta:
                assembler.push(frame, meta)
            active.wait()
    except KeyboardInterrupt:
        print("\nGravação terminada.")
    finally:
        if assembler is not None:
            assembler.flush()
        if active is not None:
            active.close()
