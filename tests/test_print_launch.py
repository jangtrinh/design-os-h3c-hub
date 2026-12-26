"""Launching a print: the exact file and plate, and never on top of a running job."""
from __future__ import annotations

import json
from pathlib import Path
import zipfile

import pytest

from backend import app as app_mod


BLACK_ONLY = '<plate><metadata key="index" value="1"/><filament id="3" color="#000000" used_g="80"/></plate>'


def _write_3mf(path: Path, gcode_plates: tuple[int, ...], slice_info: str = "") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("3D/3dmodel.model", "<model/>")
        for plate in gcode_plates:
            zf.writestr(f"Metadata/plate_{plate}.gcode", "G28\n")
        if slice_info:
            zf.writestr("Metadata/slice_info.config", f"<config>{slice_info}</config>")


@pytest.fixture
def studio_root(tmp_path: Path) -> Path:
    root = tmp_path / "studio"
    print_dir = root / "products" / "demo" / "print"
    _write_3mf(print_dir / "demo-sliced.3mf", (1, 2))
    _write_3mf(print_dir / "demo-black-drawers.3mf", ())
    _write_3mf(print_dir / "demo-black-sliced.3mf", (1,), BLACK_ONLY)
    (print_dir / "broken.3mf").write_bytes(b"not a zip")
    _write_3mf(root / "print" / "outside.3mf", (1,))
    (print_dir / "h3c-print-plan.json").write_text(json.dumps({"production": {"sliced_plates": []}}))
    return root


@pytest.fixture
def uploads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []
    monkeypatch.setattr(app_mod, "upload_file_ftps", lambda _ip, _code, local, _remote: sent.append(local.name) or 1)
    return sent


def _launch(hub, **body):
    request = {"product_id": "demo", "variant_id": "demo-sliced", "plate_index": 1, "ams_mapping": [28], "bed_clear_confirmed": True, **body}
    return hub.api.post("/api/printers/lab/print-studio-plate", json=request)


def test_sliced_plate_is_uploaded_and_started(make_hub, full_report, studio_root, uploads):
    hub = make_hub(full_report, studio_root)
    response = _launch(hub, plate_index=2)
    assert response.status_code == 200, response.text
    assert uploads == ["demo-sliced.3mf"]
    assert hub.link.commands[0]["print"]["param"] == "Metadata/plate_2.gcode"


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize(
    ("body", "status", "reason"),
    [
        ({"variant_id": "demo-slcied"}, 404, "demo-slcied"),
        ({"product_id": "nope"}, 404, "nope"),
        ({"product_id": "../products/demo"}, 404, "../products/demo"),
        ({"product_id": "..", "variant_id": "outside"}, 404, "outside"),
        ({"plate_index": 7}, 400, "plate 7"),
        ({"variant_id": "demo-black-drawers"}, 400, "not sliced"),
        ({"variant_id": "broken"}, 400, "broken.3mf"),
    ],
)
def test_no_substitute_is_printed(make_hub, full_report, studio_root, uploads, body, status, reason, dry_run):
    hub = make_hub(full_report, studio_root)
    response = _launch(hub, dry_run=dry_run, **body)
    assert response.status_code == status, response.text
    assert reason in response.json()["detail"]
    assert uploads == [] and hub.link.commands == []


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("mapping", [[29], [-1, -1], [29, -1, -1]])
def test_every_filament_of_the_plate_needs_a_slot(make_hub, full_report, studio_root, uploads, mapping, dry_run):
    hub = make_hub(full_report, studio_root)
    response = _launch(hub, variant_id="demo-black-sliced", ams_mapping=mapping, dry_run=dry_run)
    assert response.status_code == 400, response.text
    assert "filament 3" in response.json()["detail"]
    assert uploads == [] and hub.link.commands == []


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("mapping", [[0], [-1, -1, 8], [28, 37], [28, -2]])
def test_a_slot_the_printer_does_not_have_is_refused(make_hub, full_report, studio_root, uploads, mapping, dry_run):
    hub = make_hub(full_report, studio_root)
    response = _launch(hub, ams_mapping=mapping, dry_run=dry_run)
    assert response.status_code == 400, response.text
    assert "28, 29" in response.json()["detail"]
    assert uploads == [] and hub.link.commands == []


