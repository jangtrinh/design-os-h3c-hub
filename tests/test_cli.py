from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any
import zipfile

import httpx
import pytest
from typer.testing import CliRunner

from backend import cli_client, storage as storage_mod
from backend.cli import app
from backend.config import sanitize_value
from backend.protocol.commands import SUPPORTED_ACTIONS
from backend.protocol.parser import parse_printer_snapshot

runner = CliRunner()

TEST_IP = "192.0.2.50"
TEST_SERIAL = "32X0TEST000001"
TEST_ACCESS_CODE = "TESTCODE1"


@pytest.fixture(autouse=True)
def isolated_cli_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate SQLite DB, env vars, and slicer config from host environment."""
    db_path = tmp_path / "bambu_hub.db"
    monkeypatch.setattr(storage_mod, "DB_PATH", db_path)
    monkeypatch.setattr(storage_mod, "ensure_data_dirs", lambda: None)
    monkeypatch.setenv("BAMBU_HUB_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BAMBU_STUDIO_CONF", str(tmp_path / "missing_slicer.conf"))
    for var in (
        "BAMBU_HUB_PRINTER",
        "BAMBU_HUB_MODE",
        "BAMBU_HUB_URL",
        "H3C_IP",
        "H3C_SERIAL",
        "H3C_ACCESS_CODE",
    ):
        monkeypatch.delenv(var, raising=False)
    return db_path


def _seed_printer(db_path: Path, printer_id: str = "h3c-main") -> None:
    store = storage_mod.HubStorage(db_path=db_path)
    store.upsert_printer(
        {
            "id": printer_id,
            "name": "Lab H3C",
            "model": "H3C",
            "ip": TEST_IP,
            "serial": TEST_SERIAL,
            "cred_source": "custom",
            "access_code": TEST_ACCESS_CODE,
            "enabled": True,
        }
    )


def _make_snapshot(
    h3c_sample_payload: dict[str, Any],
    *,
    printer_id: str = "h3c-main",
    control_mode: str = "unlocked_lan_dev",
    nozzle_c: float | None = None,
    pla_in_ams: bool = False,
    hms: list[dict[str, Any]] | None = None,
    print_error: int = 0,
) -> dict[str, Any]:
    raw = copy.deepcopy(h3c_sample_payload)
    if pla_in_ams:
        raw["ams"]["ams"][0]["tray"][0]["tray_type"] = "PLA"
        raw["ams"]["ams"][0]["tray"][0]["tray_sub_brands"] = "PLA Basic"
    if hms is not None:
        raw["hms"] = hms
    if print_error:
        raw["print_error"] = print_error

    rec = {
        "id": printer_id,
        "name": "Lab H3C",
        "model": "H3C",
        "ip": TEST_IP,
        "serial": TEST_SERIAL,
        "cred_source": "custom",
        "custom_access_code": TEST_ACCESS_CODE,
    }
    snap = parse_printer_snapshot(
        rec,
        raw,
        connected=True,
        access_code=TEST_ACCESS_CODE,
    )
    snap["control_mode"] = control_mode
    if nozzle_c is not None:
        snap["thermals"]["nozzle_c"] = nozzle_c
    return sanitize_value(snap, serial=TEST_SERIAL, access_code=TEST_ACCESS_CODE)


def _assert_no_secrets(text: str) -> None:
    assert TEST_SERIAL not in text
    assert TEST_ACCESS_CODE not in text


def test_help_lists_all_commands_and_subcommands() -> None:
    res = runner.invoke(app, ["--help"])
    assert res.exit_code == 0
    for name in (
        "discover",
        "test",
        "status",
        "hms",
        "audit",
        "watch",
        "gcode",
        "actions",
        "serve",
        "printers",
        "job",
        "print",
        "temp",
        "fan",
        "light",
        "airduct",
        "motion",
        "ams",
        "xcam",
        "sound",
        "camera",
        "media",
        "files",
    ):
        assert name in res.stdout


def test_actions_json_returns_all_supported_actions() -> None:
    res = runner.invoke(app, ["actions", "--json"])
    assert res.exit_code == 0
    data = json.loads(res.stdout)
    assert len(SUPPORTED_ACTIONS) == 28
    assert data["actions"] == list(SUPPORTED_ACTIONS)


@pytest.mark.parametrize("args", [["status", "--json"], ["--json", "status"]])
def test_status_json_both_placements_hub_http_and_masks_secrets(
    args: list[str],
    monkeypatch: pytest.MonkeyPatch,
    h3c_sample_payload: dict[str, Any],
) -> None:
    snap = _make_snapshot(h3c_sample_payload)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/health":
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/api/printers":
            return httpx.Response(200, json={"printers": [snap]})
        if request.url.path == "/api/printers/h3c-main/state":
            return httpx.Response(200, json={"printer": snap})
        return httpx.Response(404, json={"detail": "Not found"})

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def fake_httpx_client(*c_args: Any, **c_kwargs: Any) -> httpx.Client:
        c_kwargs["transport"] = transport
        return real_client(*c_args, **c_kwargs)

    monkeypatch.setattr(cli_client.httpx, "Client", fake_httpx_client)

    res = runner.invoke(app, args)
    assert res.exit_code == 0
    _assert_no_secrets(res.stdout)
    data = json.loads(res.stdout)
    assert data["id"] == "h3c-main"
    assert data["serial_masked"] == "32X0***"
    assert data["control_mode"] == "unlocked_lan_dev"


def test_direct_mode_status_does_not_touch_http_hub(
    isolated_cli_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    h3c_sample_payload: dict[str, Any],
) -> None:
    _seed_printer(isolated_cli_env)
    snap = _make_snapshot(h3c_sample_payload)

    def fail_http(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("HTTP Hub should not be contacted in --mode direct")

    monkeypatch.setattr(httpx.Client, "request", fail_http)
    monkeypatch.setattr(httpx.Client, "get", fail_http)
    monkeypatch.setattr(cli_client, "fetch_direct_snapshot", lambda *a, **kw: snap)

    res = runner.invoke(app, ["--mode", "direct", "status", "--json"])
    assert res.exit_code == 0
    _assert_no_secrets(res.stdout)
    data = json.loads(res.stdout)
    assert data["id"] == "h3c-main"
    assert data["serial_masked"] == "32X0***"
    assert data["thermals"]["nozzle_c"] == 42.0


def test_discover_ams_hms_and_audit_json(
    isolated_cli_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    h3c_sample_payload: dict[str, Any],
) -> None:
    _seed_printer(isolated_cli_env)
    snap = _make_snapshot(
        h3c_sample_payload,
        hms=[{"attr": 0x07000100, "code": 0x00020001}],
        print_error=12345,
    )
    monkeypatch.setattr(cli_client, "fetch_direct_snapshot", lambda *a, **kw: snap)
    monkeypatch.setattr(
        cli_client,
        "discover_printers",
        lambda: {
            "active_studio_ips": [TEST_IP],
            "candidates": [
                {
                    "import_id": "studio:0",
                    "source": "Bambu Studio",
                    "name": "Lab H3C",
                    "model": "H3C",
                    "ip": TEST_IP,
                    "serial": TEST_SERIAL,
                    "serial_masked": "32X0***",
                    "has_access_code": True,
                }
            ],
        },
    )

    # discover --json
    d_res = runner.invoke(app, ["--mode", "direct", "discover", "--json"])
    assert d_res.exit_code == 0
    _assert_no_secrets(d_res.stdout)
    d_data = json.loads(d_res.stdout)
    assert d_data["active_studio_ips"] == [TEST_IP]
    assert d_data["candidates"][0]["serial_masked"] == "32X0***"

    # ams list --json
    a_res = runner.invoke(app, ["--mode", "direct", "ams", "list", "--json"])
    assert a_res.exit_code == 0
    a_data = json.loads(a_res.stdout)
    assert a_data["printer_id"] == "h3c-main"
    assert len(a_data["ams"]["units"]) == 1
    assert a_data["ams"]["units"][0]["unit_id"] == "32"

    # hms --json
    h_res = runner.invoke(app, ["--mode", "direct", "hms", "--json"])
    assert h_res.exit_code == 0
    h_data = json.loads(h_res.stdout)
    assert h_data["printer_id"] == "h3c-main"
    assert h_data["print_error"] == 12345
    assert len(h_data["hms"]) == 1
    assert h_data["hms"][0]["code"] == "HMS_0700-0100-0002-0001"

    # Record an audit entry via dry-run command, then inspect audit --json
    dry = runner.invoke(app, ["--mode", "direct", "job", "pause", "--dry-run", "--json"])
    assert dry.exit_code == 0

    au_res = runner.invoke(app, ["--mode", "direct", "audit", "--json"])
    assert au_res.exit_code == 0
    au_data = json.loads(au_res.stdout)
    assert au_data["printer_id"] == "h3c-main"
    assert len(au_data["entries"]) >= 1
    assert au_data["entries"][0]["action"] == "pause"
    assert au_data["entries"][0]["status"] == "dry_run"


def test_mutating_dry_run_commands_and_safety_interlocks(
    isolated_cli_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    h3c_sample_payload: dict[str, Any],
) -> None:
    _seed_printer(isolated_cli_env)
    snap = _make_snapshot(h3c_sample_payload, nozzle_c=42.0, pla_in_ams=True)

    def fail_publish(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("_publish_direct_mqtt must not be called for --dry-run")

    monkeypatch.setattr(cli_client, "fetch_direct_snapshot", lambda *a, **kw: snap)
    monkeypatch.setattr(cli_client, "_publish_direct_mqtt", fail_publish)

    cases: list[tuple[list[str], Any]] = [
        (["job", "pause", "--dry-run", "--json"], lambda p: p[0]["print"]["command"] == "pause"),
        (["temp", "nozzle", "250", "--dry-run", "--json"], lambda p: p[0]["print"]["param"] == "M104 S250\n"),
        (
            ["fan", "chamber", "60", "--dry-run", "--json"],
            lambda p: p[0]["print"]["command"] == "set_fan" and p[0]["print"]["speed"] == 60,
        ),
        (
            ["light", "heatbed", "on", "--dry-run", "--json"],
            lambda p: p[0]["system"]["led_node"] == "heatbed_light" and p[0]["system"]["led_mode"] == "on",
        ),
        (["motion", "tool", "2", "--dry-run", "--json"], lambda p: p[0]["print"]["param"] == "T2\n"),
        (
            ["ams", "load", "--ams-id", "32", "--slot", "0", "--dry-run", "--json"],
            lambda p: p[0]["print"]["command"] == "ams_change_filament" and p[0]["print"]["target"] == 8192,
        ),
        (
            ["ams", "unload", "--ams-id", "32", "--dry-run", "--json"],
            lambda p: p[0]["print"]["command"] == "ams_change_filament" and p[0]["print"]["slot_id"] == 255,
        ),
        (["gcode", "G28", "--dry-run", "--json"], lambda p: p[0]["print"]["param"] == "G28\n"),
        (
            ["xcam", "set", "spaghetti_detector", "on", "--dry-run", "--json"],
            lambda p: p[0]["xcam"]["command"] == "xcam_control_set" and p[0]["xcam"]["module_name"] == "spaghetti_detector",
        ),
        (
            ["sound", "buzzer", "beeping", "--dry-run", "--json"],
            lambda p: len(p) == 2 and p[1]["print"]["command"] == "buzzer_ctrl" and p[1]["print"]["mode"] == 2,
        ),
    ]

    for cmd_args, check in cases:
        res = runner.invoke(app, ["--mode", "direct", *cmd_args])
        assert res.exit_code == 0, f"{cmd_args} failed: {res.stdout} {res.stderr}"
        data = json.loads(res.stdout)
        assert data["ok"] is True
        assert data["dry_run"] is True
        assert check(data["payloads"]), f"Unexpected payload for {cmd_args}: {data['payloads']}"

    # Safety interlock 1: AMS dry >= 55 C with PLA in bay -> exit 3
    dry_blocked = runner.invoke(
        app, ["--mode", "direct", "ams", "dry", "--temp", "65", "--hours", "4", "--dry-run", "--json"]
    )
    assert dry_blocked.exit_code == 3
    err_dry = json.loads(dry_blocked.stdout)
    assert err_dry["ok"] is False
    assert err_dry["exit_code"] == 3
    assert "PLA" in err_dry["error"]

    # Safety interlock 2: cold nozzle extrude (< 170 C) -> exit 3; with --force -> exit 0
    cold_ext = runner.invoke(app, ["--mode", "direct", "motion", "extrude", "10", "--dry-run", "--json"])
    assert cold_ext.exit_code == 3
    err_ext = json.loads(cold_ext.stdout)
    assert err_ext["ok"] is False
    assert err_ext["exit_code"] == 3
    assert "170" in err_ext["error"]

    forced_ext = runner.invoke(
        app, ["--mode", "direct", "motion", "extrude", "10", "--force", "--dry-run", "--json"]
    )
    assert forced_ext.exit_code == 0
    ok_ext = json.loads(forced_ext.stdout)
    assert ok_ext["dry_run"] is True
    assert "G0 E10.0" in ok_ext["payloads"][0]["print"]["param"]


def test_print_file_dry_run_and_requires_bed_clear(
    isolated_cli_env: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    h3c_sample_payload: dict[str, Any],
) -> None:
    _seed_printer(isolated_cli_env)
    snap = _make_snapshot(h3c_sample_payload)
    monkeypatch.setattr(cli_client, "fetch_direct_snapshot", lambda *a, **kw: snap)

    model_file = tmp_path / "bracket.3mf"
    with zipfile.ZipFile(model_file, "w") as zf:
        zf.writestr("Metadata/plate_1.gcode", "G28\n")

    # --dry-run succeeds without --bed-clear
    dry_res = runner.invoke(app, ["--mode", "direct", "print", "file", str(model_file), "--ams-mapping", "28", "--dry-run", "--json"])
    assert dry_res.exit_code == 0
    dry_data = json.loads(dry_res.stdout)
    assert dry_data["ok"] is True
    assert dry_data["dry_run"] is True
    assert dry_data["upload"]["remote_path"] == "/bracket.3mf"
    assert dry_data["payloads"][0]["print"]["command"] == "project_file"

    # A plate that is not in the file exits 2, in a preview too
    no_plate = runner.invoke(
        app, ["--mode", "direct", "print", "file", str(model_file), "--plate", "4", "--dry-run", "--json"]
    )
    assert no_plate.exit_code == 2
    assert "plate 4" in json.loads(no_plate.stdout)["error"]

    # Without --bed-clear (and without --dry-run) exits 2
    no_clear = runner.invoke(app, ["--mode", "direct", "print", "file", str(model_file), "--json"])
    assert no_clear.exit_code == 2
    err_data = json.loads(no_clear.stdout)
    assert err_data["ok"] is False
    assert err_data["exit_code"] == 2
    assert "--bed-clear" in err_data["error"]


def test_files_list_and_delete_cloud_lock_vs_unlocked(
    isolated_cli_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    h3c_sample_payload: dict[str, Any],
) -> None:
    _seed_printer(isolated_cli_env)
    monkeypatch.setattr(
        cli_client,
        "list_files_ftps",
        lambda ip, code, remote_dir="/", timeout=15.0: [
            {"name": "foo.3mf", "path": "/foo.3mf", "size": 1024, "is_dir": False}
        ],
    )

    list_res = runner.invoke(app, ["--mode", "direct", "files", "list", "--json"])
    assert list_res.exit_code == 0
    list_data = json.loads(list_res.stdout)
    assert list_data["dir"] == "/"
    assert list_data["files"][0]["path"] == "/foo.3mf"

    # read_only_cloud -> delete exits 4 and never invokes FTPS delete
    deleted_paths: list[str] = []
    monkeypatch.setattr(
        cli_client,
        "delete_file_ftps",
        lambda ip, code, remote_path, timeout=15.0: deleted_paths.append(remote_path),
    )

    cloud_snap = _make_snapshot(h3c_sample_payload, control_mode="read_only_cloud")
    monkeypatch.setattr(cli_client, "fetch_direct_snapshot", lambda *a, **kw: cloud_snap)

    del_blocked = runner.invoke(app, ["--mode", "direct", "files", "delete", "foo.3mf", "--json"])
    assert del_blocked.exit_code == 4
    blocked_data = json.loads(del_blocked.stdout)
    assert blocked_data["ok"] is False
    assert blocked_data["exit_code"] == 4
    assert deleted_paths == []

    # unlocked_lan_dev -> delete succeeds
    unlocked_snap = _make_snapshot(h3c_sample_payload, control_mode="unlocked_lan_dev")
    monkeypatch.setattr(cli_client, "fetch_direct_snapshot", lambda *a, **kw: unlocked_snap)

    del_ok = runner.invoke(app, ["--mode", "direct", "files", "delete", "foo.3mf", "--json"])
    assert del_ok.exit_code == 0
    ok_data = json.loads(del_ok.stdout)
    assert ok_data["ok"] is True
    assert ok_data["deleted"] == "/foo.3mf"
    assert deleted_paths == ["/foo.3mf"]


def test_live_write_in_read_only_cloud_exits_4(
    isolated_cli_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    h3c_sample_payload: dict[str, Any],
) -> None:
    _seed_printer(isolated_cli_env)
    cloud_snap = _make_snapshot(h3c_sample_payload, control_mode="read_only_cloud")
    monkeypatch.setattr(cli_client, "fetch_direct_snapshot", lambda *a, **kw: cloud_snap)
    monkeypatch.setattr(
        cli_client,
        "_publish_direct_mqtt",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("MQTT publish must not run in read_only_cloud")),
    )

    res = runner.invoke(app, ["--mode", "direct", "job", "pause", "--json"])
    assert res.exit_code == 4
    data = json.loads(res.stdout)
    assert data["ok"] is False
    assert data["exit_code"] == 4
    assert "Cloud Mode" in data["error"]

    # Also verify Hub HTTP 409 read_only_cloud maps to exit code 4
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/health":
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/api/printers/h3c-main/command":
            return httpx.Response(
                409,
                json={
                    "error": "read_only_cloud",
                    "message": "Printer is currently in Cloud Mode (MQTT_SIGNATURE_REQUIRED=1).",
                    "payloads": [],
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(
        cli_client.httpx,
        "Client",
        lambda *a, **kw: real_client(*a, **{**kw, "transport": transport}),
    )

    hub_res = runner.invoke(app, ["--mode", "hub", "-p", "h3c-main", "job", "pause", "--json"])
    assert hub_res.exit_code == 4
    hub_data = json.loads(hub_res.stdout)
    assert hub_data["ok"] is False
    assert hub_data["exit_code"] == 4
    assert "Cloud Mode" in hub_data["error"]
