"""Native Bambu Lab TCP 6000 media client (exact wire protocol from ha-bambulab)."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import socket
import ssl
import struct
import time
from typing import Any

from backend.config import TCP6000_PORT
from backend.protocol.printer_address import printer_address

MAGIC_LOGIN = 0x0101013F
MAGIC_CTRL = 0x0102013F
MTYPE_CTRL_SETUP = 12291
MTYPE_CTRL_JSON = 12289
RESULT_CONTINUE = 1
RESULT_OK = 0

INTERNAL_STORAGES = {"internal", "emmc"}
EXTERNAL_STORAGES = {"", "external", "udisk", "sdcard", "usb"}


class Tcp6000Error(RuntimeError):
    """Raised on TCP 6000 protocol or download failures."""


def _build_frame_header(payload_len: int, magic: int, seq: int) -> bytes:
    hdr = bytearray(16)
    struct.pack_into("<I", hdr, 0, payload_len)
    struct.pack_into("<I", hdr, 4, magic)
    struct.pack_into("<I", hdr, 8, seq)
    return bytes(hdr)


def _build_login_payload(username: str, access_code: str) -> bytes:
    user = username.encode("ascii", errors="replace")[:8].ljust(8, b"\0")
    code = access_code.encode("ascii", errors="replace")[:8].ljust(8, b"\0")
    return user + code


def _build_ctrl_setup_json(pid: str) -> bytes:
    payload = {
        "sequence": 0,
        "mtype": MTYPE_CTRL_SETUP,
        "req": {
            "t_av": 1,
            "mtype": MTYPE_CTRL_JSON,
            "peer_t": 3,
            "pid": pid,
            "ver": "02.03.00.00",
        },
    }
    return json.dumps(payload, separators=(",", ":")).encode("ascii")


def _wrap_ctrl_json(obj: dict[str, Any]) -> bytes:
    if "mtype" not in obj:
        obj = {"mtype": MTYPE_CTRL_JSON, **obj}
    return json.dumps(obj, separators=(",", ":")).encode("utf-8")


def _json_prefix_end(data: bytes) -> int | None:
    if not data.startswith(b"{"):
        return None
    depth = 0
    in_str = False
    escaped = False
    for idx, b in enumerate(data):
        if in_str:
            if escaped:
                escaped = False
            elif b == ord("\\"):
                escaped = True
            elif b == ord('"'):
                in_str = False
            continue
        if b == ord('"'):
            in_str = True
        elif b == ord("{"):
            depth += 1
        elif b == ord("}"):
            depth -= 1
            if depth == 0:
                return idx + 1
    return None


def _split_json_and_binary(data: bytes) -> tuple[dict[str, Any] | None, bytes]:
    json_end = _json_prefix_end(data)
    if json_end is None:
        return None, data
    try:
        payload = json.loads(data[:json_end].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None, data
    binary_start = json_end
    while binary_start < len(data) and data[binary_start] == 0 and binary_start - json_end < 4:
        binary_start += 1
    return payload, data[binary_start:]


def _parse_modified(item: dict[str, Any], filename: str) -> str | None:
    ts = item.get("mtime") or item.get("timestamp")
    if isinstance(ts, (int, float)) and ts > 0:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat()
    match = re.search(r"(\d{4})[-_](\d{2})[-_](\d{2})[ _-](\d{2})[-_](\d{2})[-_](\d{2})", filename)
    if match:
        try:
            y, m, d, hh, mm, ss = (int(v) for v in match.groups())
            return datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc).isoformat()
        except ValueError:
            pass
    return None


class Tcp6000MediaClient:
    """Short-lived TLS 6000 client for Bambu media listing & download."""

    def __init__(self, host: str, serial: str, access_code: str, timeout: float = 10.0) -> None:
        self.host = host
        self.serial = serial
        self.access_code = access_code
        self.timeout = timeout
        self._ssl: ssl.SSLSocket | None = None
        self._frame_seq = random.randint(1, 0x7FFFFFFF)
        self._cmd_seq = 1

    def __enter__(self) -> "Tcp6000MediaClient":
        self.connect()
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _next_frame_seq(self) -> int:
        seq = self._frame_seq
        self._frame_seq += 1
        return seq

    def _next_cmd_seq(self) -> int:
        seq = self._cmd_seq
        self._cmd_seq += 1
        return seq

    def connect(self) -> None:
        if self._ssl is not None:
            return
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        raw = socket.create_connection((printer_address(self.host), TCP6000_PORT), timeout=self.timeout)
        try:
            self._ssl = ctx.wrap_socket(raw, server_hostname=self.serial or self.host)
            self._ssl.settimeout(self.timeout)
            self._handshake()
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        if self._ssl is not None:
            try:
                self._ssl.close()
            except OSError:
                pass
            self._ssl = None

    def _send_frame(self, magic: int, payload: bytes) -> None:
        assert self._ssl is not None
        self._ssl.sendall(_build_frame_header(len(payload), magic, self._next_frame_seq()))
        if payload:
            self._ssl.sendall(payload)

    def _read_exact(self, n: int, timeout: float | None = None) -> bytes:
        assert self._ssl is not None
        prev = self._ssl.gettimeout()
        if timeout is not None:
            self._ssl.settimeout(timeout)
        try:
            buf = bytearray()
            while len(buf) < n:
                chunk = self._ssl.recv(n - len(buf))
                if not chunk:
                    raise Tcp6000Error("TCP 6000 stream closed")
                buf.extend(chunk)
            return bytes(buf)
        finally:
            if timeout is not None:
                self._ssl.settimeout(prev)

    def _read_frame(self, timeout: float | None = None) -> tuple[int, int, bytes]:
        hdr = self._read_exact(16, timeout)
        plen, magic, seq = struct.unpack_from("<III", hdr, 0)
        payload = self._read_exact(plen, timeout) if plen else b""
        return magic, seq, payload

    def _handshake(self) -> None:
        self._send_frame(MAGIC_LOGIN, _build_login_payload("bblp", self.access_code))
        try:
            self._read_frame(timeout=3.0)
        except Exception as exc:
            raise Tcp6000Error(f"TCP 6000 login failed: {exc}") from exc
        pid = f"{self._frame_seq & 0xFFFFFFFF:08x}"
        self._send_frame(MAGIC_CTRL, _build_ctrl_setup_json(pid))
        _magic, _seq, payload = self._read_frame(timeout=4.0)
        reply, _ = _split_json_and_binary(payload)
        if not reply or int(reply.get("result", -1)) != RESULT_OK:
            raise Tcp6000Error(f"TCP 6000 setup rejected: {reply}")

    def _request(self, cmdtype: int, req: dict[str, Any], timeout: float = 15.0) -> tuple[dict[str, Any], bytes]:
        seq = self._next_cmd_seq()
        self._send_frame(MAGIC_CTRL, _wrap_ctrl_json({"cmdtype": cmdtype, "sequence": seq, "req": req}))
        return self._read_reply(cmdtype, seq, timeout=timeout)

    def _read_reply(self, cmdtype: int, seq: int, timeout: float = 15.0) -> tuple[dict[str, Any], bytes]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rem = max(0.2, deadline - time.monotonic())
            _magic, _seq, payload = self._read_frame(timeout=rem)
            reply, binary = _split_json_and_binary(payload)
            if not reply:
                continue
            if int(reply.get("sequence", -1)) != seq:
                continue
            if int(reply.get("cmdtype", cmdtype)) != cmdtype:
                continue
            return reply, binary
        raise Tcp6000Error(f"Timed out waiting for cmdtype={cmdtype} seq={seq}")

    def media_ability(self) -> list[str]:
        reply, _ = self._request(7, {"peer": "studio", "api_version": 2}, timeout=8.0)
        if int(reply.get("result", -1)) != RESULT_OK:
            return []
        body = reply.get("reply")
        storages: list[str] = []
        if isinstance(body, list):
            storages = [str(s) for s in body]
        elif isinstance(body, dict):
            for container in (body, body.get("ability") if isinstance(body.get("ability"), dict) else {}):
                for key in ("upload_storage", "storage", "storage_list", "storages"):
                    val = container.get(key)
                    if isinstance(val, list):
                        storages = [str(s) for s in val]
                        break
                if storages:
                    break
        return storages

    def _storage_candidates(self, media_type: str) -> list[str]:
        ability = self.media_ability()
        cands: list[str] = []
        for s in ability:
            sl = s.lower()
            if sl in INTERNAL_STORAGES:
                cands.extend(["internal", "emmc"] if media_type != "model" else ["emmc", "internal"])
            elif sl in EXTERNAL_STORAGES:
                cands.extend(["udisk", "sdcard", "usb", "external", ""])
            else:
                cands.append(sl)
        cands.extend(
            ["emmc", "internal", "udisk", "sdcard", "external", ""]
            if media_type == "model"
            else ["internal", "emmc", "udisk", "sdcard", "external", ""]
        )
        seen: list[str] = []
        for c in cands:
            if c not in seen:
                seen.append(c)
        return seen

    def list_files(self, media_type: str = "timelapse") -> list[dict[str, Any]]:
        exts = {".mp4", ".avi"} if media_type == "timelapse" else {".3mf", ".gcode", ".gcode.3mf"}
        deduped: dict[tuple[str, int], dict[str, Any]] = {}
        for storage in self._storage_candidates(media_type):
            req: dict[str, Any] = {"type": media_type, "api_version": 2, "notify": "DETAIL"}
            if storage:
                req["storage"] = storage
            try:
                reply, _ = self._request(1, req, timeout=10.0)
            except Tcp6000Error:
                continue
            if int(reply.get("result", -1)) != RESULT_OK:
                continue
            raw_files = (reply.get("reply") or {}).get("file_lists") or []
            for item in raw_files:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name") or item.get("file") or item.get("filename") or "")
                path = str(item.get("path") or name)
                basename = name or path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                ext = os.path.splitext(basename)[1].lower()
                if exts and ext not in exts:
                    continue
                size = int(item.get("size") or 0)
                key = (path.replace("\\", "/").strip("/").lower(), size)
                if key not in deduped:
                    deduped[key] = {
                        "name": basename,
                        "path": path or basename,
                        "size": size,
                        "media_type": media_type,
                        "storage": str(item.get("storage") or storage or "internal"),
                        "source": "tcp6000",
                        "modified": _parse_modified(item, basename),
                    }
        items = list(deduped.values())
        items.sort(key=lambda x: x.get("modified") or "", reverse=True)
        return items

    def download_file(self, remote_path: str, local_path: Path) -> int:
        norm = remote_path.replace("\\", "/")
        basename = norm.rstrip("/").rsplit("/", 1)[-1]
        req = (
            {"path": norm, "offset": 0}
            if (norm.startswith("/") or norm.startswith("mem:") or "/" in norm)
            else {"file": basename, "offset": 0}
        )
        seq = self._next_cmd_seq()
        self._send_frame(MAGIC_CTRL, _wrap_ctrl_json({"cmdtype": 4, "sequence": seq, "req": req}))
        local_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = local_path.with_suffix(local_path.suffix + ".part")
        md5 = hashlib.md5()
        bytes_written = 0
        expected_total = 0
        expected_md5 = ""

        try:
            with open(tmp_path, "wb") as fh:
                while True:
                    reply, chunk = self._read_reply(4, seq, timeout=120.0)
                    body = reply.get("reply") or {}
                    if chunk and not body.get("mem_dl_param_size"):
                        fh.write(chunk)
                        md5.update(chunk)
                        bytes_written += len(chunk)
                    result = int(reply.get("result", -1))
                    if result == RESULT_CONTINUE:
                        continue
                    if result != RESULT_OK:
                        raise Tcp6000Error(f"TCP 6000 download failed for {remote_path}: result={result}")
                    expected_total = int(body.get("total") or bytes_written)
                    expected_md5 = str(body.get("file_md5") or "").lower()
                    break
                fh.flush()
            if expected_total and bytes_written != expected_total:
                raise Tcp6000Error(f"Size mismatch for {remote_path}: {bytes_written} != {expected_total}")
            if expected_md5 and md5.hexdigest().lower() != expected_md5:
                raise Tcp6000Error(f"MD5 mismatch for {remote_path}")
            tmp_path.replace(local_path)
            return bytes_written
        except Exception:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise
