"""Leitura da telemetria do Le Mans Ultimate.

O LMU expõe a telemetria através do plugin rFactor 2 Shared Memory Map
(rFactor2SharedMemoryMapPlugin64.dll). As estruturas abaixo espelham, byte a
byte, o rF2State.h desse plugin (#pragma pack(1), Windows 64 bits):
https://github.com/TheIronWolfModding/rF2SharedMemoryMapPlugin/blob/master/Include/rF2State.h
"""

from __future__ import annotations

import ctypes
import math
import mmap
import time

MAX_VEHICLES = 128
SHM_TELEMETRY = "$rFactor2SMMP_Telemetry$"
SHM_SCORING = "$rFactor2SMMP_Scoring$"

c_f64 = ctypes.c_double
c_f32 = ctypes.c_float
c_i32 = ctypes.c_int32
c_u32 = ctypes.c_uint32
c_i16 = ctypes.c_int16
c_i8 = ctypes.c_int8
c_u8 = ctypes.c_uint8
c_u16 = ctypes.c_uint16


class _Packed(ctypes.Structure):
    _pack_ = 1


class rF2Wheel(_Packed):
    _fields_ = [
        ("suspension_deflection", c_f64),
        ("ride_height", c_f64),
        ("susp_force", c_f64),
        ("brake_temp", c_f64),
        ("brake_pressure", c_f64),
        ("rotation", c_f64),
        ("lateral_patch_vel", c_f64),
        ("longitudinal_patch_vel", c_f64),
        ("lateral_ground_vel", c_f64),
        ("longitudinal_ground_vel", c_f64),
        ("camber", c_f64),
        ("lateral_force", c_f64),
        ("longitudinal_force", c_f64),
        ("tire_load", c_f64),
        ("grip_fract", c_f64),
        ("pressure", c_f64),
        ("temperature", c_f64 * 3),
        ("wear", c_f64),
        ("terrain_name", c_u8 * 16),
        ("surface_type", c_u8),
        ("flat", c_u8),
        ("detached", c_u8),
        ("static_undeflected_radius", c_u8),
        ("vertical_tire_deflection", c_f64),
        ("wheel_ylocation", c_f64),
        ("toe", c_f64),
        ("tire_carcass_temperature", c_f64),
        ("tire_inner_layer_temperature", c_f64 * 3),
        ("_expansion", c_u8 * 24),
    ]


