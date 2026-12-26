"""The access code goes to printers on the local network unless the owner allows other addresses."""
from __future__ import annotations

import asyncio
import socket
from types import SimpleNamespace

import pytest

from backend import cli_client
from backend.protocol import camera_service, discovery, ftps_client, media_tcp6000, mqtt_manager
from backend.protocol.printer_address import PublicAddressError, printer_address

PUBLIC = "8.8.8.8"
SERIAL = "32X0TEST000001"
CODE = "TESTCODE1"
RECORD = {"id": "lab", "name": "Lab", "model": "H3C", "ip": PUBLIC, "serial": SERIAL,
          "cred_source": "custom", "access_code": CODE, "custom_access_code": CODE, "enabled": True}
RTSP_ON = {"camera": {"rtsp_enabled": True}, "capabilities": {}}


@pytest.fixture
def dialed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every address a client tries to reach, without opening a socket or starting ffmpeg."""
    seen: list[str] = []

    def no_socket(address, *_args, **_kwargs):
        seen.append(address[0])
        raise OSError("no network in tests")

    async def no_process(*args, **_kwargs):
        seen.append(str(args))
        raise OSError("no processes in tests")

    monkeypatch.delenv("BAMBU_HUB_ALLOW_PUBLIC_IP", raising=False)
    monkeypatch.setattr(socket, "create_connection", no_socket)
    monkeypatch.setattr(camera_service, "_port_open", lambda *_a, **_k: True)
    monkeypatch.setattr(camera_service.subprocess, "run", lambda *a, **_k: no_socket((str(a), 0)))
    monkeypatch.setattr(camera_service.asyncio, "create_subprocess_exec", no_process)
    return seen


def _resolves_to(monkeypatch: pytest.MonkeyPatch, *addresses: str) -> None:
    infos = [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in addresses]
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: infos)


@pytest.mark.parametrize(
    "ip",
    ["192.168.1.50", "10.0.0.7", "172.20.3.4", "127.0.0.1", "169.254.10.2", "100.101.102.103",
     "::1", "fe80::1", "fd12:3456::7", "::ffff:192.168.1.50"],
)
def test_local_addresses_are_used_as_given(monkeypatch, ip):
    monkeypatch.delenv("BAMBU_HUB_ALLOW_PUBLIC_IP", raising=False)
    assert printer_address(f" {ip} ") == ip


@pytest.mark.parametrize(
    "ip", [PUBLIC, "172.32.0.1", "224.0.0.1", "2001:4860:4860::8888", "::ffff:8.8.8.8", "2002:808:808::1", "64:ff9b::808:808"]
)
def test_other_addresses_need_the_owner_to_allow_them(monkeypatch, ip):
    monkeypatch.delenv("BAMBU_HUB_ALLOW_PUBLIC_IP", raising=False)
    with pytest.raises(PublicAddressError, match="BAMBU_HUB_ALLOW_PUBLIC_IP"):
        printer_address(ip)
    monkeypatch.setenv("BAMBU_HUB_ALLOW_PUBLIC_IP", "0")
    with pytest.raises(PublicAddressError):
        printer_address(ip)
    monkeypatch.setenv("BAMBU_HUB_ALLOW_PUBLIC_IP", "1")
    assert printer_address(ip) == ip


def test_a_name_is_replaced_by_the_address_that_was_checked(monkeypatch):
    monkeypatch.delenv("BAMBU_HUB_ALLOW_PUBLIC_IP", raising=False)
    _resolves_to(monkeypatch, "fd12:3456::7", "192.168.1.50")
    assert printer_address("printer.lan") == "192.168.1.50"
    _resolves_to(monkeypatch, "192.168.1.50", PUBLIC)
    with pytest.raises(PublicAddressError):
        printer_address("printer.lan")


def _worker_connect():
    worker = mqtt_manager.PrinterWorker(SimpleNamespace(storage=None), RECORD)
    worker.record, worker.serial, worker.access_code = RECORD, SERIAL, CODE
    worker._connect_and_loop()


async def _first_stream_chunk():
    async for _chunk in camera_service.CameraService().stream_rtsp_mjpeg(RECORD):
        break


CONNECTIONS = {
    "telemetry": _worker_connect,
    "file transfer": lambda: ftps_client.list_files_ftps(PUBLIC, CODE, "/"),
    "media": lambda: media_tcp6000.Tcp6000MediaClient(PUBLIC, SERIAL, CODE).connect(),
    "camera frame": lambda: camera_service.capture_tcp6000_jpeg_frame(PUBLIC, CODE),
    "camera snapshot": lambda: camera_service.CameraService().get_snapshot_jpeg(RECORD, RTSP_ON, source="rtsp"),
    "camera stream": lambda: asyncio.run(_first_stream_chunk()),
    "cli read": lambda: cli_client.fetch_direct_snapshot(PUBLIC, SERIAL, CODE, RECORD),
    "cli command": lambda: cli_client._publish_direct_mqtt(PUBLIC, SERIAL, CODE, [{}]),
}


@pytest.mark.parametrize("name", CONNECTIONS)
def test_no_connection_leaves_the_local_network(monkeypatch, dialed, name):
    with pytest.raises((OSError, cli_client.CliTransportError), match="local network"):
        CONNECTIONS[name]()
    assert dialed == []
    monkeypatch.setenv("BAMBU_HUB_ALLOW_PUBLIC_IP", "1")
    with pytest.raises((OSError, cli_client.CliTransportError)):
        CONNECTIONS[name]()
    assert len(dialed) == 1 and PUBLIC in dialed[0]


def test_the_connection_check_explains_the_refusal(dialed):
    result = discovery.test_mqtt_connection(PUBLIC, SERIAL, CODE)
    assert (result["ok"], result["status"]) == (False, "invalid_ip")
    assert "local network" in result["message"] and dialed == []


def test_hub_routes_refuse_a_public_address(make_hub, full_report, monkeypatch, dialed):
    hub = make_hub(full_report)
    new = {"id": "far", "name": "Far", "model": "H3C", "ip": PUBLIC, "serial": SERIAL, "access_code": CODE, "enabled": False}
    refused = hub.api.post("/api/printers", json=new)
    assert refused.status_code == 400 and "local network" in refused.json()["detail"]
    assert hub.store.get_printer("far") is None

    hub.store.upsert_printer(new)
    monkeypatch.setattr(camera_service.CameraService, "get_status", lambda *_a: {"mode": "rtsp", "live_available": True})
    for path in ("files", "media", "media/file?path=/a.mp4", "camera/stream"):
        response = hub.api.get(f"/api/printers/far/{path}")
        assert response.status_code == 502, (path, response.text)
        assert "local network" in response.json()["detail"] and CODE not in response.text
    assert dialed == []


def test_a_name_that_does_not_resolve_yet_can_be_saved(make_hub, full_report, monkeypatch):
    hub = make_hub(full_report)

    def unknown(*_args, **_kwargs):
        raise socket.gaierror("unknown name")

    monkeypatch.setattr(socket, "getaddrinfo", unknown)
    body = {"id": "later", "name": "Later", "ip": "printer.lan", "enabled": False}
    assert hub.api.post("/api/printers", json=body).status_code == 200


def test_direct_cli_refuses_to_save_a_public_address(tmp_path, monkeypatch):
    monkeypatch.delenv("BAMBU_HUB_ALLOW_PUBLIC_IP", raising=False)
    client = cli_client.HubClient(mode="direct")
    client._storage = SimpleNamespace(upsert_printer=lambda rec: pytest.fail("saved"))
    with pytest.raises(cli_client.CliValidationError, match="local network"):
        client.add_printer("Far", PUBLIC)
