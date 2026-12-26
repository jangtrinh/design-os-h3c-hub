"""Implicit FTPS (port 990) client for Bambu Lab printers with TLS session reuse."""
from __future__ import annotations

from contextlib import contextmanager
import ftplib
import os
from pathlib import Path
import posixpath
import re
import socket
import ssl
from typing import Any, Iterator

from backend.config import FTPS_PORT
from backend.protocol.printer_address import printer_address

_POSIX_LIST_RE = re.compile(
    r"^([d\-lcbps]\S*)\s+\d+\s+\S+\s+\S+\s+(\d+)\s+[A-Za-z]{3}\s+\d{1,2}\s+[\d:]+\s+(.+)$"
)
_ISO_LIST_RE = re.compile(
    r"^([d\-lcbps]\S*)\s+\d+\s+\S+\s+\S+\s+(\d+)\s+\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}(?::\d{2})?\s+(.+)$"
)


class ImplicitFTPS(ftplib.FTP_TLS):
    """Implicit FTPS over port 990 supporting TLS session resumption on data sockets."""

    def __init__(self, timeout: float = 15.0) -> None:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        super().__init__(context=ctx)
        self._timeout = timeout

    def connect(self, host: str = "", port: int = FTPS_PORT, timeout: float = 15.0, source_address: Any = None) -> str:
        self.host = host
        self.port = port
        self.timeout = timeout
        raw = socket.create_connection((host, port), timeout=timeout)
        self.sock = self.context.wrap_socket(raw, server_hostname=host)
        self.af = raw.family
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd: str, rest: Any = None) -> tuple[Any, Any]:
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.sock.context.wrap_socket(
                conn,
                server_hostname=self.host,
                session=self.sock.session,
            )
        return conn, size


@contextmanager
def _open_ftps(host: str, access_code: str, timeout: float = 15.0) -> Iterator[ImplicitFTPS]:
    """Open an authenticated ImplicitFTPS session on port 990 and close cleanly."""
    ftp = ImplicitFTPS(timeout=timeout)
    ftp.connect(printer_address(host), FTPS_PORT, timeout=timeout)
    try:
        ftp.login("bblp", access_code)
        ftp.prot_p()
        yield ftp
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass


def _parse_posix_list_line(line: str, parent_dir: str) -> dict[str, Any] | None:
    stripped = line.rstrip("\r\n")
    if not stripped.strip():
        return None
    m = _POSIX_LIST_RE.match(stripped) or _ISO_LIST_RE.match(stripped)
    if m:
        perms, size_str, raw_name = m.group(1), m.group(2), m.group(3)
    else:
        parts = stripped.split(None, 8)
        if len(parts) < 9 or not parts[0] or parts[0][0] not in "-dlcbps" or not parts[4].isdigit():
            return None
        perms, size_str, raw_name = parts[0], parts[4], parts[8]

    name = raw_name.strip()
    if perms.startswith("l") and " -> " in name:
        name = name.split(" -> ", 1)[0]
    if not name or name in {".", ".."}:
        return None

    return {
        "is_dir": perms.startswith("d"),
        "size": int(size_str),
        "name": name,
        "path": posixpath.join(parent_dir, name),
        "raw": stripped,
    }


def upload_file_ftps(
    host: str,
    access_code: str,
    local_path: Path,
    remote_path: str,
    timeout: float = 30.0,
) -> int:
    """Upload a .3mf file via FTPS port 990."""
    with _open_ftps(host, access_code, timeout=timeout) as ftp:
        with open(local_path, "rb") as fh:
            ftp.storbinary(f"STOR {remote_path}", fh)
        return local_path.stat().st_size


def list_files_ftps(
    host: str,
    access_code: str,
    remote_dir: str = "/",
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """List files and directories at `remote_dir` via FTPS port 990."""
    trimmed = (remote_dir or "/").strip().strip("/")
    clean_dir = f"/{trimmed}" if trimmed else "/"
    lines: list[str] = []
    with _open_ftps(host, access_code, timeout=timeout) as ftp:
        if clean_dir != "/":
            ftp.cwd(clean_dir)
        ftp.retrlines("LIST", lines.append)

    entries: list[dict[str, Any]] = []
    for line in lines:
        parsed = _parse_posix_list_line(line, clean_dir)
        if parsed is not None:
            entries.append(parsed)
    return entries


def download_file_ftps(
    host: str,
    access_code: str,
    remote_path: str,
    local_path: Path,
    timeout: float = 30.0,
) -> int:
    """Atomically download a remote file via FTPS port 990 using a .part staging file."""
    dest = Path(local_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest.with_suffix(dest.suffix + ".part")
    bytes_written = 0

    with _open_ftps(host, access_code, timeout=timeout) as ftp:
        try:
            with open(part_path, "wb") as fh:
                def _write_chunk(chunk: bytes) -> None:
                    nonlocal bytes_written
                    fh.write(chunk)
                    bytes_written += len(chunk)

                ftp.retrbinary(f"RETR {remote_path}", _write_chunk)
            os.replace(part_path, dest)
        except Exception:
            part_path.unlink(missing_ok=True)
            raise
    return bytes_written


def delete_file_ftps(
    host: str,
    access_code: str,
    remote_path: str,
    timeout: float = 15.0,
) -> bool:
    """Delete a file on the printer SD card via FTPS port 990."""
    with _open_ftps(host, access_code, timeout=timeout) as ftp:
        ftp.delete(remote_path)
    return True
