from __future__ import annotations

import pytest

from backend.protocol.commands import SafetyInterlockError, build_command_payloads, validate_drying_safety
from backend.protocol.hms_decoder import HMSDecoder
from backend.protocol.parser import parse_printer_snapshot, unpack_packed_temp


def test_parse_h3c_snapshot_capabilities_and_auth(h3c_sample_payload):
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.168.1.50", "serial": "32XC9999999999"}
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
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.168.1.50", "serial": "32XC99"}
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
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.168.1.50", "serial": "32XC99"}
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
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.168.1.50", "serial": "32XC99"}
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
        {"remote_path": "test.3mf", "plate": 9, "ams_mapping": [29]},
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


def test_supported_actions_count_and_chamber_light_variants(h3c_sample_payload):
    from backend.protocol.commands import SUPPORTED_ACTIONS

    expected = {
        "pause",
        "resume",
        "stop",
        "chamber_light",
        "speed_profile",
        "set_temperature",
        "set_fan",
        "set_airduct",
        "home",
        "move_axis",
        "skip_objects",
        "ams_drying",
        "set_ams_filament",
        "project_file",
        "heatbed_light",
        "gcode",
        "extrude_retract",
        "load_filament",
        "unload_filament",
        "retry_load_filament",
        "done_load_filament",
        "read_rfid",
        "prompt_sound",
        "buzzer",
        "switch_camera",
        "switch_tool",
        "xcam_control",
        "ams_user_setting",
    }
    assert len(SUPPORTED_ACTIONS) == 28
    assert set(SUPPORTED_ACTIONS) == expected

    # Single chamber_light on H3C even if include_light2=True
    h3c_snap = parse_printer_snapshot(
        {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.0.2.52", "serial": "32XC99"},
        h3c_sample_payload,
        connected=True,
    )
    single = build_command_payloads("chamber_light", {"on": True, "include_light2": True}, h3c_snap)
    assert len(single) == 1
    assert single[0]["system"]["led_node"] == "chamber_light"

    # Explicit dual=True adds chamber_light2 on any model
    dual_explicit = build_command_payloads("chamber_light", {"on": False, "dual": True}, h3c_snap)
    assert [p["system"]["led_node"] for p in dual_explicit] == ["chamber_light", "chamber_light2"]
    assert all(p["system"]["led_mode"] == "off" for p in dual_explicit)

    # Dual-light model with include_light2=True adds chamber_light2
    h2d_snap = {"model": "H2D"}
    dual_h2d = build_command_payloads("chamber_light", {"on": True, "include_light2": True}, h2d_snap)
    assert [p["system"]["led_node"] for p in dual_h2d] == ["chamber_light", "chamber_light2"]


def test_ams_drying_cooling_temp_and_pla_interlock(h3c_sample_payload):
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.0.2.52", "serial": "32XC99"}
    snap = parse_printer_snapshot(rec, h3c_sample_payload, connected=True)

    # Mode 1 clamps cooling_temp to >= 45
    dry_default = build_command_payloads("ams_drying", {"ams_id": 32, "temp_c": 65, "cooling_temp_c": 30}, snap)
    assert dry_default[0]["print"]["cooling_temp"] == 45
    assert dry_default[0]["print"]["temp"] == 65

    dry_high = build_command_payloads("ams_drying", {"ams_id": 32, "temp_c": 70, "cooling_temp_c": 52}, snap)
    assert dry_high[0]["print"]["cooling_temp"] == 52

    dry_stop = build_command_payloads("ams_drying", {"ams_id": 32, "mode": 0}, snap)
    assert dry_stop[0]["print"]["cooling_temp"] == 0
    assert dry_stop[0]["print"]["temp"] == 0

    # PLA >= 55 C interlock triggers via build_command_payloads
    h3c_sample_payload["ams"]["ams"][0]["tray"][3]["tray_type"] = "PLA"
    pla_snap = parse_printer_snapshot(rec, h3c_sample_payload, connected=True)
    with pytest.raises(SafetyInterlockError, match="Slot 4"):
        build_command_payloads("ams_drying", {"ams_id": 32, "temp_c": 55, "zone_id": 1}, pla_snap)


def test_new_command_builders(h3c_sample_payload):
    rec = {"id": "h3c-main", "name": "H3C", "model": "H3C", "ip": "192.0.2.52", "serial": "32XC99"}
    h3c_snap = parse_printer_snapshot(rec, h3c_sample_payload, connected=True)
    x1c_snap = {"model": "X1C", "thermals": {"nozzle_c": 220.0}}

    # 1. heatbed_light
    hb = build_command_payloads("heatbed_light", {"on": False}, h3c_snap)
    assert hb == [{
        "system": {
            "sequence_id": "0",
            "command": "ledctrl",
            "led_node": "heatbed_light",
            "led_mode": "off",
            "led_on_time": 0,
            "led_off_time": 0,
            "loop_times": 0,
            "interval_time": 0,
        }
    }]

    # 2. gcode
    gc = build_command_payloads("gcode", {"gcode": "  M400  "}, h3c_snap)
    assert gc == [{"print": {"sequence_id": "0", "command": "gcode_line", "param": "M400\n"}}]
    with pytest.raises(ValueError):
        build_command_payloads("gcode", {"gcode": "   "}, h3c_snap)

    # 3. extrude_retract (h3c_snap nozzle_c is 42.0 < 170)
    with pytest.raises(SafetyInterlockError, match="170 C"):
        build_command_payloads("extrude_retract", {"direction": "extrude", "distance_mm": 15}, h3c_snap)
    forced = build_command_payloads(
        "extrude_retract", {"direction": "retract", "distance_mm": 20, "force": True}, h3c_snap
    )
    assert forced == [{"print": {"sequence_id": "0", "command": "gcode_line", "param": "M83 \nG0 E-20.0 F900\n"}}]
    hot = build_command_payloads("extrude_retract", {"direction": "extrude", "distance_mm": 10}, x1c_snap)
    assert hot == [{"print": {"sequence_id": "0", "command": "gcode_line", "param": "M83 \nG0 E10.0 F900\n"}}]
    with pytest.raises(ValueError):
        build_command_payloads("extrude_retract", {"distance_mm": 51}, x1c_snap)

    # 4. load_filament (AMS, AMS 3H, and external)
    lf_ams = build_command_payloads("load_filament", {"ams_id": 1, "slot_id": 2, "temperature": 220}, x1c_snap)
    assert lf_ams == [{
        "print": {
            "command": "ams_change_filament",
            "sequence_id": "0",
            "ams_id": 1,
            "slot_id": 2,
            "target": 6,
            "curr_temp": 0,
            "tar_temp": 220,
        }
    }]
    lf_3h = build_command_payloads("load_filament", {"ams_id": 32, "slot_id": 3, "temperature": 250}, h3c_snap)
    assert lf_3h[0]["print"]["target"] == 32 * 256 + 3
    lf_ext = build_command_payloads("load_filament", {"external": True, "temperature": 215}, h3c_snap)
    assert lf_ext[0]["print"]["ams_id"] == 255
    assert lf_ext[0]["print"]["slot_id"] == 0
    assert lf_ext[0]["print"]["target"] == 254

    # 5. unload_filament
    uf = build_command_payloads("unload_filament", {"ams_id": 32}, h3c_snap)
    assert uf == [{
        "print": {
            "command": "ams_change_filament",
            "sequence_id": "0",
            "ams_id": 32,
            "slot_id": 255,
            "target": 255,
            "curr_temp": 0,
            "tar_temp": 0,
        }
    }]

    # 6 & 7. retry_load_filament & done_load_filament
    assert build_command_payloads("retry_load_filament", {}, h3c_snap) == [
        {"print": {"sequence_id": "0", "command": "ams_control", "param": "resume"}}
    ]
    assert build_command_payloads("done_load_filament", {}, h3c_snap) == [
        {"print": {"sequence_id": "0", "command": "ams_control", "param": "done"}}
    ]

    # 8. read_rfid (H3C gcode vs X1C ams_get_rfid)
    rfid_h3c = build_command_payloads("read_rfid", {"ams_id": 32, "slot_id": 4}, h3c_snap)
    assert rfid_h3c == [{"print": {"sequence_id": "0", "command": "gcode_line", "param": f"M620 R{32 * 256 + 4}\n"}}]
    rfid_x1c = build_command_payloads("read_rfid", {"ams_id": 0, "slot_id": 2}, x1c_snap)
    assert rfid_x1c == [{"print": {"sequence_id": "0", "command": "ams_get_rfid", "ams_id": 0, "slot_id": 2}}]

    # 9. prompt_sound
    assert build_command_payloads("prompt_sound", {"enable": False}, h3c_snap) == [
        {"print": {"sequence_id": "0", "command": "print_option", "sound_enable": False}}
    ]

    # 10. buzzer (silent / alarm / beeping 2-step reset+beep)
    assert build_command_payloads("buzzer", {"mode": "alarm"}, h3c_snap) == [
        {"print": {"sequence_id": "0", "command": "buzzer_ctrl", "mode": 1, "reason": ""}}
    ]
    assert build_command_payloads("buzzer", {"mode": "beeping"}, h3c_snap) == [
        {"print": {"sequence_id": "0", "command": "buzzer_ctrl", "mode": 0, "reason": ""}},
        {"print": {"sequence_id": "0", "command": "buzzer_ctrl", "mode": 2, "reason": ""}},
    ]
    with pytest.raises(ValueError):
        build_command_payloads("buzzer", {"mode": "siren"}, h3c_snap)

    # 11. switch_camera
    assert build_command_payloads("switch_camera", {"camera_id": 5}, h3c_snap) == [{
        "camera": {
            "sequence_id": "0",
            "command": "change_liveview_cam_idx",
            "camera_id": 5,
            "peer_name": "studio",
            "version": 1,
        }
    }]
    with pytest.raises(ValueError):
        build_command_payloads("switch_camera", {"camera_id": 2}, h3c_snap)

    # 12. switch_tool
    assert build_command_payloads("switch_tool", {"tool": 7}, h3c_snap) == [
        {"print": {"sequence_id": "0", "command": "gcode_line", "param": "T7\n"}}
    ]
    with pytest.raises(ValueError):
        build_command_payloads("switch_tool", {"tool": 9}, h3c_snap)

    # 13. xcam_control
    xcam = build_command_payloads(
        "xcam_control",
        {"module_name": "spaghetti_detector", "control": True, "print_halt": False, "halt_print_sensitivity": "high"},
        h3c_snap,
    )
    assert xcam == [{
        "xcam": {
            "sequence_id": "0",
            "command": "xcam_control_set",
            "module_name": "spaghetti_detector",
            "control": True,
            "print_halt": False,
            "halt_print_sensitivity": "high",
        }
    }]
    with pytest.raises(ValueError):
        build_command_payloads("xcam_control", {"module_name": "invalid_mod"}, h3c_snap)
    with pytest.raises(ValueError):
        build_command_payloads(
            "xcam_control", {"module_name": "spaghetti_detector", "halt_print_sensitivity": "extreme"}, h3c_snap
        )

    # 14. ams_user_setting
    ams_cfg = build_command_payloads(
        "ams_user_setting",
        {"ams_id": 32, "startup_read_option": False, "tray_read_option": True, "calibrate_remain_flag": True},
        h3c_snap,
    )
    assert ams_cfg == [{
        "print": {
            "sequence_id": "0",
            "command": "ams_user_setting",
            "ams_id": 32,
            "startup_read_option": False,
            "tray_read_option": True,
            "calibrate_remain_flag": True,
        }
    }]


def test_ftps_list_download_delete(tmp_path, monkeypatch):
    from backend.protocol import ftps_client

    calls: list[tuple[str, str]] = []

    class _FakeFTPS:
        def __init__(self, timeout: float = 15.0) -> None:
            self.timeout = timeout

        def connect(self, host: str = "", port: int = 990, timeout: float = 15.0) -> str:
            calls.append(("connect", f"{host}:{port}"))
            return "220 Ready"

        def login(self, user: str, passwd: str) -> None:
            calls.append(("login", f"{user}:{passwd}"))

        def prot_p(self) -> None:
            calls.append(("prot_p", ""))

        def cwd(self, path: str) -> None:
            calls.append(("cwd", path))

        def retrlines(self, cmd: str, callback) -> None:
            calls.append(("retrlines", cmd))
            for line in [
                "total 16",
                "drwxr-xr-x    2 root     root          4096 Jan  1  1970 .",
                "drwxr-xr-x    2 root     root          4096 Jan  1  1970 ..",
                "drwxr-xr-x    2 root     root          4096 Dec 14 06:00 cache",
                "-rw-r--r--    1 root     root        204800 Dec 14 06:15 my test plate.3mf",
            ]:
                callback(line)

        def retrbinary(self, cmd: str, callback) -> None:
            calls.append(("retrbinary", cmd))
            callback(b"hello ")
            callback(b"3mf")

        def delete(self, path: str) -> None:
            calls.append(("delete", path))

        def quit(self) -> None:
            calls.append(("quit", ""))

    monkeypatch.setattr(ftps_client, "ImplicitFTPS", _FakeFTPS)

    entries = ftps_client.list_files_ftps("192.0.2.52", "CODE123", "/timelapse")
    assert ("cwd", "/timelapse") in calls
    assert len(entries) == 2
    assert entries[0] == {
        "is_dir": True,
        "size": 4096,
        "name": "cache",
        "path": "/timelapse/cache",
        "raw": "drwxr-xr-x    2 root     root          4096 Dec 14 06:00 cache",
    }
    assert entries[1]["is_dir"] is False
    assert entries[1]["size"] == 204800
    assert entries[1]["name"] == "my test plate.3mf"
    assert entries[1]["path"] == "/timelapse/my test plate.3mf"

    dest = tmp_path / "out" / "model.3mf"
    written = ftps_client.download_file_ftps("192.0.2.52", "CODE123", "/model.3mf", dest)
    assert written == 9
    assert dest.read_bytes() == b"hello 3mf"
    assert not dest.with_suffix(".3mf.part").exists()

    assert ftps_client.delete_file_ftps("192.0.2.52", "CODE123", "/model.3mf") is True
    assert ("delete", "/model.3mf") in calls


def test_api_actions_and_ftps_file_routes(tmp_path, monkeypatch, h3c_sample_payload):
    import ftplib
    from conftest import HUB_URL
    from fastapi.testclient import TestClient
    from backend import app as app_mod
    from backend.protocol.commands import SUPPORTED_ACTIONS
    from backend.protocol.mqtt_manager import MqttManager, PrinterWorker
    from backend.storage import HubStorage
    from backend.studio_bridge import StudioBridge

    store = HubStorage(db_path=tmp_path / "hub.db")
    store.upsert_printer({
        "id": "h3c-main",
        "name": "Bambu Lab H3C",
        "model": "H3C",
        "ip": "192.0.2.52",
        "serial": "32XC0000000001",
        "cred_source": "custom",
        "access_code": "TOPSECRET",
        "enabled": True,
    })
    mgr = MqttManager(store)
    worker = PrinterWorker(mgr, store.get_printer("h3c-main", include_secrets=True))
    worker.serial = "32XC0000000001"
    worker.access_code = "TOPSECRET"
    worker.connected = True
    worker.state_complete = True
    worker.raw_print = dict(h3c_sample_payload)
    mgr.workers["h3c-main"] = worker
    app = app_mod.create_app(
        storage=store,
        mqtt_manager=mgr,
        studio_bridge=StudioBridge(studio_root=tmp_path / "no-studio"),
        enable_mqtt_startup=False,
    )

    deleted_calls: list[str] = []

    def fake_list(host: str, access_code: str, remote_dir: str = "/", timeout: float = 15.0):
        if remote_dir == "/err":
            raise ftplib.error_perm("550 Not found")
        return [{"is_dir": False, "size": 123, "name": "plate.3mf", "path": f"{remote_dir.rstrip('/')}/plate.3mf", "raw": ""}]

    def fake_delete(host: str, access_code: str, remote_path: str, timeout: float = 15.0) -> bool:
        deleted_calls.append(remote_path)
        return True

    monkeypatch.setattr(app_mod, "list_files_ftps", fake_list)
    monkeypatch.setattr(app_mod, "delete_file_ftps", fake_delete)

    with TestClient(app, base_url=HUB_URL) as client:
        actions_resp = client.get("/api/printers/h3c-main/actions")
        assert actions_resp.status_code == 200
        assert actions_resp.json() == {"actions": list(SUPPORTED_ACTIONS)}

        files_resp = client.get("/api/printers/h3c-main/files?dir=/timelapse")
        assert files_resp.status_code == 200
        assert files_resp.json()["dir"] == "/timelapse"
        assert len(files_resp.json()["files"]) == 1

        assert client.get("/api/printers/h3c-main/files?dir=/../etc").status_code == 400
        assert client.get("/api/printers/h3c-main/files?dir=/err").status_code == 502

        assert client.delete("/api/printers/h3c-main/files?path=/../secret.3mf").status_code == 400

        # Dry run succeeds even in read_only_cloud mode
        dry_resp = client.delete("/api/printers/h3c-main/files?path=/plate.3mf&dry_run=true")
        assert dry_resp.status_code == 200
        assert dry_resp.json() == {"ok": True, "dry_run": True, "path": "/plate.3mf"}
        assert deleted_calls == []

        # Live delete blocked with 409 in read_only_cloud mode
        cloud_resp = client.delete("/api/printers/h3c-main/files?path=/plate.3mf")
        assert cloud_resp.status_code == 409
        assert cloud_resp.json()["error"] == "read_only_cloud"
        assert deleted_calls == []

        # Switch worker to LAN Developer Mode (fun bit 29 = 0) -> live delete succeeds
        worker.raw_print = {**h3c_sample_payload, "fun": "3EC18FFF9CFF"}
        ok_resp = client.delete("/api/printers/h3c-main/files?path=plate.3mf")
        assert ok_resp.status_code == 200
        assert ok_resp.json() == {"ok": True, "dry_run": False, "deleted": "/plate.3mf"}
        assert deleted_calls == ["/plate.3mf"]

        audits = store.list_audit("h3c-main", limit=10)
        statuses = [a["status"] for a in audits]
        assert "dry_run" in statuses
        assert "blocked_cloud_mode" in statuses
        assert "sent" in statuses
