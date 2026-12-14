"""Implicit FTPS (port 990) client for Bambu Lab printers with TLS session reuse."""
from __future__ import annotations

import ftplib
from pathlib import Path
import socket
import ssl
from typing import Any

from backend.config import FTPS_PORT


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


def upload_file_ftps(
    host: str,
    access_code: str,
    local_path: Path,
    remote_path: str,
    timeout: float = 30.0,
) -> int:
    """Upload a .3mf file via FTPS port 990."""
    ftp = ImplicitFTPS(timeout=timeout)
    ftp.connect(host, FTPS_PORT, timeout=timeout)
    try:
        ftp.login("bblp", access_code)
        ftp.prot_p()
        with open(local_path, "rb") as fh:
            ftp.storbinary(f"STOR {remote_path}", fh)
        return local_path.stat().st_size
    finally:
        try:
            ftp.quit()
        except Exception:
            pass