class rF2VehicleTelemetry(_Packed):
    _fields_ = [
        ("id", c_i32),
        ("delta_time", c_f64),
        ("elapsed_time", c_f64),
        ("lap_number", c_i32),
        ("lap_start_et", c_f64),
        ("vehicle_name", c_u8 * 64),
        ("track_name", c_u8 * 64),
        ("pos", c_f64 * 3),
        ("local_vel", c_f64 * 3),
        ("local_accel", c_f64 * 3),
        ("ori", (c_f64 * 3) * 3),
        ("local_rot", c_f64 * 3),
        ("local_rot_accel", c_f64 * 3),
        ("gear", c_i32),
        ("engine_rpm", c_f64),
        ("engine_water_temp", c_f64),
        ("engine_oil_temp", c_f64),
        ("clutch_rpm", c_f64),
        ("unfiltered_throttle", c_f64),
        ("unfiltered_brake", c_f64),
        ("unfiltered_steering", c_f64),
        ("unfiltered_clutch", c_f64),
        ("filtered_throttle", c_f64),
        ("filtered_brake", c_f64),
        ("filtered_steering", c_f64),
        ("filtered_clutch", c_f64),
        ("steering_shaft_torque", c_f64),
        ("front3rd_deflection", c_f64),
        ("rear3rd_deflection", c_f64),
        ("front_wing_height", c_f64),
        ("front_ride_height", c_f64),
        ("rear_ride_height", c_f64),
        ("drag", c_f64),
        ("front_downforce", c_f64),
        ("rear_downforce", c_f64),
        ("fuel", c_f64),
        ("engine_max_rpm", c_f64),
        ("scheduled_stops", c_u8),
        ("overheating", c_u8),
        ("detached", c_u8),
        ("headlights", c_u8),
        ("dent_severity", c_u8 * 8),
        ("last_impact_et", c_f64),
        ("last_impact_magnitude", c_f64),
        ("last_impact_pos", c_f64 * 3),
        ("engine_torque", c_f64),
        ("current_sector", c_i32),
        ("speed_limiter", c_u8),
        ("max_gears", c_u8),
        ("front_tire_compound_index", c_u8),
        ("rear_tire_compound_index", c_u8),
        ("fuel_capacity", c_f64),
        ("front_flap_activated", c_u8),
        ("rear_flap_activated", c_u8),
        ("rear_flap_legal_status", c_u8),
        ("ignition_starter", c_u8),
        ("front_tire_compound_name", c_u8 * 18),
        ("rear_tire_compound_name", c_u8 * 18),
        ("speed_limiter_available", c_u8),
        ("anti_stall_activated", c_u8),
        ("_unused", c_u8 * 2),
        ("visual_steering_wheel_range", c_f32),
        ("rear_brake_bias", c_f64),
        ("turbo_boost_pressure", c_f64),
        ("physics_to_graphics_offset", c_f32 * 3),
        ("physical_steering_wheel_range", c_f32),
        ("battery_charge_fraction", c_f64),
        ("electric_boost_motor_torque", c_f64),
        ("electric_boost_motor_rpm", c_f64),
        ("electric_boost_motor_temperature", c_f64),
        ("electric_boost_water_temperature", c_f64),
        ("electric_boost_motor_state", c_u8),
        ("_expansion", c_u8 * 111),
        ("wheels", rF2Wheel * 4),
    ]


class rF2TelemetryHeader(_Packed):
    _fields_ = [
        ("version_update_begin", c_u32),
        ("version_update_end", c_u32),
        ("bytes_updated_hint", c_i32),
        ("num_vehicles", c_i32),
    ]


class rF2Telemetry(_Packed):
    _fields_ = [
        ("header", rF2TelemetryHeader),
        ("vehicles", rF2VehicleTelemetry * MAX_VEHICLES),
    ]


class rF2VehicleScoring(_Packed):
    _fields_ = [
        ("id", c_i32),
        ("driver_name", c_u8 * 32),
        ("vehicle_name", c_u8 * 64),
        ("total_laps", c_i16),
        ("sector", c_i8),
        ("finish_status", c_i8),
        ("lap_dist", c_f64),
        ("path_lateral", c_f64),
        ("track_edge", c_f64),
        ("best_sector1", c_f64),
        ("best_sector2", c_f64),
        ("best_lap_time", c_f64),
        ("last_sector1", c_f64),
        ("last_sector2", c_f64),
        ("last_lap_time", c_f64),
        ("cur_sector1", c_f64),
        ("cur_sector2", c_f64),
        ("num_pitstops", c_i16),
        ("num_penalties", c_i16),
        ("is_player", c_u8),
        ("control", c_i8),
        ("in_pits", c_u8),
        ("place", c_u8),
        ("vehicle_class", c_u8 * 32),
        ("time_behind_next", c_f64),
        ("laps_behind_next", c_i32),
        ("time_behind_leader", c_f64),
        ("laps_behind_leader", c_i32),
        ("lap_start_et", c_f64),
        ("pos", c_f64 * 3),
        ("local_vel", c_f64 * 3),
        ("local_accel", c_f64 * 3),
        ("ori", (c_f64 * 3) * 3),
        ("local_rot", c_f64 * 3),
        ("local_rot_accel", c_f64 * 3),
        ("headlights", c_u8),
        ("pit_state", c_u8),
        ("server_scored", c_u8),
        ("individual_phase", c_u8),
        ("qualification", c_i32),
        ("time_into_lap", c_f64),
        ("estimated_lap_time", c_f64),
        ("pit_group", c_u8 * 24),
        ("flag", c_u8),
        ("under_yellow", c_u8),
        ("count_laps_invalid_flags", c_u8),
        ("in_garage_stall", c_u8),
        ("upgrade_pack", c_u8 * 16),
        ("pit_lap_dist", c_f32),
        ("best_lap_sector1", c_f32),
        ("best_lap_sector2", c_f32),
        ("_expansion", c_u8 * 48),
    ]


