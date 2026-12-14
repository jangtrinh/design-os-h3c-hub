"""ha-bambulab compatible MQTT JSON command builders + safety interlocks."""
from __future__ import annotations

import copy
import math
from typing import Any


class SafetyInterlockError(ValueError):
    """Raised when a physical hardware safety rule blocks a command."""


PLA_TYPES = {"PLA", "PLA-CF", "PLA SILK", "PLA SILK+", "PLA MATTE", "PLA BASIC", "PLA+"}


def _is_pla_tray(tray: dict[str, Any]) -> bool:
    if not tray.get("loaded"):
        return False
    ftype = str(tray.get("filament_type") or "").upper()
    sbrand = str(tray.get("sub_brand") or "").upper()
    return ftype.startswith("PLA") or "PLA" in sbrand or ftype in PLA_TYPES


def validate_drying_safety(
    snapshot: dict[str, Any],
    ams_id: int,
    temp_c: int,
    zone_id: int | None = None,
    force_override: bool = False,
) -> None:
    """Enforce PLA softening guard: >= 55 C drying blocked if PLA spool shares zone."""
    if temp_c < 55 or force_override:
        return

    units = (snapshot.get("ams") or {}).get("units") or []
    target_unit = next((u for u in units if int(u.get("unit_id_int", -1)) == ams_id), None)
    if not target_unit:
        return

    trays = target_unit.get("trays") or []
    zones = target_unit.get("zones") or []

    slots_to_check: set[int] | None = None
    if zone_id is not None and zones:
        zone = next((z for z in zones if z.get("zone_id") == zone_id), None)
        if zone:
            slots_to_check = set(zone.get("ui_slots") or [])

    conflicts: list[str] = []
    for t in trays:
        ui_slot = t.get("ui_slot")
        if slots_to_check is not None and ui_slot not in slots_to_check:
            continue
        if _is_pla_tray(t):
            label = t.get("sub_brand") or t.get("filament_type") or "PLA"
            conflicts.append(f"Slot {ui_slot} ({label})")

    if conflicts:
        joined = ", ".join(conflicts)
        raise SafetyInterlockError(
            f"Safety interlock: cannot dry at {temp_c} °C because PLA spools are present in the same bay ({joined}). "
            "PLA softens at 55-60 °C. Remove PLA spools or pass force_override=True."
        )


