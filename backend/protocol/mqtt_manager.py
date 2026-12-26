"""Persistent TLS 8883 MQTT manager, WebSocket broadcaster, and command gatekeeper."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
import logging
import ssl
import threading
import time
from typing import Any

import paho.mqtt.client as mqtt

from backend.config import MQTT_PORT, resolve_printer_credentials
from backend.protocol.commands import SafetyInterlockError, build_command_payloads, check_send_allowed
from backend.protocol.hms_decoder import HMSDecoder
from backend.protocol.parser import (
    CONTROL_MODE_FIELDS,
    deep_merge_print_state,
    is_full_report,
    parse_printer_snapshot,
)
from backend.protocol.printer_address import PublicAddressError, printer_address
from backend.storage import HubStorage

logger = logging.getLogger(__name__)


class CommandBlockedError(RuntimeError):
    """Raised when command cannot execute in current control mode."""

    def __init__(self, code: str, message: str, payloads: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.code = code
        self.payloads = payloads


def confirm_published(info: mqtt.MQTTMessageInfo, timeout: float = 5.0) -> None:
    """Raise unless the message really left; wait_for_publish returns silently when it times out."""
    try:
        info.wait_for_publish(timeout=timeout)
        delivered = info.is_published()
    except (RuntimeError, ValueError) as exc:
        raise ConnectionError(f"The command was not delivered to the printer: {exc}") from exc
    if not delivered:
        raise ConnectionError("The command was not delivered to the printer within the time limit.")


class PrinterWorker:
    """Single printer MQTT connection running on paho-mqtt's network thread."""

    def __init__(self, manager: "MqttManager", record: dict[str, Any]) -> None:
        self.manager = manager
        self.record = record
        self.printer_id = record["id"]
        self.serial = ""
        self.access_code = ""
        self.connected = False
        self.state_complete = False  # a full report has arrived on the current connection
        self.last_seen_iso: str | None = None
        self.raw_print: dict[str, Any] = {}
        self.last_snapshot: dict[str, Any] | None = None
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._client: mqtt.Client | None = None
        self._last_sample_ts = 0.0
        self._last_broadcast_ts = 0.0
        self._thread: threading.Thread | None = None

    def _set_link(self, up: bool) -> None:
        with self._lock:
            self.connected = up
            self.state_complete = False
            # Someone may switch cloud mode on or off while the link is down.
            self.raw_print = {k: v for k, v in self.raw_print.items() if k not in CONTROL_MODE_FIELDS}

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name=f"mqtt-{self.printer_id}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._client is not None:
            try:
                self._client.disconnect()
                self._client.loop_stop()
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _run_loop(self) -> None:
        backoff = 2.0
        while not self._stop_event.is_set():
            try:
                rec = self.manager.storage.get_printer(self.printer_id, include_secrets=True)
                if not rec or not rec.get("enabled"):
                    break
                self.record = rec
                self.serial, self.access_code = resolve_printer_credentials(rec)
                self._connect_and_loop()
                backoff = 2.0
            except Exception as exc:
                if isinstance(exc, PublicAddressError) and backoff == 2.0:
                    logger.warning("Printer '%s' stays offline: %s", self.printer_id, exc)
                self._set_link(False)
                self._emit_snapshot(force=True)
                if self._stop_event.wait(backoff):
                    break
                backoff = min(30.0, backoff * 1.6)

    def _connect_and_loop(self) -> None:
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"bambu-hub-{self.printer_id}",
            protocol=mqtt.MQTTv311,
        )
        self._client = client
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        client.tls_set_context(ctx)
        client.username_pw_set("bblp", self.access_code)

        def on_connect(cli: mqtt.Client, _ud: Any, _flags: Any, rc: Any, _props: Any = None) -> None:
            if str(rc) in {"0", "Success"}:
                self._set_link(True)
                cli.subscribe(f"device/{self.serial}/report", qos=0)
                cli.publish(
                    f"device/{self.serial}/request",
                    json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}),
                )

        def on_disconnect(_cli: mqtt.Client, _ud: Any, _flags: Any, _rc: Any, _props: Any = None) -> None:
            self._set_link(False)
            self._emit_snapshot(force=True)

        def on_message(_cli: mqtt.Client, _ud: Any, msg: mqtt.MQTTMessage) -> None:
            try:
                data = json.loads(msg.payload.decode("utf-8", errors="replace"))
            except json.JSONDecodeError:
                return
            if not isinstance(data, dict) or not isinstance(data.get("print"), dict):
                return
            with self._lock:
                first_full = not self.state_complete and is_full_report(data["print"])
                # The first full report replaces whatever was remembered from an earlier connection.
                self.raw_print = deep_merge_print_state({} if first_full else self.raw_print, data["print"])
                self.state_complete = self.state_complete or first_full
                self.last_seen_iso = datetime.now(timezone.utc).isoformat()
                self.connected = True
            self._emit_snapshot(force=first_full)

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        client.connect(printer_address(self.record["ip"]), MQTT_PORT, keepalive=30)
        client.loop_start()

        next_pushall = time.monotonic() + 60.0
        try:
            while not self._stop_event.wait(1.0):
                if not client.is_connected():
                    break
                if time.monotonic() >= next_pushall:
                    self.request_pushall()
                    next_pushall = time.monotonic() + 60.0
        finally:
            try:
                client.loop_stop()
                client.disconnect()
            except Exception:
                pass
            self._set_link(False)

    def request_pushall(self) -> None:
        if self._client and self._client.is_connected() and self.serial:
            self._client.publish(
                f"device/{self.serial}/request",
                json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}),
            )

    def publish_payloads(self, payloads: list[dict[str, Any]]) -> None:
        if not self._client or not self._client.is_connected() or not self.serial:
            raise ConnectionError(f"Printer '{self.printer_id}' MQTT is offline")
        topic = f"device/{self.serial}/request"
        for payload in payloads:
            info = self._client.publish(topic, json.dumps(payload), qos=0)
            confirm_published(info)

    def build_snapshot(self) -> dict[str, Any]:
        with self._lock:
            overrides = self.manager.storage.get_manual_spools(self.printer_id)
            rec = {**self.record, "serial": self.serial}
            snap = parse_printer_snapshot(
                rec,
                self.raw_print or None,
                manual_overrides=overrides,
                hms_decoder=self.manager.hms_decoder,
                connected=self.connected,
                last_seen_iso=self.last_seen_iso,
                access_code=self.access_code,
                state_complete=self.state_complete,
            )
            self.last_snapshot = snap
            return snap

    def _emit_snapshot(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (now - self._last_broadcast_ts) < 0.5:
            return
        snap = self.build_snapshot()
        self._last_broadcast_ts = now
        if self.raw_print and (now - self._last_sample_ts) >= 30.0:
            self._last_sample_ts = now
            self.manager.storage.record_sample(self.printer_id, snap)
        self.manager.broadcast_snapshot(snap)


class MqttManager:
    """Manages multi-printer workers, WebSocket subscribers, and safe command dispatch."""

    def __init__(self, storage: HubStorage, hms_decoder: HMSDecoder | None = None) -> None:
        self.storage = storage
        self.hms_decoder = hms_decoder or HMSDecoder()
        self.workers: dict[str, PrinterWorker] = {}
        self._ws_clients: set[Any] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.RLock()

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def start_all(self) -> None:
        self.storage.seed_defaults()
        for rec in self.storage.list_printers(include_secrets=True):
            if rec.get("enabled"):
                self.start_printer(rec)

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self.workers.values())
            self.workers.clear()
        for w in workers:
            w.stop()

    def start_printer(self, rec: dict[str, Any]) -> None:
        pid = rec["id"]
        with self._lock:
            old = self.workers.pop(pid, None)
            if old:
                old.stop()
            w = PrinterWorker(self, rec)
            self.workers[pid] = w
            w.start()

    def remove_printer(self, printer_id: str) -> None:
        with self._lock:
            w = self.workers.pop(printer_id, None)
        if w:
            w.stop()

    def get_snapshot(self, printer_id: str) -> dict[str, Any] | None:
        w = self.workers.get(printer_id)
        if w is not None:
            return w.build_snapshot()
        rec = self.storage.get_printer(printer_id, include_secrets=False)
        if rec is None:
            return None
        return parse_printer_snapshot(rec, None, hms_decoder=self.hms_decoder)

    def get_all_snapshots(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for rec in self.storage.list_printers(include_secrets=False):
            snap = self.get_snapshot(rec["id"])
            if snap:
                out.append(snap)
        return out

    def refresh_printer(self, printer_id: str) -> dict[str, Any] | None:
        w = self.workers.get(printer_id)
        if w:
            w.request_pushall()
            return w.build_snapshot()
        return self.get_snapshot(printer_id)

    def add_ws(self, ws: Any) -> None:
        self._ws_clients.add(ws)

    def remove_ws(self, ws: Any) -> None:
        self._ws_clients.discard(ws)

    def broadcast_snapshot(self, snap: dict[str, Any]) -> None:
        if not self._loop or not self._ws_clients:
            return
        msg = json.dumps({"type": "printer_state", "printer": snap})
        for ws in list(self._ws_clients):
            asyncio.run_coroutine_threadsafe(self._send_ws(ws, msg), self._loop)

    async def _send_ws(self, ws: Any, msg: str) -> None:
        try:
            await ws.send_text(msg)
        except Exception:
            self._ws_clients.discard(ws)

    def execute_command(
        self,
        printer_id: str,
        action: str,
        params: dict[str, Any] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        params = params or {}
        snap, payloads = self._build(printer_id, action, params)
        control_mode = snap.get("control_mode", "offline")
        if dry_run:
            entry = self.storage.log_audit(
                printer_id, action, params, payloads, "dry_run", f"control_mode={control_mode}"
            )
            return {
                "ok": True,
                "dry_run": True,
                "control_mode": control_mode,
                "payloads": payloads,
                "audit": entry,
            }

        worker = self._authorize(printer_id, action, params, payloads, snap)
        try:
            worker.publish_payloads(payloads)
        except ConnectionError as exc:
            self.storage.log_audit(printer_id, action, params, payloads, "error_offline", str(exc))
            raise
        entry = self.storage.log_audit(printer_id, action, params, payloads, "sent", "Published to MQTT")
        return {
            "ok": True,
            "dry_run": False,
            "control_mode": control_mode,
            "payloads": payloads,
            "audit": entry,
        }

    def ensure_can_send(self, printer_id: str, action: str, params: dict[str, Any]) -> None:
        """Run every check of a real send without sending, for callers that transfer a file first."""
        snap, payloads = self._build(printer_id, action, params)
        self._authorize(printer_id, action, params, payloads, snap)

    def _build(
        self, printer_id: str, action: str, params: dict[str, Any]
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        snap = self.get_snapshot(printer_id)
        if snap is None:
            raise KeyError(f"Unknown printer: {printer_id}")
        try:
            return snap, build_command_payloads(action, params, snapshot=snap)
        except SafetyInterlockError as exc:
            self.storage.log_audit(printer_id, action, params, [], "blocked_safety", str(exc))
            raise

    def _authorize(
        self,
        printer_id: str,
        action: str,
        params: dict[str, Any],
        payloads: list[dict[str, Any]],
        snap: dict[str, Any],
    ) -> PrinterWorker:
        if snap.get("control_mode") == "read_only_cloud":
            msg = (
                "Printer is currently in Cloud Mode (MQTT_SIGNATURE_REQUIRED=1). "
                "Local unsigned MQTT write commands are rejected by Bambu firmware. "
                "Enable LAN-Only + Developer Mode on the H3C touchscreen to unlock 2-way control."
            )
            self.storage.log_audit(printer_id, action, params, payloads, "blocked_cloud_mode", msg)
            raise CommandBlockedError("read_only_cloud", msg, payloads)

        w = self.workers.get(printer_id)
        try:
            if w is None or not w.connected:
                raise ConnectionError(f"Printer '{printer_id}' is not connected over MQTT.")
            check_send_allowed(action, params, snap)
        except SafetyInterlockError as exc:
            self.storage.log_audit(printer_id, action, params, payloads, "blocked_safety", str(exc))
            raise
        except ConnectionError as exc:
            self.storage.log_audit(printer_id, action, params, payloads, "error_offline", str(exc))
            raise
        return w