class rF2ScoringInfo(_Packed):
    _fields_ = [
        ("track_name", c_u8 * 64),
        ("session", c_i32),
        ("current_et", c_f64),
        ("end_et", c_f64),
        ("max_laps", c_i32),
        ("lap_dist", c_f64),
        ("_results_stream_ptr", c_u8 * 8),
        ("num_vehicles", c_i32),
        ("game_phase", c_u8),
        ("yellow_flag_state", c_i8),
        ("sector_flag", c_i8 * 3),
        ("start_light", c_u8),
        ("num_red_lights", c_u8),
        ("in_realtime", c_u8),
        ("player_name", c_u8 * 32),
        ("plr_file_name", c_u8 * 64),
        ("dark_cloud", c_f64),
        ("raining", c_f64),
        ("ambient_temp", c_f64),
        ("track_temp", c_f64),
        ("wind", c_f64 * 3),
        ("min_path_wetness", c_f64),
        ("max_path_wetness", c_f64),
        ("game_mode", c_u8),
        ("is_password_protected", c_u8),
        ("server_port", c_u16),
        ("server_public_ip", c_u32),
        ("max_players", c_i32),
        ("server_name", c_u8 * 32),
        ("start_et", c_f32),
        ("avg_path_wetness", c_f64),
        ("_expansion", c_u8 * 200),
        ("_pointer2", c_u8 * 8),
    ]


class rF2ScoringHeader(_Packed):
    _fields_ = [
        ("version_update_begin", c_u32),
        ("version_update_end", c_u32),
        ("bytes_updated_hint", c_i32),
    ]


class rF2Scoring(_Packed):
    _fields_ = [
        ("header", rF2ScoringHeader),
        ("scoring_info", rF2ScoringInfo),
        ("vehicles", rF2VehicleScoring * MAX_VEHICLES),
    ]


def _text(raw) -> str:
    return bytes(raw).split(b"\0", 1)[0].decode("latin-1", "replace").strip()


def _read_consistent(shm: mmap.mmap, struct_type, timeout_s: float = 0.1):
    """Copia a região só quando version_update_begin == version_update_end."""
    deadline = time.perf_counter() + timeout_s
    size = ctypes.sizeof(struct_type)
    while True:
        shm.seek(0)
        raw = shm.read(size)
        obj = struct_type.from_buffer_copy(raw)
        hdr = obj.header
        if hdr.version_update_begin == hdr.version_update_end:
            return obj
        if time.perf_counter() > deadline:
            return None