def build_command_payloads(
    action: str,
    params: dict[str, Any],
    snapshot: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build exact MQTT command JSON dictionary list for a hub action."""
    snap = snapshot or {}
    model = (snap.get("model") or "H3C").upper()

    if action == "pause":
        return [{"print": {"sequence_id": "0", "command": "pause"}}]
    if action == "resume":
        return [{"print": {"sequence_id": "0", "command": "resume"}}]
    if action == "stop":
        return [{"print": {"sequence_id": "0", "command": "stop"}}]
    if action == "chamber_light":
        on = bool(params.get("on", True))
        return [{
            "system": {
                "sequence_id": "0",
                "command": "ledctrl",
                "led_node": "chamber_light",
                "led_mode": "on" if on else "off",
                "led_on_time": 500,
                "led_off_time": 500,
                "loop_times": 0,
                "interval_time": 0,
            }
        }]
    if action == "speed_profile":
        level = int(params.get("level", 2))
        if level not in (1, 2, 3, 4):
            raise ValueError(f"Invalid speed level {level}; expected 1..4")
        return [{"print": {"sequence_id": "0", "command": "print_speed", "param": str(level)}}]
    if action == "set_temperature":
        target = str(params.get("target") or "").lower()
        temp_c = int(params["temp_c"])
        if target == "nozzle":
            if not 0 <= temp_c <= 350:
                raise ValueError("Nozzle target out of range (0..350 C)")
            gcode = f"M104 S{temp_c}\n"
        elif target == "bed":
            if not 0 <= temp_c <= 120:
                raise ValueError("Bed target out of range (0..120 C)")
            gcode = f"M140 S{temp_c}\n"
        elif target == "chamber":
            if not 0 <= temp_c <= 70:
                raise ValueError("Chamber target out of range (0..70 C)")
            if model == "X1E":
                gcode = f"M141 S{temp_c}\n"
            elif temp_c > 40:
                gcode = f"M145 P1\nM141 S{temp_c}\n"
            else:
                gcode = f"M141 S{temp_c}\nM145 P0\n"
        else:
            raise ValueError(f"Unknown temperature target: {target}")
        return [{"print": {"sequence_id": "0", "command": "gcode_line", "param": gcode}}]

    if action == "set_fan":
        fan = str(params.get("fan") or "").lower()
        pct = max(0, min(100, int(params["pct"])))
        pct_bucket = round(pct / 10) * 10
        if fan == "chamber" and model == "H3C":
            return [{
                "print": {
                    "command": "set_fan",
                    "sequence_id": "0",
                    "fan_index": 15,
                    "speed": pct_bucket,
                }
            }]
        fan_map = {"part": "P1", "aux": "P2", "chamber": "P3", "secondary_aux": "P10"}
        if fan not in fan_map:
            raise ValueError(f"Unknown fan: {fan}")
        pwm = math.ceil(255 * pct_bucket / 100)
        return [{"print": {"sequence_id": "0", "command": "gcode_line", "param": f"M106 {fan_map[fan]} S{pwm}\n"}}]

    if action == "set_airduct":
        mode_id = int(params.get("mode_id", 0))
        if mode_id not in (0, 1):
            raise ValueError("mode_id must be 0 (Cooling) or 1 (Heating & Filtration)")
        return [{"print": {"sequence_id": "0", "command": "set_airduct", "modeId": mode_id, "submode": -1}}]

    if action == "home":
        return [{"print": {"sequence_id": "0", "command": "gcode_line", "param": "G28\n"}}]

    if action == "move_axis":
        axis = str(params.get("axis") or "").upper()
        if axis not in {"X", "Y", "Z"}:
            raise ValueError("axis must be X, Y, or Z")
        dist = float(params.get("distance_mm", 0))
        if abs(dist) > 50 or dist == 0:
            raise ValueError("Safe single jog must be nonzero and |distance_mm| <= 50 mm")
        speed = int(params.get("speed", 1500 if axis == "Z" else 3000))
        gcode = (
            f"M211 S\nM211 X1 Y1 Z1\nM1002 push_ref_mode\n"
            f"G91 \nG1 {axis}{dist:.1f} F{speed}\nM1002 pop_ref_mode\nM211 R\n"
        )
        return [{"print": {"sequence_id": "0", "command": "gcode_line", "param": gcode}}]

    if action == "skip_objects":
        obj_list = [int(x) for x in (params.get("obj_list") or [])]
        if not obj_list:
            raise ValueError("obj_list cannot be empty")
        return [{"print": {"sequence_id": "0", "command": "skip_objects", "obj_list": obj_list}}]

    if action == "ams_drying":
        ams_id = int(params.get("ams_id", 32 if model == "H3C" else 0))
        temp_c = int(params.get("temp_c", 65))
        duration_h = int(params.get("duration_hours", 8))
        mode = int(params.get("mode", 1))
        cooling_temp = int(params.get("cooling_temp_c", min(temp_c, 45)))
        zone_id = params.get("zone_id")
        if mode == 1:
            if not 35 <= temp_c <= 85:
                raise ValueError("Drying temperature must be 35..85 C")
            if not 1 <= duration_h <= 72:
                raise ValueError("Drying duration must be 1..72 hours")
            validate_drying_safety(
                snap,
                ams_id=ams_id,
                temp_c=temp_c,
                zone_id=int(zone_id) if zone_id is not None else None,
                force_override=bool(params.get("force_override", False)),
            )
        return [{
            "print": {
                "sequence_id": "0",
                "command": "ams_filament_drying",
                "ams_id": ams_id,
                "temp": temp_c if mode == 1 else 0,
                "cooling_temp": cooling_temp if mode == 1 else 0,
                "duration": duration_h if mode == 1 else 0,
                "humidity": 0,
                "mode": mode,
                "rotate_tray": bool(params.get("rotate_tray", False)),
                "filament": str(params.get("filament") or ""),
                "close_power_conflict": False,
            }
        }]

    if action == "set_ams_filament":
        ams_id = int(params.get("ams_id", 32 if model == "H3C" else 0))
        tray_id = int(params["slot_id"])
        tray_info_idx = str(params["tray_info_idx"])
        color_hex = str(params.get("color_hex", "FFFFFFFF")).lstrip("#").upper()
        if len(color_hex) == 6:
            color_hex = f"{color_hex}FF"
        tray_type = str(params["tray_type"])
        nozzle_min = int(params.get("nozzle_temp_min", 230))
        nozzle_max = int(params.get("nozzle_temp_max", 260))
        global_tray = ams_id * 256 + tray_id if ams_id >= 32 else ams_id * 4 + tray_id
        return [
            {
                "print": {
                    "sequence_id": "0",
                    "command": "ams_filament_setting",
                    "ams_id": ams_id,
                    "tray_id": tray_id,
                    "tray_info_idx": tray_info_idx,
                    "tray_color": color_hex,
                    "nozzle_temp_min": nozzle_min,
                    "nozzle_temp_max": nozzle_max,
                    "tray_type": tray_type,
                }
            },
            {
                "print": {
                    "sequence_id": "0",
                    "command": "extrusion_cali_sel",
                    "tray_id": global_tray,
                    "ams_id": ams_id,
                    "slot_id": tray_id,
                    "cali_idx": -1,
                    "filament_id": tray_info_idx,
                    "nozzle_diameter": "0.4",
                }
            },
        ]

    if action == "project_file":
        remote_path = str(params["remote_path"]).lstrip("/")
        plate = int(params.get("plate", 1))
        bed_leveling = bool(params.get("bed_leveling", True))
        flow_cali = bool(params.get("flow_cali", True))
        use_ams = bool(params.get("use_ams", True))
        ams_mapping = [int(x) for x in (params.get("ams_mapping") or [0])]
        url = (
            f"file:///sdcard/{remote_path}"
            if model in {"P1P", "P1S", "A1", "A1MINI"}
            else f"ftp:///{remote_path}"
        )
        return [{
            "print": {
                "sequence_id": 0,
                "command": "project_file",
                "param": f"Metadata/plate_{plate}.gcode",
                "url": url,
                "bed_type": "auto",
                "timelapse": bool(params.get("timelapse", True)),
                "bed_leveling": bed_leveling,
                "auto_bed_leveling": 1 if bed_leveling else 0,
                "flow_cali": flow_cali,
                "extrude_cali_flag": 1 if flow_cali else 0,
                "vibration_cali": bool(params.get("vibration_cali", False)),
                "layer_inspect": bool(params.get("layer_inspect", False)),
                "use_ams": use_ams,
                "ams_mapping": copy.deepcopy(ams_mapping),
                "subtask_name": str(params.get("subtask_name") or remote_path.rsplit("/", 1)[-1]),
                "profile_id": "0",
                "project_id": "0",
                "subtask_id": "0",
                "task_id": "0",
            }
        }]

    raise ValueError(f"Unsupported command action: {action}")
