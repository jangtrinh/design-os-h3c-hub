"""Limits the HTTP and WebSocket API to pages the hub served itself and to local tools."""
from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.config import HOST


def _hostname(netloc: str) -> str:
    try:
        return (urlsplit(f"//{netloc}").hostname or "").lower()
    except ValueError:
        return ""


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


class LocalAccessMiddleware:
    """Refuse requests whose Host or Origin shows that another web site is behind them.

    The hub has no login, so any page open in the same browser could otherwise read printer state or
    send commands. An IP address in Host is fine: only a name can be pointed at this machine by
    someone else. Extra names go in BAMBU_HUB_ALLOWED_HOSTS, separated by commas.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        extra = os.environ.get("BAMBU_HUB_ALLOWED_HOSTS", "").split(",")
        self.allowed = {name.strip().lower() for name in [HOST, *extra] if name.strip()}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        refusal = self._refusal(Headers(scope=scope)) if scope["type"] in {"http", "websocket"} else None
        if refusal is None:
            await self.app(scope, receive, send)
        elif scope["type"] == "http":
            await JSONResponse({"detail": refusal}, status_code=403)(scope, receive, send)
        else:
            await send({"type": "websocket.close", "code": 1008, "reason": "Refused"})

    def _refusal(self, headers: Headers) -> str | None:
        host = headers.get("host", "")
        name = _hostname(host)
        if not (name == "localhost" or name.endswith(".localhost") or _is_ip(name) or name in self.allowed):
            return f"Host name '{name}' is not allowed. Add it to BAMBU_HUB_ALLOWED_HOSTS to use it."
        origin = headers.get("origin")
        if origin is not None and origin.lower().partition("://")[2] != host.lower():
            return "Requests from another web origin are not allowed."
        return None
