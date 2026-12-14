"""ha-bambulab compatible MQTT JSON command builders + safety interlocks."""
from __future__ import annotations

import copy
import math
from typing import Any, Callable


class SafetyInterlockError(ValueError):
    """Raised when a physical hardware safety rule blocks a command."""


PLA_TYPES = {"PLA", "PLA-CF", "PLA SILK", "PLA SILK+", "PLA MATTE", "PLA BASIC", "PLA+"}
DUAL_LIGHT_MODELS = frozenset({"H2D", "H2DPRO", "H2C", "H2S", "X2D"})
XCAM_MODULES = frozenset({
    "spaghetti_detector",
    "first_layer_inspector",
    "buildplate_marker_detector",
    "air_print_detector",
    "clumping_detector",
    "pileup_detector",
})
BUZZER_MODES: dict[str, int] = {
    "silent": 0,
    "alarm": 1,
    "beeping": 2,
    "0": 0,
    "1": 1,
    "2": 2,
}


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


def _gcode_payload(gcode: str) -> list[dict[str, Any]]:
    return [{"print": {"sequence_id": "0", "command": "gcode_line", "param": gcode}}]


def _led_payload(node: str, on: bool, pulse_ms: int = 500) -> dict[str, Any]:
    return {
        "system": {
            "sequence_id": "0",
            "command": "ledctrl",
            "led_node": node,
            "led_mode": "on" if on else "off",
            "led_on_time": pulse_ms,
            "led_off_time": pulse_ms,
            "loop_times": 0,
            "interval_time": 0,
        }
    }


def _global_tray_id(ams_id: int, slot_id: int) -> int:
    # AMS 3H units start at id=32 and encode global tray index in 256-slot strides.
    return ams_id * 256 + slot_id if ams_id >= 32 else ams_id * 4 + slot_id


def _build_chamber_light(params: dict[str, Any], _snap: dict[str, Any], model: str) -> list[dict[str, Any]]:
    on = bool(params.get("on", True))
    payloads = [_led_payload("chamber_light", on, pulse_ms=500)]
    if params.get("dual", False) or (model in DUAL_LIGHT_MODELS and params.get("include_light2", False)):
        payloads.append(_led_payload("chamber_light2", on, pulse_ms=500))
    return payloads