class LMUSource:
    """Fonte de frames do LMU. Devolve dicts no formato comum do gravador."""

    sim = "LMU"

    def __init__(self):
        self._tel = None
        self._sco = None
        self._last_et = None
        self._last_lap = None
        self._dist = 0.0
        self._meta = None

    def connect(self) -> bool:
        try:
            self._tel = mmap.mmap(-1, ctypes.sizeof(rF2Telemetry), SHM_TELEMETRY, access=mmap.ACCESS_READ)
            self._sco = mmap.mmap(-1, ctypes.sizeof(rF2Scoring), SHM_SCORING, access=mmap.ACCESS_READ)
        except (OSError, TypeError, ValueError):
            return False
        sco = _read_consistent(self._sco, rF2Scoring)
        # Sem o plugin ativo a memória existe mas está a zeros.
        return bool(sco and sco.header.version_update_end > 0)

    def close(self):
        for m in (self._tel, self._sco):
            if m is not None:
                m.close()
        self._tel = self._sco = None

    def _player(self, sco: rF2Scoring):
        n = max(0, min(sco.scoring_info.num_vehicles, MAX_VEHICLES))
        for i in range(n):
            v = sco.vehicles[i]
            if v.is_player:
                return v
        return None

    def read(self):
        """Lê um frame novo. Devolve None se não houver dados novos."""
        tel = _read_consistent(self._tel, rF2Telemetry)
        sco = _read_consistent(self._sco, rF2Scoring)
        if tel is None or sco is None:
            return None
        pv = self._player(sco)
        if pv is None:
            return None
        car = None
        for i in range(max(0, min(tel.header.num_vehicles, MAX_VEHICLES))):
            if tel.vehicles[i].id == pv.id:
                car = tel.vehicles[i]
                break
        if car is None:
            return None
        et = car.elapsed_time
        if self._last_et is not None and et <= self._last_et:
            return None  # mesmo frame (ou pausa)

        lv = car.local_vel
        speed = math.sqrt(lv[0] ** 2 + lv[1] ** 2 + lv[2] ** 2)

        # O plugin não dá distância na volta à frequência da telemetria:
        # integramos a velocidade e recomeçamos a zero em cada nova volta.
        if self._last_lap is None or car.lap_number != self._last_lap:
            self._dist = 0.0
        elif self._last_et is not None:
            self._dist += speed * (et - self._last_et)
        self._last_lap = car.lap_number
        self._last_et = et

        self._meta = {
            "sim": self.sim,
            "car": _text(car.vehicle_name) or _text(pv.vehicle_name),
            "car_class": _text(pv.vehicle_class),
            "track": _text(sco.scoring_info.track_name) or _text(car.track_name),
            "track_length": float(sco.scoring_info.lap_dist),
        }
        on_track = (not pv.in_pits) and pv.in_garage_stall == 0 and pv.control == 0
        self._meta["max_rpm"] = float(car.engine_max_rpm)
        w = car.wheels
        frame = {
            "t": et,
            "lap": int(car.lap_number),
            "dist": self._dist,
            "speed": speed,
            "throttle": float(car.unfiltered_throttle),
            "brake": float(car.unfiltered_brake),
            "thr_f": float(car.filtered_throttle),  # depois do TC
            "brk_f": float(car.filtered_brake),  # depois do ABS
            "steer": float(car.unfiltered_steering),
            "gear": int(car.gear),
            "rpm": float(car.engine_rpm),
            # Eixos locais do rF2: x = lateral, y = vertical, z = longitudinal (positivo para trás).
            "lat_acc": float(car.local_accel[0]),
            "long_acc": -float(car.local_accel[2]),
            "yaw_rate": float(car.local_rot[1]),
            "vlat": float(lv[0]),
            "vlong": -float(lv[2]),
            "x": float(car.pos[0]),
            "z": float(car.pos[2]),
            "fuel": float(car.fuel),
            "sector": int(car.current_sector),
            "ok": bool(on_track),
        }
        for i, k in enumerate(("fl", "fr", "rl", "rr")):
            wh = w[i]
            frame["w" + k] = abs(float(wh.rotation))  # rad/s
            frame["t" + k] = float(wh.temperature[1]) - 273.15  # centro do piso, Kelvin -> °C
            frame["p" + k] = float(wh.pressure)  # kPa
            frame["b" + k] = float(wh.brake_temp)  # °C
            frame["wear" + k] = float(wh.wear)
        return frame

    def meta(self):
        return self._meta

    def wait(self):
        time.sleep(1 / 100)  # o plugin atualiza a ~50 Hz; lemos a 100 Hz e ignoramos repetidos
