"""Leitura da telemetria do iRacing pelo SDK oficial (memória partilhada).

Usa a biblioteca pyirsdk. Não precisa de plugin nem de configurar nada no
iRacing: basta o simulador estar aberto e o piloto em pista.

O que o iRacing dá em direto e o que não dá (e como o Driver DNA contorna):
- Velocidade de cada roda: não existe. Patinagem e bloqueios são estimados
  pelas rotações do motor face à velocidade e pela desaceleração (análise).
- Coordenadas do carro: não existem em direto. O desenho da pista é feito
  integrando a velocidade com o rumo do carro (Yaw).
- Temperaturas e desgaste dos pneus: só são atualizados quando o carro
  pára nas boxes, por isso não entram na análise volta a volta.
- ABS: existe a variável BrakeABSactive. O controlo de tração mede-se pela
  diferença entre o acelerador pedido (ThrottleRaw) e o aplicado (Throttle).
"""

from __future__ import annotations

import math
import re
import time

try:  # só existe em Windows, com pip install pyirsdk
    import irsdk  # type: ignore
except Exception:  # pragma: no cover
    irsdk = None

OFF_TRACK, ON_TRACK = 0, 3  # irsdk.TrkLoc
RIVAIS_MAX_S = 900.0  # só se guardam os outros carros dos últimos 15 minutos (a volta mais longa, Nordschleife, ~9 min)


def _km(text) -> float:
    """'5.51 km' -> 5510.0"""
    m = re.search(r"([\d.]+)\s*(km|mi)", str(text or ""))
    if not m:
        return 0.0
    v = float(m.group(1))
    return v * (1609.344 if m.group(2) == "mi" else 1000.0)


def _rpm(value) -> float:
    try:
        return float(str(value).split()[0])
    except (ValueError, IndexError):
        return 0.0


def nome_pista(wi: dict) -> str:
    """Nome da pista com o traçado, a partir da secção WeekendInfo (igual em direto e nos ficheiros .ibt)."""
    track = wi.get("TrackDisplayName") or wi.get("TrackName") or "?"
    cfg = wi.get("TrackConfigName")
    return f"{track} - {cfg}" if cfg else track


