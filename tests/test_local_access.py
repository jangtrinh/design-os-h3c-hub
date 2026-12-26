"""Who may talk to the hub: pages it served itself, and local tools."""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

from backend import app as app_mod

HUB = "127.0.0.1:4109"


@pytest.fixture
def spa(tmp_path, monkeypatch):
    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("INDEX")
    (dist / "favicon.svg").write_text("ICON")
    (tmp_path / "frontend" / "dist-notes.txt").write_text("OUTSIDE")
    (tmp_path / "outside.txt").write_text("OUTSIDE")
    monkeypatch.setattr(app_mod, "FRONTEND_DIST_DIR", dist)
    return tmp_path


def test_pages_and_static_files_are_served(spa, make_hub, full_report):
    hub = make_hub(full_report)
    assert hub.api.get("/").text == "INDEX"
    assert hub.api.get("/favicon.svg").text == "ICON"
    assert hub.api.get("/printers/lab").text == "INDEX"
    assert hub.api.get("/api/nope").status_code == 404


def test_static_files_stay_inside_the_build_folder(spa, make_hub, full_report):
    hub = make_hub(full_report)
    for path in (
        "/%2e%2e/%2e%2e/outside.txt",
        "/%2e%2e%2f%2e%2e%2foutside.txt",
        "/%2e%2e/dist-notes.txt",
        "/%2F" + str(spa / "outside.txt").lstrip("/"),
        "/a%00b",
    ):
        response = hub.api.get(path)
        assert "OUTSIDE" not in response.text, path
        assert response.status_code in {200, 404}, path


def test_a_link_out_of_the_build_folder_is_not_followed(spa, make_hub, full_report):
    (spa / "frontend" / "dist" / "link.txt").symlink_to(spa / "outside.txt")
    hub = make_hub(full_report)
    assert "OUTSIDE" not in hub.api.get("/link.txt").text


@pytest.mark.parametrize(
    "host", [HUB, "localhost:4109", "LOCALHOST:4109", "hub.localhost:4109", "[::1]:4109", "192.168.1.20:4109", "127.0.0.1"]
)
def test_local_names_and_addresses_are_accepted(make_hub, full_report, host):
    hub = make_hub(full_report)
    headers = {"host": host, "origin": f"http://{host}"}
    assert hub.api.get("/api/printers", headers={"host": host}).status_code == 200
    assert hub.api.post("/api/printers/lab/refresh", headers=headers).status_code == 200
    with hub.api.websocket_connect(f"ws://{host}/ws", headers=headers) as ws:
        assert ws.receive_json()["type"] == "initial_state"


@pytest.mark.parametrize("host", ["other.example:4109", "localhost.example", "127.0.0.1.example:4109", ""])
def test_other_host_names_are_refused(make_hub, full_report, host):
    hub = make_hub(full_report)
    assert hub.api.get("/api/printers", headers={"host": host}).status_code == 403
    with pytest.raises(WebSocketDisconnect), hub.api.websocket_connect("/ws", headers={"host": host}):
        pass


@pytest.mark.parametrize(
    "origin", ["https://other.example", "http://localhost:3000", "http://127.0.0.1:4110", "null", "http://127.0.0.1"]
)
def test_other_origins_are_refused(make_hub, full_report, origin):
    hub = make_hub(full_report)
    headers = {"host": HUB, "origin": origin}
    assert hub.api.post("/api/printers/lab/refresh", headers=headers).status_code == 403
    response = hub.api.post("/api/printers/lab/command", headers=headers, json={"action": "home"})
    assert response.status_code == 403
    assert hub.link.commands == []
    with pytest.raises(WebSocketDisconnect), hub.api.websocket_connect("/ws", headers=headers):
        pass


def test_extra_host_names_can_be_allowed(make_hub, full_report, monkeypatch):
    monkeypatch.setenv("BAMBU_HUB_ALLOWED_HOSTS", "studio-mac.local, hub.home.arpa")
    hub = make_hub(full_report)
    assert hub.api.get("/api/health", headers={"host": "Studio-Mac.local:4109"}).status_code == 200
    assert hub.api.get("/api/health", headers={"host": "hub.home.arpa"}).status_code == 200
    assert hub.api.get("/api/health", headers={"host": "other.home.arpa"}).status_code == 403
