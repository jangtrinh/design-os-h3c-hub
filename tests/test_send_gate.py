"""Writes wait for a full status report; stopping things never does."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import zipfile

import pytest
from typer.testing import CliRunner

from backend import app as app_mod, cli_client, storage as storage_mod
from backend.cli import app as cli_app
from backend.protocol import discovery
from backend.protocol.parser import parse_printer_snapshot

DELTA = {"command": "push_status", "msg": 1, "nozzle_temper": 30.0, "bed_temper": 25.0}
CREDS = ["--ip", "192.0.2.50", "--serial", "32X0TEST000001", "--access-code", "TESTCODE1"]


@pytest.fixture
def ftps_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    for module in (app_mod, cli_client):
        monkeypatch.setattr(module, "delete_file_ftps", lambda *a, **k: calls.append("delete"))
        monkeypatch.setattr(module, "upload_file_ftps", lambda *a, **k: calls.append("upload") or 1)
    return calls


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("home", {}),
        ("resume", {}),
        ("chamber_light", {"on": True}),
        ("set_temperature", {"target": "nozzle", "temp_c": 220}),
        ("ams_drying", {"ams_id": 32, "temp_c": 45}),
        ("project_file", {"remote_path": "a.3mf", "ams_mapping": [28]}),
    ],
)
def test_writes_wait_for_the_first_full_report(make_hub, full_report, action, params):
    hub = make_hub(DELTA)
    assert hub.api.get("/api/printers/lab/state").json()["printer"]["control_mode"] == "offline"
    response = hub.command(action, params)
    assert hub.link.commands == []
    assert response.status_code == 503, response.text
    assert "full status report" in response.json()["detail"]

    hub.link.report(full_report)
    assert hub.command(action, params).status_code == 200


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("pause", {}),
        ("stop", {}),
        ("ams_drying", {"ams_id": 32, "mode": 0}),
        ("set_temperature", {"target": "nozzle", "temp_c": 0}),
        ("set_temperature", {"target": "bed", "temp_c": 0}),
    ],
)
def test_stopping_things_never_waits_for_a_report(make_hub, action, params):
    hub = make_hub(DELTA)
    assert hub.command(action, params).status_code == 200
    assert len(hub.link.commands) == 1


def test_cloud_mode_still_refuses_a_stop(make_hub, h3c_sample_payload):
    hub = make_hub({"command": "push_status", **h3c_sample_payload})
    assert hub.command("stop").status_code == 409
    assert hub.link.commands == []


def test_a_stop_is_not_held_back_by_the_mode_of_an_earlier_connection(make_hub, h3c_sample_payload):
    hub = make_hub({"command": "push_status", **h3c_sample_payload})
    hub.link.drop()
    assert hub.api.get("/api/printers/lab/state").json()["printer"]["control_mode"] == "offline"
    hub.wait_for_link(count=2)
    hub.link.report(DELTA)
    assert hub.command("home").status_code == 503
    assert hub.command("stop").status_code == 200
    assert len(hub.link.commands) == 1


def test_firmware_without_capability_bits_is_writable_after_a_full_report(make_hub, full_report):
    full_report.pop("fun")
    hub = make_hub(full_report)
    assert hub.command("home").status_code == 200


def test_reconnecting_forgets_the_old_state(make_hub, full_report):
    hub = make_hub(full_report)
    assert hub.command("home").status_code == 200
    hub.link.drop()
    assert hub.command("home").status_code == 503
    hub.wait_for_link(count=2)
    hub.link.report(DELTA)
    assert hub.command("home").status_code == 503
    assert hub.link.commands == []

    without_job = {k: v for k, v in full_report.items() if k != "subtask_name"}
    hub.link.report(without_job)
    assert hub.command("home").status_code == 200
    job = hub.api.get("/api/printers/lab/state").json()["printer"]["job"]
    assert job["current_file"] == full_report["gcode_file"]


def test_undelivered_command_is_not_logged_as_sent(make_hub, full_report):
    hub = make_hub(full_report)
    hub.link.delivers = False
    assert hub.command("home").status_code == 503
    entries = hub.api.get("/api/printers/lab/audit").json()["entries"]
    assert [e["status"] for e in entries] == ["error_offline"]


def test_files_are_not_deleted_while_the_state_is_unknown(make_hub, full_report, ftps_calls):
    hub = make_hub(DELTA)
    assert hub.api.delete("/api/printers/lab/files", params={"path": "/a.3mf"}).status_code == 503
    assert ftps_calls == []
    hub.link.report(full_report)
    assert hub.api.delete("/api/printers/lab/files", params={"path": "/a.3mf"}).status_code == 200
    assert ftps_calls == ["delete"]


# --- CLI talking to the printer without the hub ---


@pytest.fixture
def direct_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from conftest import FakePrinterLink

    monkeypatch.setattr(storage_mod, "DB_PATH", tmp_path / "cli.db")
    monkeypatch.setattr(cli_client, "PARTIAL_REPORT_GRACE_S", 0.1)
    links: list[FakePrinterLink] = []

    def _run(answers: list[dict[str, Any]], *args: str, delivers: bool = True):
        def new_link(*_a: Any, **_k: Any) -> FakePrinterLink:
            link = FakePrinterLink()
            link.answers, link.delivers = answers, delivers
            links.append(link)
            return link

        links.clear()
        monkeypatch.setattr(cli_client.mqtt, "Client", new_link)
        result = CliRunner().invoke(cli_app, [*CREDS, "--timeout", "1", *args, "--json"])
        return result, [c for link in links for c in link.commands]

    return _run


def test_cli_waits_for_the_full_report_before_judging(direct_cli, full_report):
    tray = full_report["ams"]["ams"][0]["tray"][5]
    tray.update({"tray_type": "PLA", "tray_sub_brands": "PLA Basic"})
    result, sent = direct_cli([DELTA, full_report], "ams", "dry", "--temp", "65", "--ams-id", "32")
    assert result.exit_code == 3, result.output
    assert sent == []


@pytest.mark.parametrize("args", [("motion", "home"), ("files", "delete", "a.3mf")])
def test_cli_refuses_writes_without_a_full_report(direct_cli, ftps_calls, args):
    result, sent = direct_cli([DELTA], *args)
    assert result.exit_code == 1, result.output
    assert "full status report" in json.loads(result.stdout)["error"]
    assert sent == [] and ftps_calls == []


def test_cli_does_not_upload_without_a_full_report(direct_cli, ftps_calls, tmp_path):
    model = tmp_path / "part.3mf"
    with zipfile.ZipFile(model, "w") as zf:
        zf.writestr("Metadata/plate_1.gcode", "G28\n")
    for args in (("print", "file", str(model), "--bed-clear"), ("files", "upload", str(model))):
        result, sent = direct_cli([DELTA], *args)
        assert result.exit_code == 1, result.output
        assert sent == [] and ftps_calls == []


def test_cli_does_not_upload_over_a_running_job(direct_cli, full_report, ftps_calls, tmp_path):
    model = tmp_path / "part.3mf"
    with zipfile.ZipFile(model, "w") as zf:
        zf.writestr("Metadata/plate_1.gcode", "G28\n")
    running = {**full_report, "gcode_state": "RUNNING"}
    result, sent = direct_cli([running], "print", "file", str(model), "--ams-mapping", "28", "--bed-clear")
    assert result.exit_code == 3, result.output
    assert sent == [] and ftps_calls == []


def _black_part(folder: Path) -> Path:
    model = folder / "black.3mf"
    with zipfile.ZipFile(model, "w") as zf:
        zf.writestr("Metadata/plate_1.gcode", "G28\n")
        zf.writestr(
            "Metadata/slice_info.config",
            '<config><plate><metadata key="index" value="1"/><filament id="3" color="#000000" used_g="80"/></plate></config>',
        )
    return model


@pytest.mark.parametrize(("mapping", "reason"), [("28", "filament 3"), ("-1,-1,8", "28, 29")])
def test_cli_does_not_upload_with_a_wrong_slot(direct_cli, full_report, ftps_calls, tmp_path, mapping, reason):
    result, sent = direct_cli([full_report], "print", "file", str(_black_part(tmp_path)), "--ams-mapping", mapping, "--bed-clear")
    assert result.exit_code == 2, result.output
    assert reason in json.loads(result.stdout)["error"]
    assert sent == [] and ftps_calls == []


def test_cli_checks_the_slot_before_the_upload_when_it_uses_the_hub(monkeypatch, full_report, ftps_calls, tmp_path):
    record = {"id": "lab", "name": "Lab", "model": "H3C", "ip": "192.0.2.50"}
    store = storage_mod.HubStorage(db_path=tmp_path / "cli.db")
    client = cli_client.HubClient(mode="hub", hub_url="http://hub.invalid", storage=store)
    monkeypatch.setattr(client, "_use_hub", lambda: True)
    monkeypatch.setattr(client, "_resolve_local_creds_for_ftps", lambda _pid: ("192.0.2.50", "32X0TEST000001", "TESTCODE1", True))
    monkeypatch.setattr(client, "execute_command", lambda *_a, **_k: {"ok": True})
    monkeypatch.setattr(client, "resolve_printer_id", lambda _pid: "lab")
    monkeypatch.setattr(client, "get_status", lambda _pid: parse_printer_snapshot(record, full_report, connected=True))
    with pytest.raises(cli_client.CliValidationError, match="28, 29"):
        client.print_local_file("lab", _black_part(tmp_path), ams_mapping=[-1, -1, 8], bed_clear=True)
    assert ftps_calls == []


def test_cli_can_stop_and_read_without_a_full_report(direct_cli):
    result, sent = direct_cli([DELTA], "job", "stop")
    assert result.exit_code == 0, result.output
    assert sent[0]["print"]["command"] == "stop"
    result, _ = direct_cli([DELTA], "status")
    assert json.loads(result.stdout)["thermals"]["nozzle_c"] == 30.0


def test_cli_reports_an_undelivered_command(direct_cli, full_report):
    result, _ = direct_cli([full_report], "motion", "home", delivers=False)
    assert result.exit_code == 1, result.output


@pytest.mark.parametrize("complete", [False, True])
def test_connection_check_does_not_guess_the_mode(monkeypatch, h3c_sample_payload, complete):
    from conftest import FakePrinterLink

    link = FakePrinterLink()
    link.answers = [DELTA, {"command": "push_status", **h3c_sample_payload}] if complete else [DELTA]
    monkeypatch.setattr(discovery.mqtt, "Client", lambda *a, **k: link)
    result = discovery.test_mqtt_connection("192.0.2.50", "32X0TEST000001", "TESTCODE1", timeout=1.5)
    assert result["ok"] and result["control_mode"] == ("read_only_cloud" if complete else "offline")


def test_a_printer_that_is_not_connected_is_offline(full_report):
    record = {"id": "lab", "name": "Lab", "model": "H3C", "ip": "192.0.2.50"}
    assert parse_printer_snapshot(record, full_report, connected=False)["control_mode"] == "offline"
    assert parse_printer_snapshot(record, full_report, connected=True)["control_mode"] == "unlocked_lan_dev"
