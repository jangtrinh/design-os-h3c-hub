from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from conftest import HUB_URL
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import resolve_printer_credentials
from backend.protocol import discovery
from backend.protocol.mqtt_manager import MqttManager
from backend.storage import HubStorage
from backend.studio_bridge import StudioBridge


def _write_mock_slicer_conf(tmp_path: Path) -> Path:
    conf_path = tmp_path / "BambuStudio.conf"
    conf_path.write_text(
        json.dumps(
            {
                "access_code": {
                    "32X0TEST000001": "TESTCODE1",
                },
                "user_access_code": {
                    "00M0TEST000002": "TESTCODE2",
                },
                "models": {
                    "32X0TEST000001": "H3C",
                    "00M0TEST000002": "X1C",
                },
                "liveview": {
                    "32X0TEST000001": True,
                },
            }
        ),
        encoding="utf-8",
    )
    return conf_path


def test_fresh_db_startup_auto_seed_flag(tmp_path: Path, monkeypatch) -> None:
    conf_path = _write_mock_slicer_conf(tmp_path)
    monkeypatch.setenv("BAMBU_STUDIO_CONF", str(conf_path))
    monkeypatch.setenv("H3C_IP", "192.0.2.50")
    monkeypatch.setattr(MqttManager, "start_printer", lambda self, rec: None)
    monkeypatch.setattr(MqttManager, "stop_all", lambda self: None)

    # Default: BAMBU_HUB_AUTO_SEED unset -> fresh DB stays empty (0 printers)
    monkeypatch.delenv("BAMBU_HUB_AUTO_SEED", raising=False)
    empty_store = HubStorage(db_path=tmp_path / "fresh_empty.db")
    empty_app = create_app(
        storage=empty_store,
        studio_bridge=StudioBridge(studio_root=tmp_path / "no-studio"),
        enable_mqtt_startup=True,
    )
    with TestClient(empty_app, base_url=HUB_URL) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["printers_count"] == 0

        printers = client.get("/api/printers")
        assert printers.status_code == 200
        assert printers.json()["printers"] == []

    # Opt-in: BAMBU_HUB_AUTO_SEED=1 -> seeds h3c-main using mocked slicer conf + IP
    monkeypatch.setenv("BAMBU_HUB_AUTO_SEED", "1")
    seeded_store = HubStorage(db_path=tmp_path / "seeded.db")
    seeded_app = create_app(
        storage=seeded_store,
        studio_bridge=StudioBridge(studio_root=tmp_path / "no-studio"),
        enable_mqtt_startup=True,
    )
    with TestClient(seeded_app, base_url=HUB_URL) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["printers_count"] == 1

        printers = client.get("/api/printers")
        assert printers.status_code == 200
        plist = printers.json()["printers"]
        assert len(plist) == 1
        assert plist[0]["id"] == "h3c-main"
        assert plist[0]["serial_masked"] == "32X0***"
        assert "32X0TEST000001" not in printers.text
        assert "TESTCODE1" not in printers.text


def test_onboarding_discover_masks_secrets(tmp_path: Path, monkeypatch) -> None:
    conf_path = _write_mock_slicer_conf(tmp_path)
    monkeypatch.setenv("BAMBU_STUDIO_CONF", str(conf_path))
    monkeypatch.setattr(discovery, "discover_lan_ssdp", lambda timeout=1.0: [])
    monkeypatch.setattr(discovery, "discover_active_studio_ips", lambda: ["192.0.2.50"])

    store = HubStorage(db_path=tmp_path / "hub.db")
    app = create_app(
        storage=store,
        studio_bridge=StudioBridge(studio_root=tmp_path / "no-studio"),
        enable_mqtt_startup=False,
    )
    with TestClient(app, base_url=HUB_URL) as client:
        resp = client.get("/api/onboarding/discover")
        assert resp.status_code == 200
        body = resp.text
        for secret in ("32X0TEST000001", "00M0TEST000002", "TESTCODE1", "TESTCODE2"):
            assert secret not in body

        data = resp.json()
        assert data["active_studio_ips"] == ["192.0.2.50"]
        cands = data["candidates"]
        assert len(cands) == 2

        first, second = cands[0], cands[1]
        assert first["import_id"] == "studio:0"
        assert first["ip"] == "192.0.2.50"
        assert first["model"] == "H3C"
        assert first["has_access_code"] is True
        assert first["serial_masked"] == "32X0***"

        assert second["import_id"] == "studio:1"
        assert second["model"] == "X1C"
        assert second["has_access_code"] is True
        assert second["serial_masked"] == "00M0***"