@pytest.mark.parametrize(
    "slice_info",
    ["<plate>", BLACK_ONLY.replace('id="3"', 'id="0"'), BLACK_ONLY.replace('id="3"', 'id="x"'), BLACK_ONLY.replace('id="3" ', "")],
)
def test_a_damaged_filament_list_is_not_printed(make_hub, full_report, studio_root, uploads, slice_info):
    _write_3mf(studio_root / "products" / "demo" / "print" / "damaged-sliced.3mf", (1,), slice_info)
    hub = make_hub(full_report, studio_root)
    assert _launch(hub, variant_id="damaged-sliced", ams_mapping=[-1, 28]).status_code == 400
    assert uploads == [] and hub.link.commands == []


def test_a_filament_list_with_a_bad_checksum_is_not_printed(make_hub, full_report, studio_root, uploads):
    path = studio_root / "products" / "demo" / "print" / "demo-black-sliced.3mf"
    path.write_bytes(path.read_bytes().replace(b'color="#000000"', b'color="#000001"', 1))
    hub = make_hub(full_report, studio_root)
    assert _launch(hub, variant_id="demo-black-sliced", ams_mapping=[-1, -1, 29]).status_code == 400
    assert uploads == [] and hub.link.commands == []


def test_the_mapping_reaches_the_printer_unchanged(make_hub, full_report, studio_root, uploads):
    hub = make_hub(full_report, studio_root)
    assert _launch(hub, variant_id="demo-black-sliced", ams_mapping=[-1, -1, 29]).status_code == 200
    assert hub.link.commands[0]["print"]["ams_mapping"] == [-1, -1, 29]
    assert _launch(hub, variant_id="demo-black-sliced", ams_mapping=[0], use_ams=False).status_code == 200


def test_failed_upload_starts_nothing(make_hub, full_report, studio_root, monkeypatch):
    def refuse(*_args):
        raise OSError("connection refused, code TESTCODE1")

    monkeypatch.setattr(app_mod, "upload_file_ftps", refuse)
    hub = make_hub(full_report, studio_root)
    response = _launch(hub)
    assert response.status_code == 502
    assert "TESTCODE1" not in response.text
    assert hub.link.commands == []


MOTION = [
    ("project_file", {"remote_path": "a.3mf", "ams_mapping": [28]}),
    ("home", {}),
    ("move_axis", {"axis": "Z", "distance_mm": -50}),
    ("switch_tool", {"tool": 1}),
]
FILAMENT = [
    ("extrude_retract", {"distance_mm": 10, "force": True}),
    ("load_filament", {"ams_id": 32, "slot_id": 0}),
    ("unload_filament", {"ams_id": 32}),
    ("read_rfid", {"ams_id": 32, "slot_id": 0}),
]


@pytest.mark.parametrize("state", ["RUNNING", "PREPARE", "SLICING", "PAUSE"])
@pytest.mark.parametrize(("action", "params"), MOTION, ids=[a for a, _ in MOTION])
def test_an_active_job_blocks_motion_and_new_prints(make_hub, full_report, state, action, params):
    hub = make_hub({**full_report, "gcode_state": state})
    response = hub.command(action, params)
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["error"] == "safety_interlock"
    assert hub.link.commands == []
    assert hub.command(action, params, dry_run=True).status_code == 200


@pytest.mark.parametrize(("action", "params"), FILAMENT, ids=[a for a, _ in FILAMENT])
def test_filament_can_be_changed_while_paused_but_not_while_printing(make_hub, full_report, action, params):
    hub = make_hub({**full_report, "gcode_state": "RUNNING"})
    assert hub.command(action, params).status_code == 422
    assert hub.link.commands == []
    hub.link.report({"command": "push_status", "msg": 1, "gcode_state": "PAUSE"})
    assert hub.command(action, params).status_code == 200


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("pause", {}),
        ("stop", {}),
        ("chamber_light", {"on": True}),
        ("speed_profile", {"level": 1}),
        ("set_temperature", {"target": "bed", "temp_c": 65}),
        ("skip_objects", {"obj_list": [3]}),
    ],
)
def test_ordinary_controls_work_while_printing(make_hub, full_report, action, params):
    hub = make_hub({**full_report, "gcode_state": "RUNNING"})
    assert hub.command(action, params).status_code == 200


def test_a_running_job_stops_the_launch_before_the_upload(make_hub, full_report, studio_root, uploads):
    hub = make_hub({**full_report, "gcode_state": "RUNNING"}, studio_root)
    assert _launch(hub, dry_run=True).status_code == 200
    assert _launch(hub).status_code == 422
    assert uploads == [] and hub.link.commands == []
