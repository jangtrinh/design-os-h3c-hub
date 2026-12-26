"""Sanitized stateful MQTT payload merger and normalizer for Bambu Lab H3C / multi-model printers."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import math
from typing import Any

from backend.config import mask_serial, sanitize_value
from backend.protocol.constants import (
    AIRDUCT_MODES,
    KNOWN_HEX_COLORS,
    PrintFlag3Values,
    PrintFun2Values,
    PrintFunValues,
    SPEED_PROFILES,
    STAGES,
    WIDE_SPOOL_IDS,
    HomeFlagValues,
    StatFlagValues,
    get_model_capabilities,
)
from backend.protocol.hms_decoder import HMSDecoder


CONTROL_MODE_FIELDS = ("fun", "flag3")
# Lists whose entries a partial report updates one by one, with the field that identifies an entry.
# Every other list (alerts, lights, skipped objects) arrives complete and replaces the old one.
_KEYED_LISTS = {"ams": "id", "tray": "id", "zone_info": "zone_id", "vir_slot": "id"}


def is_full_report(print_payload: dict[str, Any]) -> bool:
    """True for a complete status frame; partial frames carry a non-zero `msg`."""
    return print_payload.get("command") == "push_status" and not print_payload.get("msg")


def _still_identified(name: str, slot: dict[str, Any]) -> bool:
    """Bit 0 of the state is "spool in slot", bit 1 "its filament data is known"; the old enum's 3 means loaded.

    Wide spools are reported as 257, without bit 1, even when their filament data is known.
    """
    needed = 0b01 if name == "vir_slot" else 0b11
    state = _to_int(slot.get("state"))
    return state is not None and state & needed == needed


def _merge_keyed_list(name: str, base: list[Any], delta: list[Any], id_field: str) -> list[Any]:
    out = {str(item.get(id_field)): item for item in base if isinstance(item, dict)}
    for item in delta:
        if not isinstance(item, dict):
            continue
        key = str(item.get(id_field))
        emptied = name in {"tray", "vir_slot"} and item.keys() <= {"id", "state"} and not _still_identified(name, item)
        out[key] = copy.deepcopy(item) if emptied or key not in out else _merge_dict(out[key], item, partial=True)
    return list(out.values())


def _merge_dict(base: dict[str, Any], delta: dict[str, Any], partial: bool) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in delta.items():
        old = out.get(k)
        if isinstance(v, dict) and isinstance(old, dict):
            out[k] = _merge_dict(old, v, partial)
        elif partial and k in _KEYED_LISTS and isinstance(v, list) and isinstance(old, list):
            out[k] = _merge_keyed_list(k, old, v, _KEYED_LISTS[k])
        else:
            out[k] = copy.deepcopy(v)
    return out


def deep_merge_print_state(base: dict[str, Any], delta: dict[str, Any]) -> dict[str, Any]:
    """Merge an MQTT `print` payload into the retained printer state."""
    if not isinstance(delta, dict):
        return base
    return _merge_dict(base, delta, partial=not is_full_report(delta))


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def unpack_packed_temp(val: Any) -> tuple[float | None, float | None]:
    """Decode H3C 32-bit packed temperature `(target << 16) | current`."""
    num = _to_float(val)
    if num is None:
        return None, None
    if num >= 65536 and num.is_integer():
        raw_int = int(num)
        cur_u16 = raw_int & 0xFFFF
        tar_u16 = (raw_int >> 16) & 0xFFFF
        cur = cur_u16 - 65536 if cur_u16 >= 0x8000 else cur_u16
        tar = tar_u16 - 65536 if tar_u16 >= 0x8000 else tar_u16
        return float(cur), float(tar)
    return num, None


def fan_pwm_to_pct(speed: Any) -> int:
    """Convert raw 0-15 PWM bucket to rounded 10% ceiling (matching ha-bambulab)."""
    val = _to_int(speed)
    if not val:
        return 0
    return min(100, math.ceil(((val / 15) * 100) / 10) * 10)


def describe_color(raw_color: str | None) -> tuple[str | None, str | None]:
    if not raw_color or not isinstance(raw_color, str):
        return None, None
    hex_clean = raw_color.strip().upper().lstrip("#")
    if len(hex_clean) >= 6:
        rgb = hex_clean[:6]
        if hex_clean == "00000000":
            return None, None
        name = KNOWN_HEX_COLORS.get(rgb)
        if name is None:
            try:
                r, g, b = int(rgb[0:2], 16), int(rgb[2:4], 16), int(rgb[4:6], 16)
                if max(r, g, b) < 35:
                    name = "Black"
                elif min(r, g, b) > 225:
                    name = "White"
            except ValueError:
                pass
        return f"#{rgb}", name
    return f"#{hex_clean}", None


AMS_2_PRO_TYPE = 3  # low nibble of the unit's `info` field


def _parse_hex_int(raw: Any) -> int:
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return int(raw.strip(), 16)
        except ValueError:
            return 0
    return 0


def _parse_tray(
    tray: dict[str, Any],
    unit_id: str,
    manual_overrides: dict[tuple[str, int], dict[str, Any]],
) -> dict[str, Any]:
    slot_id_str = str(tray.get("id", ""))
    slot_0idx = int(slot_id_str) if slot_id_str.isdigit() else None
    ui_slot = (slot_0idx + 1) if slot_0idx is not None else None
    tray_type = str(tray.get("tray_type") or "").strip()
    sub_brand = str(tray.get("tray_sub_brands") or "").strip()
    tray_id_name = str(tray.get("tray_id_name") or "").strip()
    tray_info_idx = str(tray.get("tray_info_idx") or "").strip()
    tag_uid = str(tray.get("tag_uid") or "").strip()
    rfid_present = bool(tag_uid and tag_uid != "0" * 16)

    raw_color = str(tray.get("tray_color") or "")
    if not raw_color and isinstance(tray.get("cols"), list) and tray["cols"]:
        raw_color = str(tray["cols"][0] or "")
    color_hex, color_name = describe_color(raw_color)

    remain_pct = _to_int(tray.get("remain"))
    remain_g = _to_int(tray.get("remain_g"))
    weight_g = _to_int(tray.get("tray_weight"))
    clean_pct = remain_pct if (remain_pct is not None and remain_pct >= 0) else None
    clean_g = remain_g if (remain_g is not None and remain_g >= 0) else None
    clean_weight = weight_g if (weight_g is not None and weight_g >= 0) else None

    manual = manual_overrides.get((unit_id, ui_slot)) if ui_slot is not None else None
    manual_g = _to_int(manual.get("remain_g")) if manual else None
    effective_g = clean_g if clean_g is not None else manual_g

    loaded = bool(tray_type or color_hex)
    return {
        "slot_id": slot_0idx,
        "ui_slot": ui_slot,
        "loaded": loaded,
        "rfid_present": rfid_present,
        "state": _to_int(tray.get("state")),
        "filament_type": tray_type or None,
        "sub_brand": sub_brand or None,
        "tray_id_name": tray_id_name or None,
        "tray_info_idx": tray_info_idx or None,
        "color_hex": color_hex or (manual.get("color_hex") if manual else None),
        "color_name": color_name,
        "remain_pct": clean_pct,
        "remain_g": clean_g,
        "manual_override_g": manual_g,
        "manual_material": (manual.get("material") or None) if manual else None,
        "manual_note": manual.get("note") if manual else None,
        "effective_remain_g": effective_g,
        "weight_g": clean_weight or (manual.get("total_g") if manual else 1000),
        "nozzle_temp_min_c": _to_int(tray.get("nozzle_temp_min")) if loaded else None,
        "nozzle_temp_max_c": _to_int(tray.get("nozzle_temp_max")) if loaded else None,
        "drying_temp_c": _to_int(tray.get("drying_temp")) if loaded else None,
        "drying_time_h": _to_int(tray.get("drying_time")) if loaded else None,
    }


def _decode_refill_pos(pos: int) -> dict[str, Any]:
    # AMS 3H (id=32 -> 8192 = 32*256): high byte is ams_id (32 -> bit5), low byte is slot 0-idx.
    if pos >= 8192:
        ams_id = str(pos >> 8)
        slot_0idx = pos & 0xFF
    else:
        ams_id = str(pos // 4)
        slot_0idx = pos % 4
    return {
        "pos": pos,
        "ams_id": ams_id,
        "slot_id": slot_0idx,
        "ui_slot": slot_0idx + 1,
    }


def parse_printer_snapshot(
    printer_record: dict[str, Any],
    raw_print: dict[str, Any] | None,
    manual_overrides: dict[tuple[str, int], dict[str, Any]] | None = None,
    hms_decoder: HMSDecoder | None = None,
    connected: bool = False,
    last_seen_iso: str | None = None,
    access_code: str = "",
    state_complete: bool = True,
) -> dict[str, Any]:
    """Build normalized, sanitized Hub state JSON from raw MQTT telemetry.

    Pass state_complete=False while only partial reports have arrived: the mode bits may be missing,
    so the printer must not be presented as writable.
    """
    model = (printer_record.get("model") or "H3C").upper()
    caps = get_model_capabilities(model)
    serial = str(printer_record.get("serial") or "")
    serial_masked = mask_serial(serial) if serial else str(printer_record.get("serial_masked") or "***")
    overrides = manual_overrides or {}

    if not raw_print:
        return {
            "id": printer_record["id"],
            "name": printer_record["name"],
            "model": model,
            "ip": printer_record["ip"],
            "serial_masked": serial_masked,
            "connected": connected,
            "online": False,
            "last_seen": last_seen_iso,
            "capabilities": caps,
            "control_mode": "offline",
            "mqtt_signature_required": True,
            "remote_drying_supported": False,
            "job": {"gcode_state": "OFFLINE", "progress_pct": 0},
            "thermals": {},
            "fans": {},
            "lights": {},
            "airduct": {},
            "sensors": {},
            "swaptek": [],
            "ams": {"units": [], "refill_groups": [], "virtual_slots": []},
            "camera": {"rtsp_enabled": False},
            "hms": [],
        }

    p = sanitize_value(raw_print, serial=serial, access_code=access_code)

    # Auth / developer mode / drying capability bits
    fun_int = _parse_hex_int(p.get("fun"))
    fun2_int = _parse_hex_int(p.get("fun2"))
    flag3_int = _to_int(p.get("flag3")) or 0
    if p.get("fun"):
        sig_required = (fun_int & PrintFunValues.MQTT_SIGNATURE_REQUIRED) != 0
    else:
        sig_required = (flag3_int & PrintFlag3Values.AUTHORIZATION_CONTROL_ENABLED) != 0
    remote_drying_supported = (fun2_int & PrintFun2Values.REMOTE_DRYING) != 0 if p.get("fun2") else False
    if sig_required:
        control_mode = "read_only_cloud"
    else:
        control_mode = "unlocked_lan_dev" if connected and state_complete else "offline"

    # Job & progress
    gcode_state = str(p.get("gcode_state") or "IDLE")
    progress_pct = _to_int(p.get("mc_percent"))
    if progress_pct is None:
        progress_pct = _to_int(p.get("percent")) or 0
    remain_min = _to_int(p.get("mc_remaining_time"))
    if remain_min is None:
        remain_min = _to_int(p.get("remain_time"))
    eta_iso = None
    if remain_min is not None and remain_min > 0 and gcode_state in {"RUNNING", "PREPARE", "PAUSE"}:
        eta_iso = (datetime.now(timezone.utc) + timedelta(minutes=remain_min)).isoformat()

    subtask_name = str(p.get("subtask_name") or "").strip()
    gcode_file = str(p.get("gcode_file") or p.get("file") or "").strip()
    stage_id = _to_int(p.get("stg_cur"))
    speed_lvl = _to_int(p.get("spd_lvl")) or 2
    speed_label, default_mag = SPEED_PROFILES.get(speed_lvl, ("Standard", 100))

    # Thermals
    dev = p.get("device") if isinstance(p.get("device"), dict) else {}
    bed_c = _to_float(p.get("bed_temper"))
    if bed_c is None:
        bed_c = unpack_packed_temp((dev.get("bed") or {}).get("info", {}).get("temp"))[0]
    bed_target_c = _to_float(p.get("bed_target_temper"))

    chamber_c = _to_float(p.get("chamber_temper"))
    chamber_target_c = None
    ctc_cur, ctc_tar = unpack_packed_temp((dev.get("ctc") or {}).get("info", {}).get("temp"))
    if chamber_c is None:
        chamber_c = ctc_cur
    chamber_target_c = ctc_tar

    nozzle_c = _to_float(p.get("nozzle_temper"))
    nozzle_target_c = _to_float(p.get("nozzle_target_temper"))
    if nozzle_c is None:
        ext_list = (dev.get("extruder") or {}).get("info") or []
        if ext_list and isinstance(ext_list[0], dict):
            nozzle_c = unpack_packed_temp(ext_list[0].get("temp"))[0]
            nozzle_target_c = _to_float(ext_list[0].get("htar")) or nozzle_target_c

    # Fans & Airduct
    airduct_raw = dev.get("airduct") if isinstance(dev.get("airduct"), dict) else {}
    airduct_mode = _to_int(airduct_raw.get("modeCur"))
    parts = airduct_raw.get("parts") or []
    sec_aux_pct = None
    h3c_chamber_pct = None
    for part in parts:
        if not isinstance(part, dict):
            continue
        if part.get("id") == 160 and isinstance(part.get("state"), int):
            sec_aux_pct = part["state"]
        elif part.get("id") == 240 and isinstance(part.get("state"), int):
            val = part["state"] & 0xFF
            if 0 <= val <= 100:
                h3c_chamber_pct = val

    # Lights
    lights: dict[str, str] = {}
    for item in p.get("lights_report") or []:
        if isinstance(item, dict) and item.get("node"):
            lights[str(item["node"])] = str(item.get("mode") or "off")

    # Sensors (door, home flag, xcam)
    home_flag = _to_int(p.get("home_flag")) or 0
    stat_val = _parse_hex_int(p.get("stat"))
    door_open = bool((home_flag & HomeFlagValues.DOOR_OPEN) or (stat_val & StatFlagValues.DOOR_OPEN))
    xcam_raw = p.get("xcam") if isinstance(p.get("xcam"), dict) else {}

    # SwapTek 9-tool rack (device.nozzle.info)
    ext_info_list = (dev.get("extruder") or {}).get("info") or []
    active_snow = ext_info_list[0].get("snow") if ext_info_list and isinstance(ext_info_list[0], dict) else None
    ext_state = (dev.get("extruder") or {}).get("state", 0)
    swaptek: list[dict[str, Any]] = []
    for idx, nz in enumerate((dev.get("nozzle") or {}).get("info") or []):
        if not isinstance(nz, dict):
            continue
        addr_id = _to_int(nz.get("addr_id"))
        tool_idx = addr_id if addr_id is not None else idx
        nz_cur, nz_tar = unpack_packed_temp(nz.get("temp"))
        color_hex, color_name = describe_color(nz.get("color_m"))
        fila_id = str(nz.get("fila_id") or "").strip() or None
        p_t_sec = _to_int(nz.get("p_t")) or 0
        is_active = bool(ext_state and active_snow is not None and nz.get("snow") == active_snow)
        swaptek.append({
            "tool": f"T{tool_idx}",
            "tool_index": tool_idx,
            "ui_slot": tool_idx + 1,
            "id": _to_int(nz.get("id")),
            "type": str(nz.get("type") or "").strip() or None,
            "diameter_mm": _to_float(nz.get("diameter")),
            "temp_c": nz_cur,
            "target_c": nz_tar,
            "max_temp_c": _to_float(nz.get("tm")),
            "filament_id": fila_id,
            "color_hex": color_hex,
            "color_name": color_name,
            "swap_count": _to_int(nz.get("c_t")) or 0,
            "print_hours": round(p_t_sec / 3600.0, 1),
            "wear": _to_float(nz.get("wear")) or 0.0,
            "active": is_active,
            "loaded": bool(fila_id or color_hex),
        })

    # AMS / AMS 3H
    ams_root = p.get("ams") if isinstance(p.get("ams"), dict) else {}
    ams_units: list[dict[str, Any]] = []
    for unit in ams_root.get("ams") or []:
        if not isinstance(unit, dict):
            continue
        uid = str(unit.get("id", "0"))
        zones: list[dict[str, Any]] = []
        for z in unit.get("zone_info") or []:
            if not isinstance(z, dict):
                continue
            raw_slots = [int(s) for s in (z.get("zone_slots") or []) if isinstance(s, int)]
            zones.append({
                "zone_id": _to_int(z.get("zone_id")),
                "slots_0idx": raw_slots,
                "ui_slots": [s + 1 for s in raw_slots],
                "temp_c": _to_float(z.get("temp")),
                "humidity_pct": _to_int(z.get("humidity_raw")),
                "humidity_index": _to_int(z.get("humidity")),
                "dry_state": str(z.get("zone_dry_info") or "0"),
                "dry_time_min": _to_int(z.get("dry_time")) or 0,
            })
        trays = [
            _parse_tray(t, uid, overrides)
            for t in (unit.get("tray") or [])
            if isinstance(t, dict)
        ]
        ams_units.append({
            "unit_id": uid,
            "unit_id_int": int(uid) if uid.isdigit() else 0,
            "model": "AMS 3H" if (uid == "32" or bool(zones)) else "AMS",
            "max_drying_temp_c": 65 if _parse_hex_int(unit.get("info")) & 0xF == AMS_2_PRO_TYPE else 85,
            "temp_c": _to_float(unit.get("temp")),
            "humidity_pct": _to_int(unit.get("humidity_raw")),
            "humidity_index": _to_int(unit.get("humidity")),
            "dry_info": str(unit.get("dry_info") or "0"),
            "zones": zones,
            "trays": trays,
        })

    refill_groups: list[dict[str, Any]] = []
    for grp in p.get("RefillInfo") or []:
        if not isinstance(grp, dict):
            continue
        col_list = (grp.get("color") or {}).get("col") or []
        col_hex, col_name = describe_color(col_list[0] if col_list else None)
        spools = [_decode_refill_pos(int(sp["pos"])) for sp in (grp.get("spool") or []) if isinstance(sp, dict) and "pos" in sp]
        refill_groups.append({
            "chain_fila": grp.get("chain_fila"),
            "color_hex": col_hex,
            "color_name": col_name,
            "tag": grp.get("tag"),
            "spools": spools,
        })

    virtual_slots: list[dict[str, Any]] = []
    if isinstance(p.get("vir_slot"), list):
        for vt in p["vir_slot"]:
            if isinstance(vt, dict):
                parsed = _parse_tray(vt, "ext", overrides)
                # A wide spool matters to the drying interlock even when its type and colour are unknown.
                if parsed["loaded"] or parsed["slot_id"] in WIDE_SPOOL_IDS:
                    virtual_slots.append(parsed)
    elif isinstance(p.get("vt_tray"), dict):
        parsed = _parse_tray(p["vt_tray"], "ext", overrides)
        if parsed["loaded"]:
            virtual_slots.append(parsed)

    # Camera & internal storage
    ipcam = p.get("ipcam") if isinstance(p.get("ipcam"), dict) else {}
    dev_cam = dev.get("cam") if isinstance(dev.get("cam"), dict) else {}
    rtsp_raw = ipcam.get("rtsp_url")
    rtsp_enabled = bool(rtsp_raw and rtsp_raw != "disable")
    tl_free_kb = _to_int(ipcam.get("tl_internal_free_kb")) or _to_int(dev_cam.get("tl_internal_free_kb")) or 0
    tl_total_kb = _to_int(ipcam.get("tl_internal_total_kb")) or _to_int(dev_cam.get("tl_internal_total_kb")) or 0

    decoder = hms_decoder or HMSDecoder()
    hms_alerts = decoder.decode_list(p.get("hms"), model=model)
    print_err = _to_int(p.get("print_error")) or 0
    print_err_text = decoder.decode_print_error(print_err, model=model) if print_err else None

    return {
        "id": printer_record["id"],
        "name": printer_record["name"],
        "model": model,
        "ip": printer_record["ip"],
        "serial_masked": serial_masked,
        "connected": connected,
        "online": connected,
        "last_seen": last_seen_iso,
        "capabilities": caps,
        "control_mode": control_mode,
        "mqtt_signature_required": sig_required,
        "remote_drying_supported": remote_drying_supported,
        "wifi_signal": p.get("wifi_signal"),
        "job": {
            "gcode_state": gcode_state,
            "progress_pct": progress_pct,
            "layer_num": _to_int(p.get("layer_num")) or 0,
            "total_layer_num": _to_int(p.get("total_layer_num")) or 0,
            "remaining_min": remain_min or 0,
            "eta_iso": eta_iso,
            "current_file": subtask_name or gcode_file or None,
            "gcode_file": gcode_file or None,
            "plate_id": (dev.get("plate") or {}).get("cur_id"),
            "stage_id": stage_id,
            "stage_label": STAGES.get(stage_id, f"Stage {stage_id}") if stage_id is not None else "Idle",
            "speed_level": speed_lvl,
            "speed_label": speed_label,
            "speed_mag": _to_int(p.get("spd_mag")) or default_mag,
            "skippable_objects": p.get("s_obj") if isinstance(p.get("s_obj"), list) else [],
            "print_error": print_err,
            "print_error_text": print_err_text,
        },
        "thermals": {
            "bed_c": bed_c,
            "bed_target_c": bed_target_c,
            "chamber_c": chamber_c,
            "chamber_target_c": chamber_target_c,
            "nozzle_c": nozzle_c,
            "nozzle_target_c": nozzle_target_c,
            "nozzle_diameter_mm": _to_float(p.get("nozzle_diameter")),
            "nozzle_type": str(p.get("nozzle_type") or "").strip() or None,
        },
        "fans": {
            "part_pct": fan_pwm_to_pct(p.get("cooling_fan_speed")),
            "aux_pct": fan_pwm_to_pct(p.get("big_fan1_speed")),
            "chamber_pct": h3c_chamber_pct if h3c_chamber_pct is not None else fan_pwm_to_pct(p.get("big_fan2_speed")),
            "secondary_aux_pct": sec_aux_pct,
            "heatbreak_pct": fan_pwm_to_pct(p.get("heatbreak_fan_speed")),
        },
        "lights": lights,
        "airduct": {
            "mode_id": airduct_mode,
            "mode_label": AIRDUCT_MODES.get(airduct_mode) if airduct_mode is not None else None,
        },
        "sensors": {
            "door_open": door_open,
            "xcam": xcam_raw,
        },
        "swaptek": swaptek,
        "ams": {
            "tray_now": ams_root.get("tray_now"),
            "tray_pre": ams_root.get("tray_pre"),
            "tray_tar": ams_root.get("tray_tar"),
            "units": ams_units,
            "refill_groups": refill_groups,
            "virtual_slots": virtual_slots,
        },
        "camera": {
            "rtsp_enabled": rtsp_enabled,
            "resolution": ipcam.get("resolution"),
            "timelapse_path": dev_cam.get("timelapse_path"),
            "tl_internal_free_mb": round(tl_free_kb / 1024.0, 1),
            "tl_internal_total_mb": round(tl_total_kb / 1024.0, 1),
        },
        "hms": hms_alerts,
    }