def test_onboarding_test_connection_validation_and_mqtt_cases(
    tmp_path: Path, monkeypatch, h3c_sample_payload: dict[str, Any]
) -> None:
    conf_path = _write_mock_slicer_conf(tmp_path)
    monkeypatch.setenv("BAMBU_STUDIO_CONF", str(conf_path))

    store = HubStorage(db_path=tmp_path / "hub.db")
    app = create_app(
        storage=store,
        studio_bridge=StudioBridge(studio_root=tmp_path / "no-studio"),
        enable_mqtt_startup=False,
    )

    with TestClient(app, base_url=HUB_URL) as client:
        # 1. Invalid IP
        bad_ip = client.post(
            "/api/onboarding/test-connection",
            json={"ip": "not-an-ip", "serial": "32X0TEST000001", "access_code": "TESTCODE1"},
        )
        assert bad_ip.status_code == 200
        assert bad_ip.json()["ok"] is False
        assert bad_ip.json()["status"] == "invalid_ip"

        # 2. Missing credentials
        no_creds = client.post(
            "/api/onboarding/test-connection",
            json={"ip": "192.0.2.50"},
        )
        assert no_creds.status_code == 200
        assert no_creds.json()["ok"] is False
        assert no_creds.json()["status"] == "missing_credentials"

        # Mock paho.mqtt.client.Client and Event wait to avoid real sockets/timeouts
        scenario = {"mode": "connected"}

        class _ImmediateEvent:
            def __init__(self) -> None:
                self._flag = False

            def set(self) -> None:
                self._flag = True

            def is_set(self) -> bool:
                return self._flag

            def wait(self, timeout: float | None = None) -> bool:
                return self._flag

        class _FakeMsg:
            def __init__(self, payload: bytes) -> None:
                self.payload = payload

        class _FakeMqttClient:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                self.on_connect = None
                self.on_message = None

            def tls_set_context(self, _ctx: Any) -> None:
                pass

            def username_pw_set(self, _user: str, _pw: str) -> None:
                pass

            def subscribe(self, _topic: str, qos: int = 0) -> None:
                pass

            def publish(self, _topic: str, _payload: str) -> None:
                pass

            def connect(self, _ip: str, _port: int, keepalive: int = 10) -> None:
                if scenario["mode"] == "unreachable":
                    raise OSError("timed out")

            def loop_start(self) -> None:
                mode = scenario["mode"]
                if mode == "auth_failed" and self.on_connect:
                    self.on_connect(self, None, None, 5, None)
                elif mode == "serial_mismatch" and self.on_connect:
                    self.on_connect(self, None, None, 0, None)
                elif mode == "connected" and self.on_connect:
                    self.on_connect(self, None, None, 0, None)
                    if self.on_message:
                        payload = json.dumps({"print": h3c_sample_payload}).encode("utf-8")
                        self.on_message(self, None, _FakeMsg(payload))

            def disconnect(self) -> None:
                pass

            def loop_stop(self) -> None:
                pass

        monkeypatch.setattr(discovery.mqtt, "Client", _FakeMqttClient)
        monkeypatch.setattr(discovery.threading, "Event", _ImmediateEvent)

        # 3. auth_failed
        scenario["mode"] = "auth_failed"
        r_auth = client.post(
            "/api/onboarding/test-connection",
            json={"ip": "192.0.2.50", "import_id": "studio:0", "model": "H3C"},
        )
        assert r_auth.status_code == 200
        assert r_auth.json()["ok"] is False
        assert r_auth.json()["status"] == "auth_failed"
        assert "TESTCODE1" not in r_auth.text
        assert "32X0TEST000001" not in r_auth.text

        # 4. serial_mismatch
        scenario["mode"] = "serial_mismatch"
        r_sn = client.post(
            "/api/onboarding/test-connection",
            json={"ip": "192.0.2.50", "serial": "32X0TEST000001", "access_code": "TESTCODE1"},
        )
        assert r_sn.status_code == 200
        assert r_sn.json()["ok"] is False
        assert r_sn.json()["status"] == "serial_mismatch"

        # 5. unreachable
        scenario["mode"] = "unreachable"
        r_unreach = client.post(
            "/api/onboarding/test-connection",
            json={"ip": "192.0.2.50", "serial": "32X0TEST000001", "access_code": "TESTCODE1"},
        )
        assert r_unreach.status_code == 200
        assert r_unreach.json()["ok"] is False
        assert r_unreach.json()["status"] == "unreachable"

        # 6. connected (via import_id -> resolves credentials server-side)
        scenario["mode"] = "connected"
        r_ok = client.post(
            "/api/onboarding/test-connection",
            json={"ip": "192.0.2.50", "import_id": "studio:0", "model": "H3C"},
        )
        assert r_ok.status_code == 200
        ok_data = r_ok.json()
        assert ok_data["ok"] is True
        assert ok_data["status"] == "connected"
        assert ok_data["control_mode"] == "read_only_cloud"
        assert ok_data["gcode_state"] == "FINISH"
        assert ok_data["nozzle_c"] == 42.0
        assert ok_data["bed_c"] == 49.0
        assert "TESTCODE1" not in r_ok.text
        assert "32X0TEST000001" not in r_ok.text


