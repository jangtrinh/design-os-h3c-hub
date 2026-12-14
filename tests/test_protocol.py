from __future__ import annotations

import pytest

from backend.protocol.commands import SafetyInterlockError, build_command_payloads, validate_drying_safety
from backend.protocol.hms_decoder import HMSDecoder
from backend.protocol.parser import parse_printer_snapshot, unpack_packed_temp


def test_parse_h3c_snapshot_capabilities_and_auth(h3c_sample_payload):
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.168.68.52", "serial": "32XC9999999999"}
    manual = {("32", 3): {"remain_g": 379, "total_g": 1000, "color_hex": "#FFFFFF", "note": "Manual est"}}
    snap = parse_printer_snapshot(
        rec,
        h3c_sample_payload,
        manual_overrides=manual,
        connected=True,
        access_code="SECRET123",
    )

    assert snap["serial_masked"] == "32XC***"
    assert "SECRET123" not in str(snap)
    assert snap["mqtt_signature_required"] is True
    assert snap["control_mode"] == "read_only_cloud"
    assert snap["remote_drying_supported"] is True

    # Developer mode active bit test (fun bit 29 = 0)
    dev_payload = {**h3c_sample_payload, "fun": "3EC18FFF9CFF"}
    dev_snap = parse_printer_snapshot(rec, dev_payload, connected=True)
    assert dev_snap["mqtt_signature_required"] is False
    assert dev_snap["control_mode"] == "unlocked_lan_dev"


def test_parse_h3c_ams_3h_swaptek_refill_and_fans(h3c_sample_payload):
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.168.68.52", "serial": "32XC99"}
    manual = {("32", 3): {"remain_g": 379, "total_g": 1000, "color_hex": "#FFFFFF", "note": "Post P1"}}
    snap = parse_printer_snapshot(rec, h3c_sample_payload, manual_overrides=manual, connected=True)

    assert len(snap["swaptek"]) == 9
    active = [t for t in snap["swaptek"] if t["active"]]
    assert len(active) == 1 and active[0]["tool"] == "T1" and active[0]["print_hours"] == 2.0
    assert snap["swaptek"][7]["type"] == "HT01"

    unit = snap["ams"]["units"][0]
    assert unit["model"] == "AMS 3H"
    assert len(unit["zones"]) == 2
    assert unit["zones"][0]["ui_slots"] == [6, 8]
    assert unit["zones"][1]["ui_slots"] == [1, 2, 3, 4, 5, 7, 9]

    slot2 = next(t for t in unit["trays"] if t["ui_slot"] == 2)
    slot3 = next(t for t in unit["trays"] if t["ui_slot"] == 3)
    assert slot2["effective_remain_g"] == 739
    assert slot2["rfid_present"] is True
    assert slot3["rfid_present"] is False
    assert slot3["effective_remain_g"] == 379

    assert len(snap["ams"]["refill_groups"]) == 2
    assert [s["ui_slot"] for s in snap["ams"]["refill_groups"][0]["spools"]] == [2, 5]
    assert [s["ui_slot"] for s in snap["ams"]["refill_groups"][1]["spools"]] == [3, 9]
    assert snap["fans"]["chamber_pct"] == 10


def test_packed_temp_decoding():
    cur, tar = unpack_packed_temp((70 << 16) | 52)
    assert cur == 52.0 and tar == 70.0
    cur2, tar2 = unpack_packed_temp(42)
    assert cur2 == 42.0 and tar2 is None


def test_pla_drying_safety_interlock(h3c_sample_payload):
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.168.68.52", "serial": "32XC99"}
    # Safe when all PETG
    snap = parse_printer_snapshot(rec, h3c_sample_payload, connected=True)
    validate_drying_safety(snap, ams_id=32, temp_c=65, zone_id=1, force_override=False)

    # Inject a PLA Silk+ spool in Zone 1 (slot id "3" -> ui_slot 4)
    h3c_sample_payload["ams"]["ams"][0]["tray"][3]["tray_type"] = "PLA"
    h3c_sample_payload["ams"]["ams"][0]["tray"][3]["tray_sub_brands"] = "PLA Silk+"
    pla_snap = parse_printer_snapshot(rec, h3c_sample_payload, connected=True)

    with pytest.raises(SafetyInterlockError, match="Slot 4"):
        validate_drying_safety(pla_snap, ams_id=32, temp_c=65, zone_id=1, force_override=False)

    # Zone 0 only holds slots 6 & 8 (not slot 4), so drying Zone 0 at 65 C passes!
    validate_drying_safety(pla_snap, ams_id=32, temp_c=65, zone_id=0, force_override=False)
    # Explicit force override works
    validate_drying_safety(pla_snap, ams_id=32, temp_c=65, zone_id=1, force_override=True)


def test_command_builders(h3c_sample_payload):
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.168.68.52", "serial": "32XC99"}
    snap = parse_printer_snapshot(rec, h3c_sample_payload, connected=True)

    light = build_command_payloads("chamber_light", {"on": True}, snap)
    assert light[0]["system"]["command"] == "ledctrl" and light[0]["system"]["led_mode"] == "on"

    ch_fan = build_command_payloads("set_fan", {"fan": "chamber", "pct": 42}, snap)
    assert ch_fan[0]["print"]["command"] == "set_fan" and ch_fan[0]["print"]["fan_index"] == 15
    assert ch_fan[0]["print"]["speed"] == 40

    ch_temp = build_command_payloads("set_temperature", {"target": "chamber", "temp_c": 50}, snap)
    assert ch_temp[0]["print"]["param"] == "M145 P1\nM141 S50\n"

    proj = build_command_payloads(
        "project_file",
        {"remote_path": "test.3mf", "plate": 9, "ams_mapping": [1]},
        snap,
    )
    assert proj[0]["print"]["param"] == "Metadata/plate_9.gcode"
    assert proj[0]["print"]["url"] == "ftp:///test.3mf"
    assert proj[0]["print"]["auto_bed_leveling"] == 1


def test_hms_decoder():
    dec = HMSDecoder()
    assert dec.decode_item({"attr": 0x0C000300, "code": 0x0003000B}, model="H3C") is None
    err = dec.decode_item({"attr": 0x03000100, "code": 0x00010003}, model="H3C")
    assert err is not None
    assert err["code"] == "HMS_0300-0100-0001-0003"
    assert err["module"] == "mc"
    assert err["severity"] == "fatal"
    assert err["wiki_url"] and "wiki.bambulab.com" in err["wiki_url"]
