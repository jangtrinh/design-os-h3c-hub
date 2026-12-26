"""A misspelled field must be an error: ignoring it turned previews into real commands."""
from __future__ import annotations

import pytest

# Every parameter set that the web UI and the CLI send today.
CALLER_SHAPES = [
    ("pause", {}),
    ("resume", {}),
    ("stop", {}),
    ("home", {}),
    ("retry_load_filament", {}),
    ("done_load_filament", {}),
    ("chamber_light", {"on": True}),
    ("chamber_light", {"on": False, "dual": True}),
    ("heatbed_light", {"on": True}),
    ("speed_profile", {"level": 2}),
    ("set_temperature", {"target": "bed", "temp_c": 60}),
    ("set_fan", {"fan": "part", "pct": 50}),
    ("set_airduct", {"mode_id": 1}),
    ("move_axis", {"axis": "Z", "distance_mm": 10}),
    ("move_axis", {"axis": "X", "distance_mm": 10, "speed": 1200}),
    ("skip_objects", {"obj_list": [12]}),
    ("switch_tool", {"tool": 1}),
    ("extrude_retract", {"direction": "extrude", "distance_mm": 5, "force": True}),
    ("ams_drying", {"ams_id": 32, "zone_id": 0, "temp_c": 65, "duration_hours": 8, "mode": 1}),
    ("ams_drying", {"ams_id": 32, "temp_c": 65, "duration_hours": 8, "rotate_tray": True, "force_override": False}),
    ("ams_drying", {"ams_id": 32, "zone_id": 0, "mode": 0}),
    (
        "set_ams_filament",
        {
            "slot_id": 0, "tray_info_idx": "GFG00", "tray_type": "PETG", "color_hex": "FFFFFF",
            "nozzle_temp_min": 230, "nozzle_temp_max": 260, "ams_id": 32,
        },
    ),
    ("load_filament", {"slot_id": 0, "temperature": 0, "external": False, "ams_id": 32}),
    ("unload_filament", {"ams_id": 32}),
    ("read_rfid", {"ams_id": 32, "slot_id": 0, "use_gcode": True}),
    (
        "ams_user_setting",
        {"ams_id": 0, "startup_read_option": True, "tray_read_option": True, "calibrate_remain_flag": False},
    ),
    (
        "xcam_control",
        {"module_name": "spaghetti_detector", "control": True, "print_halt": True, "halt_print_sensitivity": "low"},
    ),
    ("prompt_sound", {"enable": True}),
    ("buzzer", {"mode": "silent"}),
    ("switch_camera", {"camera_id": 4}),
    ("gcode", {"gcode": "M400"}),
    (
        "project_file",
        {
            "remote_path": "a.3mf", "plate": 1, "ams_mapping": [28], "bed_leveling": True, "flow_cali": True,
            "timelapse": True, "use_ams": True, "subtask_name": "a_P1",
        },
    ),
]


@pytest.mark.parametrize(("action", "params"), CALLER_SHAPES, ids=[a for a, _ in CALLER_SHAPES])
def test_known_callers_pass(make_hub, full_report, action, params):
    hub = make_hub(full_report)
    response = hub.command(action, params)
    assert response.status_code == 200, response.text


def test_every_action_has_a_caller_shape():
    from backend.protocol.commands import SUPPORTED_ACTIONS

    assert {action for action, _ in CALLER_SHAPES} == set(SUPPORTED_ACTIONS)


@pytest.mark.parametrize("body", [{"dryrun": True}, {"dryRun": True}, {"param": {}}])
def test_misspelled_body_field_is_refused(make_hub, full_report, body):
    hub = make_hub(full_report)
    assert hub.command("home", **body).status_code == 422
    assert hub.link.commands == []


def test_dry_run_in_the_query_string_is_refused(make_hub, full_report):
    hub = make_hub(full_report)
    response = hub.api.post("/api/printers/lab/command?dry_run=true", json={"action": "home"})
    assert response.status_code == 400 and "dry_run" in response.json()["detail"]
    assert hub.link.commands == []


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("home", {"dry_run": True}),
        ("ams_drying", {"ams_id": 32, "temp": 45}),
        ("ams_drying", {"ams_id": 32}),
        ("move_axis", {"axis": "X", "distance_mm": 5, "relative": True}),
        ("set_temperature", {"target": "nozzle", "temp": 200}),
        ("set_temperature", {"target": "nozzle", "temp_c": None}),
        ("set_temperature", {"target": "nozzle", "temp_c": [200]}),
        ("set_temperature", {"target": "nozzle", "temp_c": 1e999}),
    ],
)
def test_unknown_missing_or_unusable_parameter_is_refused(make_hub, full_report, action, params):
    import json

    hub = make_hub(full_report)
    body = json.dumps({"action": action, "params": params})
    response = hub.api.post(
        "/api/printers/lab/command", content=body, headers={"content-type": "application/json"}
    )
    assert response.status_code == 400, response.text
    assert action in response.json()["detail"]
    assert hub.link.commands == []


def test_removing_a_printer_has_no_preview(make_hub, full_report):
    hub = make_hub(full_report)
    assert hub.api.delete("/api/printers/lab?dry_run=true").status_code == 400
    assert hub.store.get_printer("lab") is not None


def test_misspelled_query_does_not_delete_a_file(make_hub, full_report, monkeypatch):
    from backend import app as app_mod

    deleted: list[str] = []
    monkeypatch.setattr(app_mod, "delete_file_ftps", lambda _ip, _code, path: deleted.append(path))
    hub = make_hub(full_report)
    response = hub.api.delete("/api/printers/lab/files", params={"path": "/a.3mf", "dryRun": "true"})
    assert response.status_code == 400 and "dryRun" in response.json()["detail"]
    assert deleted == []


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/printers", {"name": "New", "ip": "192.0.2.60", "enable": False}),
        ("POST", "/api/onboarding/test-connection", {"ip": "192.0.2.60", "code": "x"}),
        ("PUT", "/api/printers/lab/spools/manual", {"ui_slot": 1, "remain_g": 100, "type": "PLA"}),
        ("POST", "/api/printers/lab/print-studio-plate", {"variant_id": "a", "plate_index": 1, "dryRun": True}),
    ],
)
def test_other_requests_refuse_unknown_fields_too(make_hub, full_report, method, path, body):
    hub = make_hub(full_report)
    assert hub.api.request(method, path, json=body).status_code == 422


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("POST", "/api/printers", {"name": "New", "ip": "192.0.2.60"}),
        ("POST", "/api/onboarding/test-connection", {"ip": "192.0.2.60"}),
        ("PUT", "/api/printers/lab/spools/manual", {"ui_slot": 1, "remain_g": 100}),
        ("POST", "/api/printers/lab/refresh", None),
    ],
)
def test_other_requests_refuse_an_unknown_query(make_hub, full_report, method, path, body):
    hub = make_hub(full_report)
    response = hub.api.request(method, path, params={"dry_run": "true"}, json=body)
    assert response.status_code == 400 and "dry_run" in response.json()["detail"]