def _build_heatbed_light(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    return [_led_payload("heatbed_light", bool(params.get("on", True)), pulse_ms=0)]


def _build_speed_profile(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    level = int(params.get("level", 2))
    if level not in (1, 2, 3, 4):
        raise ValueError(f"Invalid speed level {level}; expected 1..4")
    return [{"print": {"sequence_id": "0", "command": "print_speed", "param": str(level)}}]


def _build_set_temperature(params: dict[str, Any], _snap: dict[str, Any], model: str) -> list[dict[str, Any]]:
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
    return _gcode_payload(gcode)


def _build_set_fan(params: dict[str, Any], _snap: dict[str, Any], model: str) -> list[dict[str, Any]]:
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
    return _gcode_payload(f"M106 {fan_map[fan]} S{pwm}\n")


def _build_set_airduct(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    mode_id = int(params.get("mode_id", 0))
    if mode_id not in (0, 1):
        raise ValueError("mode_id must be 0 (Cooling) or 1 (Heating & Filtration)")
    return [{"print": {"sequence_id": "0", "command": "set_airduct", "modeId": mode_id, "submode": -1}}]


def _build_move_axis(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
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
    return _gcode_payload(gcode)


def _build_skip_objects(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    obj_list = [int(x) for x in (params.get("obj_list") or [])]
    if not obj_list:
        raise ValueError("obj_list cannot be empty")
    return [{"print": {"sequence_id": "0", "command": "skip_objects", "obj_list": obj_list}}]


def _build_ams_drying(params: dict[str, Any], snap: dict[str, Any], model: str) -> list[dict[str, Any]]:
    ams_id = int(params.get("ams_id", 32 if model == "H3C" else 0))
    temp_c = int(params.get("temp_c", 65))
    duration_h = int(params.get("duration_hours", 8))
    mode = int(params.get("mode", 1))
    cooling_temp = 0
    zone_id = params.get("zone_id")
    if mode == 1:
        if not 35 <= temp_c <= 85:
            raise ValueError("Drying temperature must be 35..85 C")
        if not 1 <= duration_h <= 72:
            raise ValueError("Drying duration must be 1..72 hours")
        raw_cooling = params.get("cooling_temp_c")
        cooling_temp = max(45, int(45 if raw_cooling is None else raw_cooling))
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
            "cooling_temp": cooling_temp,
            "duration": duration_h if mode == 1 else 0,
            "humidity": 0,
            "mode": mode,
            "rotate_tray": bool(params.get("rotate_tray", False)),
            "filament": str(params.get("filament") or ""),
            "close_power_conflict": False,
        }
    }]


def _build_set_ams_filament(params: dict[str, Any], _snap: dict[str, Any], model: str) -> list[dict[str, Any]]:
    ams_id = int(params.get("ams_id", 32 if model == "H3C" else 0))
    tray_id = int(params["slot_id"])
    tray_info_idx = str(params["tray_info_idx"])
    color_hex = str(params.get("color_hex", "FFFFFFFF")).lstrip("#").upper()
    if len(color_hex) == 6:
        color_hex = f"{color_hex}FF"
    tray_type = str(params["tray_type"])
    nozzle_min = int(params.get("nozzle_temp_min", 230))
    nozzle_max = int(params.get("nozzle_temp_max", 260))
    global_tray = _global_tray_id(ams_id, tray_id)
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


def _build_project_file(params: dict[str, Any], _snap: dict[str, Any], model: str) -> list[dict[str, Any]]:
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


def _build_gcode(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    text = str(params.get("gcode") or "").strip()
    if not text:
        raise ValueError("gcode cannot be empty")
    gcode = text if text.endswith("\n") else f"{text}\n"
    return _gcode_payload(gcode)


def _build_extrude_retract(params: dict[str, Any], snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    direction = str(params.get("direction") or "extrude").strip().lower()
    if direction not in {"extrude", "retract"}:
        raise ValueError("direction must be 'extrude' or 'retract'")
    raw_dist = params.get("distance_mm")
    dist = 10 if raw_dist is None else int(raw_dist)
    if not 1 <= dist <= 50:
        raise ValueError("distance_mm must be between 1 and 50")
    force = bool(params.get("force", False))
    nozzle_c = (snap.get("thermals") or {}).get("nozzle_c")
    if isinstance(nozzle_c, (int, float)) and not isinstance(nozzle_c, bool) and nozzle_c < 170 and not force:
        raise SafetyInterlockError(
            f"Safety interlock: nozzle temperature ({nozzle_c} C) is below 170 C; heat nozzle or pass force=True."
        )
    signed = dist if direction == "extrude" else -dist
    return _gcode_payload(f"M83 \nG0 E{signed}.0 F900\n")


def _build_load_filament(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    external = bool(params.get("external", False))
    raw_ams = params.get("ams_id")
    ams_id = (255 if external else 0) if raw_ams is None else int(raw_ams)
    raw_slot = params.get("slot_id")
    slot_id = 0 if raw_slot is None else int(raw_slot)
    raw_temp = params.get("temperature")
    temperature = 0 if raw_temp is None else int(raw_temp)
    if external or ams_id in (254, 255):
        ams_id = 254 if ams_id == 254 else 255
        slot_id = 0
        target = 254
    else:
        if ams_id < 0:
            raise ValueError("ams_id must be >= 0")
        if slot_id < 0:
            raise ValueError("slot_id must be >= 0")
        target = _global_tray_id(ams_id, slot_id)
    return [{
        "print": {
            "command": "ams_change_filament",
            "sequence_id": "0",
            "ams_id": ams_id,
            "slot_id": slot_id,
            "target": target,
            "curr_temp": 0,
            "tar_temp": temperature,
        }
    }]


def _build_unload_filament(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    raw_ams = params.get("ams_id")
    ams_id = 255 if raw_ams is None else int(raw_ams)
    return [{
        "print": {
            "command": "ams_change_filament",
            "sequence_id": "0",
            "ams_id": ams_id,
            "slot_id": 255,
            "target": 255,
            "curr_temp": 0,
            "tar_temp": 0,
        }
    }]


def _build_read_rfid(params: dict[str, Any], _snap: dict[str, Any], model: str) -> list[dict[str, Any]]:
    raw_ams = params.get("ams_id")
    ams_id = 0 if raw_ams is None else int(raw_ams)
    raw_slot = params.get("slot_id")
    slot_id = 0 if raw_slot is None else int(raw_slot)
    if ams_id < 0 or slot_id < 0:
        raise ValueError("ams_id and slot_id must be >= 0")
    use_gcode = params.get("use_gcode")
    if use_gcode is None:
        use_gcode = model in {"H3C", "P3C"}
    if bool(use_gcode):
        return _gcode_payload(f"M620 R{_global_tray_id(ams_id, slot_id)}\n")
    return [{"print": {"sequence_id": "0", "command": "ams_get_rfid", "ams_id": ams_id, "slot_id": slot_id}}]


def _build_prompt_sound(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    return [{"print": {"sequence_id": "0", "command": "print_option", "sound_enable": bool(params.get("enable", True))}}]


def _build_buzzer(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    mode_raw = str(params.get("mode", "silent")).strip().lower()
    if mode_raw not in BUZZER_MODES:
        raise ValueError(f"Invalid buzzer mode: {mode_raw}")
    mode = BUZZER_MODES[mode_raw]
    if mode == 2:
        return [
            {"print": {"sequence_id": "0", "command": "buzzer_ctrl", "mode": 0, "reason": ""}},
            {"print": {"sequence_id": "0", "command": "buzzer_ctrl", "mode": 2, "reason": ""}},
        ]
    return [{"print": {"sequence_id": "0", "command": "buzzer_ctrl", "mode": mode, "reason": ""}}]


def _build_switch_camera(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    raw_cam = params.get("camera_id")
    camera_id = 4 if raw_cam is None else int(raw_cam)
    if camera_id not in (4, 5):
        raise ValueError("camera_id must be 4 or 5")
    return [{
        "camera": {
            "sequence_id": "0",
            "command": "change_liveview_cam_idx",
            "camera_id": camera_id,
            "peer_name": "studio",
            "version": 1,
        }
    }]


def _build_switch_tool(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    raw_tool = params.get("tool")
    tool = 0 if raw_tool is None else int(raw_tool)
    if not 0 <= tool <= 8:
        raise ValueError("tool must be 0..8")
    return _gcode_payload(f"T{tool}\n")


def _build_xcam_control(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    module_name = str(params.get("module_name") or "").strip()
    if module_name not in XCAM_MODULES:
        raise ValueError(f"Unknown xcam module_name: {module_name}")
    control = bool(params.get("control", True))
    print_halt = bool(params.get("print_halt", True))
    sens = str(params.get("halt_print_sensitivity", "medium")).strip().lower()
    if sens not in {"low", "medium", "high"}:
        raise ValueError("halt_print_sensitivity must be 'low', 'medium', or 'high'")
    return [{
        "xcam": {
            "sequence_id": "0",
            "command": "xcam_control_set",
            "module_name": module_name,
            "control": control,
            "print_halt": print_halt,
            "halt_print_sensitivity": sens,
        }
    }]


def _build_ams_user_setting(params: dict[str, Any], _snap: dict[str, Any], _model: str) -> list[dict[str, Any]]:
    raw_ams = params.get("ams_id")
    ams_id = 0 if raw_ams is None else int(raw_ams)
    if ams_id < 0:
        raise ValueError("ams_id must be >= 0")
    return [{
        "print": {
            "sequence_id": "0",
            "command": "ams_user_setting",
            "ams_id": ams_id,
            "startup_read_option": bool(params.get("startup_read_option", True)),
            "tray_read_option": bool(params.get("tray_read_option", True)),
            "calibrate_remain_flag": bool(params.get("calibrate_remain_flag", False)),
        }
    }]


_ActionHandler = Callable[[dict[str, Any], dict[str, Any], str], list[dict[str, Any]]]

_ACTION_HANDLERS: dict[str, _ActionHandler] = {
    "pause": lambda _p, _s, _m: [{"print": {"sequence_id": "0", "command": "pause"}}],
    "resume": lambda _p, _s, _m: [{"print": {"sequence_id": "0", "command": "resume"}}],
    "stop": lambda _p, _s, _m: [{"print": {"sequence_id": "0", "command": "stop"}}],
    "chamber_light": _build_chamber_light,
    "speed_profile": _build_speed_profile,
    "set_temperature": _build_set_temperature,
    "set_fan": _build_set_fan,
    "set_airduct": _build_set_airduct,
    "home": lambda _p, _s, _m: _gcode_payload("G28\n"),
    "move_axis": _build_move_axis,
    "skip_objects": _build_skip_objects,
    "ams_drying": _build_ams_drying,
    "set_ams_filament": _build_set_ams_filament,
    "project_file": _build_project_file,
    "heatbed_light": _build_heatbed_light,
    "gcode": _build_gcode,
    "extrude_retract": _build_extrude_retract,
    "load_filament": _build_load_filament,
    "unload_filament": _build_unload_filament,
    "retry_load_filament": lambda _p, _s, _m: [{"print": {"sequence_id": "0", "command": "ams_control", "param": "resume"}}],
    "done_load_filament": lambda _p, _s, _m: [{"print": {"sequence_id": "0", "command": "ams_control", "param": "done"}}],
    "read_rfid": _build_read_rfid,
    "prompt_sound": _build_prompt_sound,
    "buzzer": _build_buzzer,
    "switch_camera": _build_switch_camera,
    "switch_tool": _build_switch_tool,
    "xcam_control": _build_xcam_control,
    "ams_user_setting": _build_ams_user_setting,
}

SUPPORTED_ACTIONS: tuple[str, ...] = tuple(_ACTION_HANDLERS.keys())


def build_command_payloads(
    action: str,
    params: dict[str, Any],
    snapshot: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build exact MQTT command JSON dictionary list for a hub action."""
    snap = snapshot or {}
    model = (snap.get("model") or "H3C").upper()
    handler = _ACTION_HANDLERS.get(action)
    if handler is None:
        raise ValueError(f"Unsupported command action: {action}")
    return handler(params, snap, model)
