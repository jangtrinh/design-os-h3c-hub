from __future__ import annotations

from pathlib import Path

import pytest
from conftest import HUB_URL
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.config import STUDIO_ROOT
from backend.protocol.mqtt_manager import MqttManager, PrinterWorker
from backend.storage import HubStorage
from backend.studio_bridge import StudioBridge


def _make_test_client(tmp_path: Path, h3c_sample_payload: dict) -> TestClient:
    store = HubStorage(db_path=tmp_path / "hub.db")
    store.upsert_printer({
        "id": "h3c-main",
        "name": "Bambu Lab H3C",
        "model": "H3C",
        "ip": "192.168.1.50",
        "serial": "32XC0000000001",
        "cred_source": "custom",
        "access_code": "TOPSECRET",
        "enabled": True,
    })
    store.set_manual_spool("h3c-main", "32", 3, remain_g=379, color_hex="#FFFFFF", material="PETG Basic")
    mgr = MqttManager(store)
    worker = PrinterWorker(mgr, store.get_printer("h3c-main", include_secrets=True))
    worker.serial = "32XC0000000001"
    worker.access_code = "TOPSECRET"
    worker.connected = True
    worker.raw_print = dict(h3c_sample_payload)
    mgr.workers["h3c-main"] = worker
    app = create_app(storage=store, mqtt_manager=mgr, studio_bridge=StudioBridge(), enable_mqtt_startup=False)
    return TestClient(app, base_url=HUB_URL)


def test_api_state_cloud_guard_and_dry_run(tmp_path, h3c_sample_payload):
    with _make_test_client(tmp_path, h3c_sample_payload) as client:
        r = client.get("/api/printers/h3c-main/state")
        assert r.status_code == 200
        body = r.text
        assert "TOPSECRET" not in body
        assert "32XC0000000001" not in body
        assert r.json()["printer"]["control_mode"] == "read_only_cloud"

        # Unsigned command must return 409 Conflict in Cloud mode
        c409 = client.post("/api/printers/h3c-main/command", json={"action": "chamber_light", "params": {"on": True}})
        assert c409.status_code == 409
        assert c409.json()["error"] == "read_only_cloud"

        # Dry run must succeed with exact payload
        c200 = client.post(
            "/api/printers/h3c-main/command",
            json={"action": "chamber_light", "params": {"on": True}, "dry_run": True},
        )
        assert c200.status_code == 200
        assert c200.json()["dry_run"] is True
        assert c200.json()["payloads"][0]["system"]["led_mode"] == "on"


@pytest.mark.skipif(
    not (STUDIO_ROOT / "CATALOG.json").is_file(),
    reason="needs the optional print-studio repo, see BAMBU_STUDIO_REPO",
)
def test_api_studio_bridge_real_repo(tmp_path, h3c_sample_payload):
    with _make_test_client(tmp_path, h3c_sample_payload) as client:
        cat = client.get("/api/studio/catalog")
        assert cat.status_code == 200
        assert cat.json()["product_count"] >= 1

        log = client.get("/api/studio/print-log")
        assert log.status_code == 200
        assert len(log.json()["rows"]) >= 2

        opened = client.get("/api/studio/plates?product=nodestack-service-pack-v19").json()
        assert opened["selected_variant"]["is_sliced"] is True and len(opened["plates"]) == 12
        assert all(len(p["ams_mapping"]) == 3 for p in opened["plates"] if p["ams_mapping"])

        variant = "nodestack-service-pack-v19-xl-petg-h3c-black-drawers"
        plates = client.get(f"/api/studio/plates?product=nodestack-service-pack-v19&variant={variant}")
        assert plates.status_code == 200
        pdata = plates.json()
        assert len(pdata["plates"]) == 12
        # Check P6 in black-drawers variant matches Black slot 2 (739g)
        p6 = next(p for p in pdata["plates"] if p["plate_index"] == 6)
        assert p6["colors"][0]["color"] == "#000000"
        assert p6["readiness"]["status"] == "ready"
        assert p6["readiness"]["matches"][0]["best_slot"] == 2
        assert p6["ams_mapping"] == [-1, -1, 29]

        thumb = client.get(p6["thumb_url"])
        assert thumb.status_code == 200
        assert thumb.headers["content-type"] == "image/png"

        cover = client.get("/api/printers/h3c-main/job-cover")
        assert cover.status_code == 200
        assert cover.headers["content-type"] == "image/png"
        assert cover.content.startswith(b"\x89PNG")