def test_add_printer_with_import_id_and_auto_slug(tmp_path: Path, monkeypatch) -> None:
    conf_path = _write_mock_slicer_conf(tmp_path)
    monkeypatch.setenv("BAMBU_STUDIO_CONF", str(conf_path))
    monkeypatch.setattr(MqttManager, "start_printer", lambda self, rec: None)

    store = HubStorage(db_path=tmp_path / "hub.db")
    app = create_app(
        storage=store,
        studio_bridge=StudioBridge(studio_root=tmp_path / "no-studio"),
        enable_mqtt_startup=False,
    )

    with TestClient(app, base_url=HUB_URL) as client:
        resp = client.post(
            "/api/printers",
            json={
                "name": "Shop X1C",
                "model": "X1C",
                "ip": "192.0.2.55",
                "import_id": "studio:1",
            },
        )
        assert resp.status_code == 200
        assert "00M0TEST000002" not in resp.text
        assert "TESTCODE2" not in resp.text

        snap = resp.json()["printer"]
        assert snap["id"] == "shop-x1c"
        assert snap["model"] == "X1C"
        assert snap["ip"] == "192.0.2.55"
        assert snap["serial_masked"] == "00M0***"

        rec_with_secrets = store.get_printer("shop-x1c", include_secrets=True)
        assert rec_with_secrets is not None
        assert rec_with_secrets["cred_source"] == "bambu_studio_conf"
        sn, code = resolve_printer_credentials(rec_with_secrets)
        assert sn == "00M0TEST000002"
        assert code == "TESTCODE2"

        missing = client.post(
            "/api/printers",
            json={
                "name": "Missing Entry",
                "model": "H3C",
                "ip": "192.0.2.56",
                "import_id": "studio:99",
            },
        )
        assert missing.status_code == 404


def test_studio_endpoints_graceful_when_studio_root_missing(tmp_path: Path) -> None:
    store = HubStorage(db_path=tmp_path / "hub.db")
    app = create_app(
        storage=store,
        studio_bridge=StudioBridge(studio_root=tmp_path / "missing-studio-repo"),
        enable_mqtt_startup=False,
    )

    with TestClient(app, base_url=HUB_URL) as client:
        cat = client.get("/api/studio/catalog")
        assert cat.status_code == 200
        cat_data = cat.json()
        assert cat_data["studio_configured"] is False
        assert cat_data["products"] == []

        plates = client.get("/api/studio/plates")
        assert plates.status_code == 200
        plates_data = plates.json()
        assert plates_data["studio_configured"] is False
        assert plates_data["plates"] == []
        assert plates_data["variants"] == []
