"""ffmpeg gets the camera address on its standard input, not on the command line that other users can list."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.protocol import camera_service

CODE = "A'b/C@1"
ENCODED = "A%27b%2FC%401"
RECORD = {"id": "lab", "ip": "192.0.2.50", "serial": "32X0TEST000001", "cred_source": "custom", "custom_access_code": CODE}
RTSP_ON = {"camera": {"rtsp_enabled": True}, "capabilities": {}}


@pytest.fixture
def ffmpeg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Put a stand-in ffmpeg first on PATH that notes what it was given and prints the start of a JPEG."""
    script = tmp_path / "ffmpeg"
    script.write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$@\" > '{tmp_path}/args'\ncat > '{tmp_path}/stdin'\nprintf '\\377\\330frame'\n"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(camera_service, "_port_open", lambda *_a, **_k: True)
    return tmp_path


def _snapshot() -> bytes:
    return camera_service.CameraService().get_snapshot_jpeg(RECORD, RTSP_ON, source="rtsp")[0]


def _stream() -> bytes:
    async def read_all() -> bytes:
        return b"".join([chunk async for chunk in camera_service.CameraService().stream_rtsp_mjpeg(RECORD)])

    return asyncio.run(asyncio.wait_for(read_all(), 10))


@pytest.mark.parametrize("capture", [_snapshot, _stream])
def test_the_access_code_is_not_an_argument(ffmpeg, capture):
    assert capture() == b"\xff\xd8frame"
    arguments = (ffmpeg / "args").read_text()
    assert CODE not in arguments and ENCODED not in arguments
    assert f"file 'rtsps://bblp:{ENCODED}@192.0.2.50:322/streaming/live/1'" in (ffmpeg / "stdin").read_text().splitlines()


@pytest.mark.parametrize("ip", ["fd00::50", "fe80::1%en0"])
def test_an_ipv6_address_is_bracketed(ffmpeg, monkeypatch, ip):
    monkeypatch.setitem(RECORD, "ip", ip)
    _snapshot()
    assert f"@[{ip}]:322/streaming/live/1'" in (ffmpeg / "stdin").read_text()


def test_an_allowed_host_name_stays_inside_the_quotes(ffmpeg, monkeypatch):
    monkeypatch.setenv("BAMBU_HUB_ALLOW_PUBLIC_IP", "1")
    monkeypatch.setitem(RECORD, "ip", "a'\nfile 'b")
    _snapshot()
    listed = [line for line in (ffmpeg / "stdin").read_text().splitlines() if line.startswith("file ")]
    assert len(listed) == 1 and listed[0].count("'") == 2