class IRacingSource:
    """Fonte de frames do iRacing. Devolve dicts no formato comum do gravador."""

    sim = "iRacing"

    def __init__(self, on_setup=None):
        self.on_setup = on_setup  # chamado com (carro, parâmetros, info) sempre que o setup muda
        self._rivals: list = []  # (t, carIdx, distância na volta, superfície) dos outros carros
        self._rival_ids: dict = {}  # carIdx -> {"car": ..., "class": ...}
        self._rival_tick = 0
        self._vars = None
        self.ir = None
        self._tick = None
        self._t_prev = None
        self._x = self._z = 0.0
        self._incidents = None
        self._meta = None
        self._info_update = -1
        self._sessao_num = None  # treino, qualificação ou corrida: a mesma ligação passa por todas

    # -- ligação ---------------------------------------------------------
    def connect(self) -> bool:
        if irsdk is None:
            return False
        if self.ir is None:
            self.ir = irsdk.IRSDK()
        try:
            if not (self.ir.is_initialized and self.ir.is_connected):
                self.ir.startup()
            return bool(self.ir.is_initialized and self.ir.is_connected)
        except Exception:
            return False

    def close(self):
        if self.ir is not None:
            try:
                self.ir.shutdown()
            except Exception:
                pass
        self.ir = None
        self._tick = None
        self._meta = None
        self._info_update = -1
        self._vars = None

    # -- informação da sessão (carro, classe, pista) ----------------------
    def _refresh_meta(self):
        ir = self.ir
        upd = ir.session_info_update
        if upd == self._info_update and self._meta and (self._sessao_num is None or ir["SessionNum"] == self._sessao_num):
            return
        self._sessao_num = ir["SessionNum"]
        self._info_update = upd
        if self._vars is None:
            self._vars = set(ir.var_headers_names or [])
        di = ir["DriverInfo"] or {}
        wi = ir["WeekendInfo"] or {}
        idx = di.get("DriverCarIdx")
        me = next((d for d in di.get("Drivers", []) if d.get("CarIdx") == idx), {})
        track = nome_pista(wi)
        my_class_id = me.get("CarClassID")
        self._rival_ids = {
            d.get("CarIdx"): {"car": d.get("CarScreenName") or "?", "class": d.get("CarClassShortName") or "",
                             "outra_classe": d.get("CarClassID") != my_class_id}
            for d in di.get("Drivers", [])
            if d.get("CarIdx") != idx and not d.get("CarIsPaceCar")
            and not d.get("IsSpectator")
        }
        car_class = me.get("CarClassShortName") or ""
        if not car_class or car_class.lower() in ("none", "hosted all cars"):
            car_class = me.get("CarScreenNameShort") or me.get("CarScreenName") or ""
        self._meta = {
            "sim": self.sim,
            "car": me.get("CarScreenName") or me.get("CarPath") or "?",
            "car_id": me.get("CarID"),  # os números do iRacing servem para achar o carro e a pista na Garage 61
            "track_id": wi.get("TrackID"),
            "car_class": car_class,
            "track": track,
            "track_length": _km(wi.get("TrackLength")),
            "max_rpm": _rpm(di.get("DriverCarRedLine")),
            "shift_light_rpm": _rpm(di.get("DriverCarSLShiftRPM")),
            # Ajudas que o carro tem: o iRacing só cria estas variáveis se o carro as tiver.
            "aids": {
                "abs": ir["dcABS"] is not None,  # carros com ABS fixo são detetados na análise (BrakeABSactive)
                "tc": ir["dcTractionControl"] is not None,
                "bias": ir["dcBrakeBias"] is not None,
            },
            "steer_max": float(ir["SteeringWheelAngleMax"] or 0.0),
        }
        try:
            from ..setup.objetivo import do_jogo

            self._meta["sessao"] = do_jogo((ir["SessionInfo"] or {}).get("Sessions") or [], self._sessao_num, di)
        except Exception as exc:  # sem isto o piloto escolhe na app
            print(f"  (aviso: não consegui ler o tipo de sessão: {exc})")
        # condições iniciais pela informação da sessão (os valores ao vivo substituem-nas)
        cond = {}
        for k, key in (("air_c", "TrackAirTemp"), ("track_c", "TrackSurfaceTemp")):
            m = re.search(r"(-?[\d.]+)\s*C", str(wi.get(key, "")))
            if m:
                cond[k] = float(m.group(1))
        if cond:
            self._meta["cond"] = cond
        # Setup do carro (secção CarSetup): fica guardado com cada volta para se
        # saber com que setup foi feita e para comparar antes / depois.
        try:
            from ..setup.params import read_setup, setup_hash, to_path_dict, to_raw_dict

            params = read_setup(ir["CarSetup"] or {})
            if params:
                self._meta["setup"] = to_raw_dict(params)
                self._meta["setup_hash"] = setup_hash(params)
                self._meta["setup_paths"] = to_path_dict(params)
                # Nome do ficheiro de setup carregado e se já foi mexido: um setup tal como veio do ficheiro
                # (oficial do iRacing, comprado ou partilhado) fica na biblioteca de exemplos.
                info = {"nome": di.get("DriverSetupName") or "", "modificado": di.get("DriverSetupIsModified", 1),
                        "pista": track}
                self._meta["setup_nome"] = info["nome"]
                if self.on_setup:
                    # Os dois que recebem (aprendiz da app e SetupLearner do gravar) aceitam o 3.º argumento.
                    # Antes havia aqui um 'except TypeError' que, com um erro dentro do aprendiz, o chamava duas vezes.
                    self.on_setup(self._meta["car"], params, info)
        except Exception as exc:  # o gravador nunca pára por causa do setup
            print(f"  (aviso: não consegui ler o setup: {exc})")

    # -- frames ------------------------------------------------------------
    def read(self):
        ir = self.ir
        if ir is None or not ir.is_connected:
            return None
        ir.freeze_var_buffer_latest()
        try:
            tick = ir["SessionTick"]
            if tick == self._tick:
                return None
            self._tick = tick
            self._refresh_meta()

            t = float(ir["SessionTime"])
            speed = float(ir["Speed"] or 0.0)
            yaw = float(ir["Yaw"] or 0.0)
            if self._t_prev is not None and 0 < t - self._t_prev < 0.5:
                dt = t - self._t_prev
                self._x += speed * math.cos(yaw) * dt
                self._z += speed * math.sin(yaw) * dt
            self._t_prev = t

            steer_max = float(ir["SteeringWheelAngleMax"] or 0.0) or 7.85
            pct = float(ir["LapDistPct"] or 0.0)
            incidents = ir["PlayerCarMyIncidentCount"]
            new_incident = self._incidents is not None and incidents is not None and incidents > self._incidents
            self._incidents = incidents
            # A volta conta como no jogo: perde-se com um incidente (1x ou mais) ou nas boxes.
            # Uma saída curta sem incidente não a estraga; quem decide é o LapAssembler.
            surface = ir["PlayerTrackSurface"]
            if new_incident:
                motivo = "incidente"
            elif not ir["IsOnTrack"] or ir["OnPitRoad"] or surface not in (OFF_TRACK, ON_TRACK):
                motivo = "boxes"
            else:
                motivo = "fora" if surface == OFF_TRACK else None
            abs_on = ir["BrakeABSactive"]

            frame = {
                "t": t,
                "lap": int(ir["Lap"] or 0),
                "dist": float(ir["LapDist"] or 0.0),
                "speed": speed,
                "throttle": float(ir["ThrottleRaw"] if ir["ThrottleRaw"] is not None else ir["Throttle"]),
                "brake": float(ir["BrakeRaw"] if ir["BrakeRaw"] is not None else ir["Brake"]),
                "thr_f": float(ir["Throttle"] or 0.0),  # depois do controlo de tração
                "brk_f": float(ir["Brake"] or 0.0),
                "steer": float(ir["SteeringWheelAngle"] or 0.0) / steer_max,
                "gear": int(ir["Gear"] or 0),
                "rpm": float(ir["RPM"] or 0.0),
                "lat_acc": float(ir["LatAccel"] or 0.0),
                "long_acc": float(ir["LongAccel"] or 0.0),
                "yaw_rate": float(ir["YawRate"] or 0.0),
                "vlat": float(ir["VelocityY"] or 0.0),
                "vlong": float(ir["VelocityX"] or 0.0),
                "x": self._x,
                "z": self._z,
                "fuel": float(ir["FuelLevel"] or 0.0),
                "sector": 1 if pct < 1 / 3 else (2 if pct < 2 / 3 else 0),
                "ok": motivo is None,
                "motivo": motivo,
                "last_lap": float(ir["LapLastLapTime"] or 0.0),  # tempo oficial da volta anterior (chega pouco depois da meta)
            }
            if abs_on is not None:
                frame["abs_on"] = float(bool(abs_on))
            # Condições da pista (mudam devagar): temperatura, chuva, pista molhada
            if self._meta is not None and self._rival_tick % 60 == 0:
                vs0 = self._vars or set()
                cond = {}
                for k, name in (("air_c", "AirTemp"), ("track_c", "TrackTempCrew"), ("wetness", "TrackWetness"),
                                ("rain_pct", "Precipitation"), ("declared_wet", "WeatherDeclaredWet")):
                    if name in vs0 and ir[name] is not None:
                        cond[k] = float(ir[name])
                if "rain_pct" in cond:
                    cond["rain_pct"] *= 100.0
                if cond:
                    self._meta["cond"] = cond
            # Outros carros, a ~10 Hz: referência de velocidade em reta e, de qualquer classe, quem te dá vácuo
            self._rival_tick += 1
            if self._rival_ids and self._rival_tick % 6 == 0 and self._meta and self._meta.get("track_length"):
                pcts = ir["CarIdxLapDistPct"] or []
                surf = ir["CarIdxTrackSurface"] or []
                L = self._meta["track_length"]
                for ci in self._rival_ids:
                    if ci is not None and ci < len(pcts) and pcts[ci] >= 0:
                        self._rivals.append((round(t, 3), ci, round(pcts[ci] * L, 2), surf[ci] if ci < len(surf) else -1))
            # Na garagem ou nas boxes não fecha volta nenhuma e as amostras acumulavam-se sem fim
            # (memória e um ficheiro enorme na volta seguinte). Uma volta nunca dura mais do que isto.
            if self._rival_tick % 600 == 0 and self._rivals:
                self._rivals = [r for r in self._rivals if t - RIVAIS_MAX_S <= r[0] <= t]
            # Canais extra para o setup, só se o carro os tiver
            vs = self._vars or set()
            for c, pre in (("lf", "LF"), ("rf", "RF"), ("lr", "LR"), ("rr", "RR")):
                if f"{pre}shockVel" in vs:
                    frame[f"{c}_shock_vel"] = float(ir[f"{pre}shockVel"] or 0.0)
                if f"{pre}rideHeight" in vs:
                    frame[f"{c}_rh"] = float(ir[f"{pre}rideHeight"] or 0.0)
            if "VertAccel" in vs:  # o peso em cima dos pneus: inclinação da pista, lombas e compressões
                frame["vert_acc"] = float(ir["VertAccel"] or 0.0)
            for k, name in (("dc_bias", "dcBrakeBias"), ("dc_abs", "dcABS"), ("dc_tc", "dcTractionControl")):
                if name in vs:
                    frame[k] = float(ir[name] or 0.0)
            return frame
        finally:
            ir.unfreeze_var_buffer_latest()

    def meta(self):
        return self._meta

    def drain_rivals(self):
        """Devolve e limpa as amostras dos outros carros desde a última volta."""
        rows, self._rivals = self._rivals, []
        return rows, {str(k): v for k, v in self._rival_ids.items()}

    def wait(self):
        time.sleep(1 / 120)  # o iRacing atualiza a 60 Hz; lemos a 120 Hz e ignoramos repetidos
