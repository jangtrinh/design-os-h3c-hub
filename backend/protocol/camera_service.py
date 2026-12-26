"""Camera streaming & snapshot service (RTSP LAN / TCP 6000 / Timelapse frame fallback)."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from pathlib import Path
import socket
import ssl
import struct
import subprocess
import time
from typing import Any, AsyncIterator
from urllib.parse import quote

from backend.config import MEDIA_CACHE_DIR, RTSPS_PORT, TCP6000_PORT, resolve_printer_credentials
from backend.protocol.media_tcp6000 import Tcp6000MediaClient
from backend.protocol.printer_address import printer_address


def _port_open(host: str, port: int, timeout: float = 0.8) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def capture_tcp6000_jpeg_frame(host: str, access_code: str, timeout: float = 4.0) -> bytes | None:
    """Capture one JPEG frame from TCP 6000 stream (A1 / A2L / P1 cameras)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    auth = struct.pack("<IIII", 0x40, 0x3000, 0, 0) + b"bblp".ljust(32, b"\x00") + access_code.encode().ljust(32, b"\x00")
    host = printer_address(host)
    with ctx.wrap_socket(socket.create_connection((host, TCP6000_PORT), timeout=timeout), server_hostname=host) as s:
        s.settimeout(timeout)
        s.sendall(auth)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hdr = s.recv(16)
            if len(hdr) < 16:
                return None
            payload_size, itrack, _flags, _resv = struct.unpack("<IIII", hdr)
            if payload_size > 8 and itrack == 0 and payload_size < 4_000_000:
                buf = bytearray()
                while len(buf) < payload_size:
                    chunk = s.recv(payload_size - len(buf))
                    if not chunk:
                        break
                    buf.extend(chunk)
                if len(buf) == payload_size and bytes(buf[:2]) == b"\xff\xd8":
                    return bytes(buf)
            elif payload_size > 0 and payload_size < 4_000_000:
                # Drain non-video frame payload
                rem = payload_size
                while rem > 0:
                    chunk = s.recv(min(rem, 65536))
                    if not chunk:
                        break
                    rem -= len(chunk)
    return None


def _rtsp_input(ip: str, code: str) -> tuple[list[str], bytes]:
    """Return ffmpeg's input arguments and the stdin that goes with them.

    Every local user can list process arguments, so the address with the access code travels on stdin.
    """
    host = quote(printer_address(ip), safe=":%")
    if ":" in host:
        host = f"[{host}]"
    url = f"rtsps://bblp:{quote(code, safe='')}@{host}:{RTSPS_PORT}/streaming/live/1"
    args = ["-protocol_whitelist", "pipe,rtsps,rtsp,rtp,tls,tcp,crypto", "-f", "concat", "-safe", "0", "-i", "pipe:0"]
    return args, f"ffconcat version 1.0\nfile '{url}'\noption rtsp_transport tcp\n".encode()


class CameraService:
    """Resolves camera availability, live MJPEG/RTSP streams, and timelapse-frame previews."""

    def get_status(self, printer_record: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, Any]:
        cam = snapshot.get("camera") or {}
        caps = snapshot.get("capabilities") or {}
        ip = printer_record["ip"]
        rtsp_flag = bool(cam.get("rtsp_enabled"))
        rtsp_port_open = _port_open(ip, RTSPS_PORT) if rtsp_flag else False

        if caps.get("camera") == "tcp6000_image":
            mode = "tcp6000_image"
            live_available = _port_open(ip, TCP6000_PORT)
        elif rtsp_flag and rtsp_port_open:
            mode = "rtsp"
            live_available = True
        else:
            mode = "cloud_locked"
            live_available = False

        return {
            "mode": mode,
            "live_available": live_available,
            "rtsp_enabled": rtsp_flag,
            "resolution": cam.get("resolution"),
            "timelapse_path": cam.get("timelapse_path"),
            "hint": (
                None
                if live_available
                else "H3C rtsp_url='disable' in Cloud Mode. Enable LAN-Only + Developer Mode for live RTSP stream, or fetch latest timelapse frame below."
            ),
        }

    def get_snapshot_jpeg(
        self,
        printer_record: dict[str, Any],
        snapshot: dict[str, Any],
        source: str = "auto",
    ) -> tuple[bytes, str]:
        sn, code = resolve_printer_credentials(printer_record)
        ip = printer_record["ip"]
        caps = snapshot.get("capabilities") or {}
        cam = snapshot.get("camera") or {}

        if source in ("auto", "rtsp") and cam.get("rtsp_enabled") and _port_open(ip, RTSPS_PORT):
            source_args, source_list = _rtsp_input(ip, code)
            cmd = ["ffmpeg", "-y", *source_args, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"]
            proc = subprocess.run(cmd, input=source_list, capture_output=True, timeout=10, check=False)
            if proc.returncode == 0 and proc.stdout.startswith(b"\xff\xd8"):
                return proc.stdout, "rtsp"

        if source in ("auto", "tcp6000") and caps.get("camera") == "tcp6000_image":
            frame = capture_tcp6000_jpeg_frame(ip, code)
            if frame:
                return frame, "tcp6000_image"

        # Cloud-mode fallback: extract last frame of latest cached/downloaded timelapse mp4
        if source in ("auto", "timelapse_frame"):
            tl_dir = MEDIA_CACHE_DIR / printer_record["id"] / "timelapse"
            tl_dir.mkdir(parents=True, exist_ok=True)
            mp4s = sorted(tl_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
            if not mp4s:
                with Tcp6000MediaClient(ip, sn, code, timeout=8.0) as client:
                    files = client.list_files("timelapse")
                    if files:
                        latest = files[0]
                        target = tl_dir / latest["name"]
                        client.download_file(latest["path"], target)
                        mp4s = [target]
            if mp4s:
                cmd = [
                    "ffmpeg", "-y", "-sseof", "-1", "-i", str(mp4s[0]),
                    "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1",
                ]
                proc = subprocess.run(cmd, capture_output=True, timeout=10, check=False)
                if proc.returncode == 0 and proc.stdout.startswith(b"\xff\xd8"):
                    return proc.stdout, f"timelapse_frame:{mp4s[0].name}"

        raise RuntimeError("No live camera stream or timelapse frame available")

    async def stream_rtsp_mjpeg(self, printer_record: dict[str, Any]) -> AsyncIterator[bytes]:
        _, code = resolve_printer_credentials(printer_record)
        source_args, source_list = _rtsp_input(printer_record["ip"], code)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", *source_args, "-f", "mpjpeg", "-q:v", "5", "-r", "8", "pipe:1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        assert proc.stdin is not None and proc.stdout is not None
        try:
            with suppress(OSError):  # ffmpeg may have exited already; the read below then ends the stream
                proc.stdin.write(source_list)
                await proc.stdin.drain()
            proc.stdin.close()
            while True:
                chunk = await proc.stdout.read(8192)
                if not chunk:
                    break
                yield chunk
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except asyncio.TimeoutError:
                    proc.kill()
