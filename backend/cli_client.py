"""Transport client for Bambu Hub CLI supporting Hub REST API and standalone direct LAN mode."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import ftplib
import ipaddress
import json
import os
from pathlib import Path
import ssl
import threading
import time
from typing import Any

import httpx
import paho.mqtt.client as mqtt

from backend.config import (
    HOST,
    MQTT_PORT,
    PORT,
    infer_model_from_serial,
    list_slicer_conf_printers,
    read_bambu_studio_conf_credentials,
    resolve_printer_credentials,
    resolve_slicer_import,
    sanitize_value,
)
from backend.protocol.camera_service import CameraService
from backend.protocol.commands import (
    SUPPORTED_ACTIONS,
    SafetyInterlockError,
    build_command_payloads,
    check_send_allowed,
)
from backend.protocol.discovery import discover_printers, test_mqtt_connection
from backend.protocol.ftps_client import (
    delete_file_ftps,
    download_file_ftps,
    list_files_ftps,
    upload_file_ftps,
)
from backend.protocol.hms_decoder import HMSDecoder
from backend.protocol.media_tcp6000 import Tcp6000Error, Tcp6000MediaClient
from backend.protocol.mqtt_manager import confirm_published
from backend.protocol.parser import deep_merge_print_state, is_full_report, parse_printer_snapshot
from backend.protocol.printer_address import PublicAddressError, printer_address
from backend.storage import HubStorage
from backend.studio_bridge import require_slot_per_filament, require_sliced_plate


class CliTransportError(RuntimeError):
    """Network, MQTT, FTPS, TCP 6000, or HTTP transport error (exit code 1)."""


class CliValidationError(ValueError):
    """Invalid user input, missing printer, or ambiguous selection (exit code 2)."""


class CliSafetyError(ValueError):
    """Hardware safety interlock blocked the command (exit code 3)."""


class CliCloudBlockedError(RuntimeError):
    """Printer is in read-only Cloud Mode without LAN Developer Mode (exit code 4)."""


@dataclass
class DirectCredentials:
    """Ad-hoc printer credentials supplied directly via CLI flags."""

    ip: str
    serial: str = ""
    access_code: str = ""
    model: str = "H3C"
    printer_id: str = "adhoc"
    name: str = ""
    import_id: str = ""


def _validate_remote_path(raw_path: str, *, allow_root: bool) -> str:
    if "\x00" in raw_path or "\\" in raw_path:
        raise CliValidationError("Invalid remote path")
    parts = [seg for seg in raw_path.strip().split("/") if seg]
    if any(seg == ".." for seg in parts):
        raise CliValidationError("Invalid path: '..' traversal is not allowed")
    clean_parts = [seg for seg in parts if seg != "."]
    if not clean_parts:
        if allow_root:
            return "/"
        raise CliValidationError("Invalid remote file path")
    if not allow_root and parts[-1] == ".":
        raise CliValidationError("Invalid remote file path")
    return "/" + "/".join(clean_parts)


# How long a read waits for the full report once partial ones are arriving.
PARTIAL_REPORT_GRACE_S = 3.0


def _new_tls_mqtt_client(client_id: str, access_code: str) -> mqtt.Client:
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
        protocol=mqtt.MQTTv311,
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    client.tls_set_context(ctx)
    client.username_pw_set("bblp", access_code)
    return client


def _stop_mqtt_client(client: mqtt.Client) -> None:
    try:
        client.loop_stop()
    except Exception:
        pass
    try:
        client.disconnect()
    except Exception:
        pass


def fetch_direct_snapshot(
    ip: str,
    serial: str,
    access_code: str,
    record: dict[str, Any],
    timeout: float = 6.0,
    storage: HubStorage | None = None,
    manual_overrides: dict[tuple[str, int], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run a standalone one-shot TLS 8883 MQTT session to capture live printer state.

    Waits for the full report. If only partial ones arrive the snapshot is still returned for reading,
    marked "offline" so that writes are refused.
    """
    clean_ip = (ip or "").strip()
    clean_sn = (serial or "").strip()
    clean_code = (access_code or "").strip()
    if not clean_ip:
        raise CliValidationError("Printer IP address is required")
    if not clean_sn or not clean_code:
        raise CliValidationError("Printer serial and LAN access code are required")

    lock = threading.Lock()
    wake_evt = threading.Event()
    raw_print: dict[str, Any] = {}
    auth_error: str | None = None
    first_print_ts: float | None = None
    state_complete = False

    client = _new_tls_mqtt_client(f"bambu-hub-cli-{os.getpid()}", clean_code)

    def on_connect(cli: mqtt.Client, _ud: Any, _flags: Any, rc: Any, _props: Any = None) -> None:
        nonlocal auth_error
        if str(rc) in {"0", "Success"}:
            cli.subscribe(f"device/{clean_sn}/report", qos=0)
            cli.publish(
                f"device/{clean_sn}/request",
                json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}),
            )
        else:
            with lock:
                auth_error = "Authentication failed: check LAN Access Code"
            wake_evt.set()

    def on_message(_cli: mqtt.Client, _ud: Any, msg: mqtt.MQTTMessage) -> None:
        nonlocal raw_print, first_print_ts, state_complete
        try:
            data = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict) or not isinstance(data.get("print"), dict):
            return
        now = time.monotonic()
        with lock:
            raw_print = deep_merge_print_state(raw_print, data["print"])
            if first_print_ts is None:
                first_print_ts = now
            state_complete = state_complete or is_full_report(data["print"])
        wake_evt.set()

    client.on_connect = on_connect
    client.on_message = on_message

    try:
        try:
            client.connect(printer_address(clean_ip), MQTT_PORT, keepalive=15)
        except (OSError, ssl.SSLError, TimeoutError) as exc:
            raise CliTransportError(
                sanitize_value(
                    f"Cannot connect to printer {clean_ip}:{MQTT_PORT}: {exc}",
                    serial=clean_sn,
                    access_code=clean_code,
                )
            ) from exc

        client.loop_start()
        deadline = time.monotonic() + max(0.5, float(timeout))
        while time.monotonic() < deadline:
            with lock:
                if auth_error is not None:
                    raise CliTransportError(auth_error)
                if state_complete:
                    break
                if first_print_ts is not None and time.monotonic() - first_print_ts >= PARTIAL_REPORT_GRACE_S:
                    break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            wake_evt.wait(timeout=min(0.05, remaining))
            wake_evt.clear()

        with lock:
            if auth_error is not None:
                raise CliTransportError(auth_error)
            if not raw_print:
                raise CliTransportError(
                    f"Timed out waiting for telemetry from {clean_ip}:{MQTT_PORT} (check IP and Serial)."
                )
            merged_print, complete = dict(raw_print), state_complete
    finally:
        _stop_mqtt_client(client)

    overrides = manual_overrides
    if overrides is None:
        pid = str(record.get("id") or "")
        if storage is not None and pid and storage.get_printer(pid) is not None:
            overrides = storage.get_manual_spools(pid)
        else:
            overrides = {}

    rec = {**record, "ip": clean_ip, "serial": clean_sn}
    snap = parse_printer_snapshot(
        rec,
        merged_print,
        manual_overrides=overrides,
        hms_decoder=HMSDecoder(),
        connected=True,
        last_seen_iso=datetime.now(timezone.utc).isoformat(),
        access_code=clean_code,
        state_complete=complete,
    )
    return sanitize_value(snap, serial=clean_sn, access_code=clean_code)


def _publish_direct_mqtt(
    ip: str,
    serial: str,
    access_code: str,
    payloads: list[dict[str, Any]],
    timeout: float = 5.0,
) -> None:
    """Publish one or more MQTT command payloads over a short-lived TLS 8883 session."""
    connected_evt = threading.Event()
    auth_error: str | None = None
    client = _new_tls_mqtt_client(f"bambu-hub-cmd-{os.getpid()}", access_code)

    def on_connect(_cli: mqtt.Client, _ud: Any, _flags: Any, rc: Any, _props: Any = None) -> None:
        nonlocal auth_error
        if str(rc) in {"0", "Success"}:
            connected_evt.set()
        else:
            auth_error = "Authentication failed: check LAN Access Code"
            connected_evt.set()

    client.on_connect = on_connect

    try:
        try:
            client.connect(printer_address(ip), MQTT_PORT, keepalive=15)
        except (OSError, ssl.SSLError, TimeoutError) as exc:
            raise CliTransportError(
                sanitize_value(
                    f"Cannot connect to printer {ip}:{MQTT_PORT}: {exc}",
                    serial=serial,
                    access_code=access_code,
                )
            ) from exc

        client.loop_start()
        if not connected_evt.wait(timeout=max(1.0, float(timeout))):
            raise CliTransportError(f"Timed out connecting MQTT command session to {ip}:{MQTT_PORT}.")
        if auth_error is not None:
            raise CliTransportError(auth_error)

        topic = f"device/{serial}/request"
        for payload in payloads:
            try:
                confirm_published(client.publish(topic, json.dumps(payload), qos=0))
            except ConnectionError as exc:
                raise CliTransportError(str(exc)) from exc
    finally:
        _stop_mqtt_client(client)


def _write_atomic_bytes(out_path: Path, data: bytes) -> int:
    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        part.write_bytes(data)
        os.replace(part, dest)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return len(data)


class HubClient:
    """Unified client routing seamlessly between Bambu Hub REST API and direct LAN protocols."""

    def __init__(
        self,
        mode: str = "auto",
        hub_url: str | None = None,
        timeout: float = 10.0,
        direct_creds: DirectCredentials | None = None,
        storage: HubStorage | None = None,
    ) -> None:
        norm_mode = (mode or "auto").strip().lower()
        if norm_mode not in {"auto", "hub", "direct"}:
            raise CliValidationError(f"Invalid mode '{mode}'; expected auto, hub, or direct.")
        self.mode = norm_mode
        raw_url = hub_url or os.getenv("BAMBU_HUB_URL") or f"http://{HOST}:{PORT}"
        self.hub_url = raw_url.rstrip("/")
        self.timeout = float(timeout)
        self.direct_creds = direct_creds
        self._storage = storage
        self._http = httpx.Client(base_url=self.hub_url, timeout=self.timeout, trust_env=False)
        self._hub_probe_cache: bool | None = None

    @property
    def storage(self) -> HubStorage:
        if self._storage is None:
            self._storage = HubStorage()
        return self._storage

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> "HubClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def _use_hub(self) -> bool:
        if self.direct_creds is not None:
            return False
        if self.mode == "direct":
            return False
        if self._hub_probe_cache is not None:
            return self._hub_probe_cache

        if self.mode == "hub":
            try:
                resp = self._http.get("/api/health", timeout=min(self.timeout, 2.0))
                if resp.status_code == 200 and resp.json().get("ok"):
                    self._hub_probe_cache = True
                    return True
            except (httpx.HTTPError, ValueError) as exc:
                raise CliTransportError(
                    f"Bambu Hub daemon is not running at {self.hub_url} ({exc}). "
                    "Start it with `bambu-hub serve` or pass `--mode direct`."
                ) from exc
            raise CliTransportError(
                f"Bambu Hub daemon at {self.hub_url} returned unhealthy status. "
                "Start it with `bambu-hub serve` or pass `--mode direct`."
            )

        try:
            resp = self._http.get("/api/health", timeout=0.6)
            ok = resp.status_code == 200 and bool(resp.json().get("ok"))
            self._hub_probe_cache = ok
            return ok
        except (httpx.HTTPError, ValueError):
            self._hub_probe_cache = False
            return False

    def _request(
        self,
        method: str,
        path: str,
        *,
        serial: str = "",
        access_code: str = "",
        **kwargs: Any,
    ) -> httpx.Response:
        try:
            resp = self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise CliTransportError(
                sanitize_value(f"Hub HTTP request failed: {exc}", serial=serial, access_code=access_code)
            ) from exc

        if resp.status_code < 400:
            return resp

        self._raise_for_http(resp, serial=serial, access_code=access_code)
        raise CliTransportError(f"Unexpected HTTP {resp.status_code}")

    def _raise_for_http(
        self,
        resp: httpx.Response,
        *,
        serial: str = "",
        access_code: str = "",
    ) -> None:
        body: Any = None
        try:
            body = resp.json()
        except ValueError:
            body = resp.text

        detail = body.get("detail") if isinstance(body, dict) else body
        msg = ""
        if isinstance(body, dict) and body.get("message"):
            msg = str(body["message"])
        elif isinstance(detail, dict):
            msg = str(detail.get("message") or detail)
        elif isinstance(detail, list):
            msg = "; ".join(str(item.get("msg", item)) if isinstance(item, dict) else str(item) for item in detail)
        else:
            msg = str(detail or f"HTTP {resp.status_code}")
        msg = sanitize_value(msg, serial=serial, access_code=access_code)

        if resp.status_code == 409:
            err_code = body.get("error") if isinstance(body, dict) else None
            if err_code == "read_only_cloud" or "read_only_cloud" in msg:
                raise CliCloudBlockedError(msg)
            raise CliTransportError(msg)
        if resp.status_code == 422:
            if isinstance(detail, dict) and detail.get("error") == "safety_interlock":
                raise CliSafetyError(msg)
            raise CliValidationError(msg)
        if resp.status_code in {400, 404}:
            raise CliValidationError(msg)
        raise CliTransportError(msg)

    def _resolve_direct_target(
        self, printer_id: str | None
    ) -> tuple[dict[str, Any], str, str, str, bool]:
        if self.direct_creds is not None:
            dc = self.direct_creds
            ip = (dc.ip or "").strip()
            if not ip:
                raise CliValidationError("Printer IP is required when using ad-hoc direct credentials.")

            sn = (dc.serial or "").strip()
            code = (dc.access_code or "").strip()
            if dc.import_id:
                imported = resolve_slicer_import(dc.import_id)
                if imported is None:
                    raise CliValidationError(f"Slicer configuration '{dc.import_id}' was not found.")
                sn = sn or imported[0]
                code = code or imported[1]
            elif sn and not code:
                conf = read_bambu_studio_conf_credentials(sn)
                if conf:
                    code = conf[1]
            elif not sn and not code:
                entries = list_slicer_conf_printers()
                if len(entries) == 1:
                    sn = str(entries[0]["serial"])
                    code = str(entries[0]["access_code"])

            if not sn or not code:
                raise CliValidationError(
                    "Ad-hoc --ip requires --serial and --access-code (or --import-id)."
                )

            model = (dc.model or infer_model_from_serial(sn) or "H3C").upper()
            name = (dc.name or "").strip() or f"Bambu Lab {model}"
            rec = {
                "id": dc.printer_id or "adhoc",
                "name": name,
                "model": model,
                "ip": ip,
                "serial": sn,
                "cred_source": "custom",
                "custom_access_code": code,
            }
            return rec, ip, sn, code, False

        pid = self.resolve_printer_id(printer_id)
        rec = self.storage.get_printer(pid, include_secrets=True)
        if rec is None:
            raise CliValidationError(f"Printer '{pid}' not found")
        try:
            sn, code = resolve_printer_credentials(rec)
        except RuntimeError as exc:
            raise CliValidationError(str(exc)) from exc
        rec_with_creds = {**rec, "serial": sn, "cred_source": "custom", "custom_access_code": code}
        return rec_with_creds, str(rec["ip"]), sn, code, True

    def _resolve_local_creds_for_ftps(self, printer_id: str) -> tuple[str, str, str, bool]:
        if self.direct_creds is not None:
            _rec, ip, sn, code, in_db = self._resolve_direct_target(printer_id)
            return ip, sn, code, in_db
        rec = self.storage.get_printer(printer_id, include_secrets=True)
        if rec is None:
            raise CliValidationError(
                f"Printer '{printer_id}' is not in local storage for FTPS transfer; pass --ip/--serial/--access-code."
            )
        try:
            sn, code = resolve_printer_credentials(rec)
        except RuntimeError as exc:
            raise CliValidationError(str(exc)) from exc
        return str(rec["ip"]), sn, code, True

    def resolve_printer_id(self, printer_id: str | None = None) -> str:
        if self.direct_creds is not None:
            return self.direct_creds.printer_id

        explicit = (printer_id or "").strip() or os.getenv("BAMBU_HUB_PRINTER", "").strip()
        if explicit:
            return explicit

        printers = self.list_printers()
        if len(printers) == 1:
            return str(printers[0]["id"])
        if not printers:
            raise CliValidationError(
                "No printers configured. Run `bambu-hub discover` / `bambu-hub printers add` "
                "or pass --ip/--access-code."
            )
        ids = ", ".join(str(p.get("id")) for p in printers)
        raise CliValidationError(f"Multiple printers configured ({ids}). Pass --printer <id>.")

    def discover(self) -> dict[str, Any]:
        if self._use_hub():
            data = self._request("GET", "/api/onboarding/discover").json()
            return sanitize_value(data)
        return sanitize_value(discover_printers())

    def test_connection(
        self,
        ip: str,
        model: str = "H3C",
        serial: str = "",
        access_code: str = "",
        import_id: str = "",
    ) -> dict[str, Any]:
        clean_ip = (ip or "").strip()
        clean_sn = (serial or "").strip()
        clean_code = (access_code or "").strip()
        clean_import = (import_id or "").strip()

        if self._use_hub():
            resp = self._request(
                "POST",
                "/api/onboarding/test-connection",
                serial=clean_sn,
                access_code=clean_code,
                json={
                    "ip": clean_ip,
                    "model": (model or "H3C").strip() or "H3C",
                    "serial": clean_sn,
                    "access_code": clean_code,
                    "import_id": clean_import,
                },
            )
            return sanitize_value(resp.json(), serial=clean_sn, access_code=clean_code)

        if clean_import:
            imported = resolve_slicer_import(clean_import)
            if imported is None:
                raise CliValidationError(f"Slicer configuration '{clean_import}' was not found.")
            clean_sn, clean_code, _ = imported
        res = test_mqtt_connection(clean_ip, clean_sn, clean_code, model=(model or "H3C").strip() or "H3C")
        return sanitize_value(res, serial=clean_sn, access_code=clean_code)

    def list_printers(self) -> list[dict[str, Any]]:
        if self._use_hub():
            data = self._request("GET", "/api/printers").json()
            return sanitize_value(data.get("printers") or [])
        return sanitize_value(self.storage.list_printers(include_secrets=False))

    def add_printer(
        self,
        name: str,
        ip: str,
        model: str = "H3C",
        printer_id: str = "",
        serial: str = "",
        cred_source: str = "",
        access_code: str = "",
        import_id: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        clean_name = (name or "").strip()
        clean_ip = (ip or "").strip()
        if not clean_name:
            raise CliValidationError("Printer name cannot be empty.")
        try:
            ipaddress.ip_address(clean_ip)
        except ValueError as exc:
            raise CliValidationError(f"Invalid IP address '{ip}'.") from exc
        try:
            printer_address(clean_ip)
        except PublicAddressError as exc:
            raise CliValidationError(str(exc)) from exc

        clean_model = (model or "H3C").strip().upper()
        clean_id = (printer_id or "").strip()
        clean_sn = (serial or "").strip()
        clean_code = (access_code or "").strip()
        clean_import = (import_id or "").strip()
        effective_cred_source = (cred_source or "").strip() or (
            "bambu_studio_conf" if (clean_import or not clean_code) else "custom"
        )

        if self._use_hub():
            resp = self._request(
                "POST",
                "/api/printers",
                serial=clean_sn,
                access_code=clean_code,
                json={
                    "id": clean_id,
                    "name": clean_name,
                    "model": clean_model,
                    "ip": clean_ip,
                    "serial": clean_sn,
                    "cred_source": effective_cred_source,
                    "access_code": clean_code,
                    "import_id": clean_import,
                    "enabled": enabled,
                },
            )
            return sanitize_value(resp.json(), serial=clean_sn, access_code=clean_code)

        if clean_import:
            imported = resolve_slicer_import(clean_import)
            if imported is None:
                raise CliValidationError("Selected slicer printer configuration was not found")
            clean_sn = imported[0]
            effective_cred_source = "bambu_studio_conf"

        if not clean_id:
            base = "".join(ch.lower() if ch.isalnum() else "-" for ch in clean_name).strip("-")
            clean_id = base[:40] or "printer-1"

        rec = self.storage.upsert_printer(
            {
                "id": clean_id,
                "name": clean_name,
                "model": clean_model,
                "ip": clean_ip,
                "serial": clean_sn,
                "cred_source": effective_cred_source,
                "access_code": clean_code,
                "enabled": enabled,
            }
        )
        return sanitize_value({"printer": rec}, serial=clean_sn, access_code=clean_code)

    def remove_printer(self, printer_id: str) -> dict[str, Any]:
        pid = (printer_id or "").strip()
        if not pid:
            raise CliValidationError("Printer ID is required.")
        if self._use_hub():
            resp = self._request("DELETE", f"/api/printers/{pid}")
            return sanitize_value(resp.json())
        if not self.storage.delete_printer(pid):
            raise CliValidationError(f"Printer '{pid}' not found")
        return {"ok": True, "id": pid}

    def get_actions(self, printer_id: str | None = None) -> dict[str, Any]:
        if printer_id and self._use_hub():
            resp = self._request("GET", f"/api/printers/{printer_id}/actions")
            return sanitize_value(resp.json())
        return {"actions": list(SUPPORTED_ACTIONS)}

    def get_status(self, printer_id: str | None = None) -> dict[str, Any]:
        pid = self.resolve_printer_id(printer_id)
        if self._use_hub():
            resp = self._request("GET", f"/api/printers/{pid}/state")
            printer = resp.json().get("printer")
            return sanitize_value(printer)

        rec, ip, sn, code, in_db = self._resolve_direct_target(pid)
        overrides = self.storage.get_manual_spools(pid) if in_db else {}
        return fetch_direct_snapshot(
            ip, sn, code, rec, timeout=self.timeout, manual_overrides=overrides
        )

    def get_audit(self, printer_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        if not 1 <= limit <= 200:
            raise CliValidationError("limit must be between 1 and 200")
        pid = self.resolve_printer_id(printer_id)
        if self._use_hub():
            resp = self._request("GET", f"/api/printers/{pid}/audit", params={"limit": limit})
            data = resp.json()
            return sanitize_value({"printer_id": pid, "entries": data.get("entries", [])})
        if self.direct_creds is not None and self.storage.get_printer(pid) is None:
            return {"printer_id": pid, "entries": []}
        if self.storage.get_printer(pid) is None:
            raise CliValidationError(f"Printer '{pid}' not found")
        return sanitize_value({"printer_id": pid, "entries": self.storage.list_audit(printer_id=pid, limit=limit)})

    def _snapshot_summary(self, snap: dict[str, Any]) -> dict[str, Any]:
        job = snap.get("job") or {}
        thermals = snap.get("thermals") or {}
        return {
            "id": snap.get("id"),
            "model": snap.get("model"),
            "control_mode": snap.get("control_mode"),
            "gcode_state": job.get("gcode_state"),
            "nozzle_c": thermals.get("nozzle_c"),
            "bed_c": thermals.get("bed_c"),
        }

    def _refuse_unsafe_send(
        self,
        printer_id: str,
        action: str,
        params: dict[str, Any],
        payloads: list[dict[str, Any]],
        snap: dict[str, Any],
        log: bool,
    ) -> None:
        """Apply the shared pre-send check, record a refusal, and raise the matching CLI error."""
        try:
            check_send_allowed(action, params, snap)
        except SafetyInterlockError as exc:
            if log:
                self.storage.log_audit(printer_id, action, params, payloads, "blocked_safety", str(exc))
            raise CliSafetyError(str(exc)) from exc
        except ConnectionError as exc:
            if log:
                self.storage.log_audit(printer_id, action, params, payloads, "error_offline", str(exc))
            raise CliTransportError(str(exc)) from exc

    def _execute_direct(
        self,
        printer_id: str | None,
        action: str,
        params: dict[str, Any],
        dry_run: bool = False,
    ) -> dict[str, Any]:
        pid = self.resolve_printer_id(printer_id)
        rec, ip, sn, code, in_db = self._resolve_direct_target(pid)
        overrides = self.storage.get_manual_spools(pid) if in_db else {}
        snap = fetch_direct_snapshot(
            ip, sn, code, rec, timeout=self.timeout, manual_overrides=overrides
        )

        try:
            payloads = build_command_payloads(action, params, snapshot=snap)
        except SafetyInterlockError as exc:
            if in_db:
                self.storage.log_audit(pid, action, params, [], "blocked_safety", str(exc))
            raise CliSafetyError(str(exc)) from exc
        except ValueError as exc:
            raise CliValidationError(str(exc)) from exc

        control_mode = str(snap.get("control_mode", "offline"))
        if dry_run:
            entry = (
                self.storage.log_audit(pid, action, params, payloads, "dry_run", f"control_mode={control_mode}")
                if in_db
                else None
            )
            res: dict[str, Any] = {
                "ok": True,
                "dry_run": True,
                "transport": "direct",
                "control_mode": control_mode,
                "payloads": payloads,
                "snapshot_summary": self._snapshot_summary(snap),
            }
            if entry is not None:
                res["audit"] = entry
            return sanitize_value(res, serial=sn, access_code=code)

        if control_mode == "read_only_cloud":
            msg = (
                "Printer is currently in Cloud Mode (MQTT_SIGNATURE_REQUIRED=1). "
                "Local unsigned MQTT write commands are rejected by Bambu firmware. "
                "Enable LAN-Only + Developer Mode on the touchscreen to unlock 2-way control."
            )
            if in_db:
                self.storage.log_audit(pid, action, params, payloads, "blocked_cloud_mode", msg)
            raise CliCloudBlockedError(msg)
        self._refuse_unsafe_send(pid, action, params, payloads, snap, log=in_db)

        _publish_direct_mqtt(ip, sn, code, payloads, timeout=min(self.timeout, 5.0))
        entry = (
            self.storage.log_audit(pid, action, params, payloads, "sent", "Published to direct MQTT")
            if in_db
            else None
        )
        res = {
            "ok": True,
            "dry_run": False,
            "transport": "direct",
            "control_mode": control_mode,
            "payloads": payloads,
            "snapshot_summary": self._snapshot_summary(snap),
        }
        if entry is not None:
            res["audit"] = entry
        return sanitize_value(res, serial=sn, access_code=code)

    def execute_command(
        self,
        printer_id: str | None,
        action: str,
        params: dict[str, Any] | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        cmd_params = params or {}
        if self._use_hub():
            pid = self.resolve_printer_id(printer_id)
            resp = self._request(
                "POST",
                f"/api/printers/{pid}/command",
                json={"action": action, "params": cmd_params, "dry_run": dry_run},
            )
            data = resp.json()
            if isinstance(data, dict) and "transport" not in data:
                data["transport"] = "hub"
            return sanitize_value(data)

        return self._execute_direct(printer_id, action, cmd_params, dry_run=dry_run)

    def set_manual_spool(
        self,
        printer_id: str | None,
        ams_id: str,
        ui_slot: int,
        remain_g: int,
        total_g: int | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        if self.direct_creds is not None:
            raise CliValidationError(
                "Manual spool overrides require a registered printer in Hub DB (run `bambu-hub printers add`)."
            )
        if not 1 <= ui_slot <= 9:
            raise CliValidationError("ui_slot must be between 1 and 9")
        if not 0 <= remain_g <= 5000:
            raise CliValidationError("remain_g must be between 0 and 5000")
        eff_total = 1000 if total_g is None else int(total_g)
        if not 100 <= eff_total <= 5000:
            raise CliValidationError("total_g must be between 100 and 5000")

        pid = self.resolve_printer_id(printer_id)
        clean_note = note.strip() if note else None
        if self._use_hub():
            resp = self._request(
                "PUT",
                f"/api/printers/{pid}/spools/manual",
                json={
                    "ams_id": str(ams_id),
                    "ui_slot": ui_slot,
                    "remain_g": remain_g,
                    "total_g": eff_total,
                    "note": clean_note,
                },
            )
            return sanitize_value(resp.json())

        if self.storage.get_printer(pid) is None:
            raise CliValidationError(f"Printer '{pid}' not found")
        updated = self.storage.set_manual_spool(
            printer_id=pid,
            ams_id=str(ams_id),
            ui_slot=ui_slot,
            remain_g=remain_g,
            total_g=eff_total,
            note=clean_note,
        )
        return sanitize_value({"ok": True, "manual_spool": updated})

    def print_local_file(
        self,
        printer_id: str | None,
        file_path: Path,
        plate: int = 1,
        ams_mapping: list[int] | None = None,
        bed_leveling: bool = True,
        flow_cali: bool = True,
        timelapse: bool = True,
        use_ams: bool = True,
        bed_clear: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        local_path = Path(file_path)
        if not local_path.is_file():
            raise CliValidationError(f"Local file not found: {local_path}")
        if plate < 1:
            raise CliValidationError("plate must be >= 1")
        if not dry_run and not bed_clear:
            raise CliValidationError(
                "Build plate confirmation required: pass --bed-clear (or use --dry-run to preview)."
            )
        ams_mapping = ams_mapping if ams_mapping is not None else [0]
        try:
            require_sliced_plate(local_path, plate)
            if use_ams:
                require_slot_per_filament(local_path, plate, ams_mapping)
        except ValueError as exc:
            raise CliValidationError(str(exc)) from exc

        pid = self.resolve_printer_id(printer_id)
        remote_name = local_path.name
        cmd_params = {
            "remote_path": remote_name,
            "plate": plate,
            "ams_mapping": ams_mapping,
            "bed_leveling": bed_leveling,
            "flow_cali": flow_cali,
            "timelapse": timelapse,
            "use_ams": use_ams,
            "subtask_name": f"{local_path.stem}_P{plate}",
        }

        if dry_run:
            res = self.execute_command(pid, "project_file", cmd_params, dry_run=True)
            res["upload"] = {
                "local_path": str(local_path),
                "remote_path": f"/{remote_name}",
                "bytes": local_path.stat().st_size,
            }
            return sanitize_value(res)

        if self._use_hub():
            snap = self.get_status(pid)
            if snap.get("control_mode") == "read_only_cloud":
                # Let Hub record blocked_cloud_mode audit entry and return 409 -> CliCloudBlockedError
                return self.execute_command(pid, "project_file", cmd_params, dry_run=False)
            if not snap.get("connected"):
                raise CliTransportError(f"Printer '{pid}' is offline in Bambu Hub.")
            self._refuse_unsafe_send(pid, "project_file", cmd_params, [], snap, log=False)
            try:
                build_command_payloads("project_file", cmd_params, snapshot=snap)
            except ValueError as exc:
                raise CliValidationError(str(exc)) from exc

            ip, sn, code, _in_db = self._resolve_local_creds_for_ftps(pid)
            try:
                uploaded_bytes = upload_file_ftps(
                    ip, code, local_path, f"/{remote_name}", timeout=max(self.timeout, 30.0)
                )
            except (*ftplib.all_errors, OSError) as exc:
                raise CliTransportError(
                    sanitize_value(f"FTPS upload failed: {exc}", serial=sn, access_code=code)
                ) from exc

            res = self.execute_command(pid, "project_file", cmd_params, dry_run=False)
            res["upload"] = {"remote_path": f"/{remote_name}", "bytes": uploaded_bytes}
            return sanitize_value(res, serial=sn, access_code=code)

        # Direct mode: verify snapshot & read_only_cloud BEFORE touching FTPS
        rec, ip, sn, code, in_db = self._resolve_direct_target(pid)
        overrides = self.storage.get_manual_spools(pid) if in_db else {}
        snap = fetch_direct_snapshot(
            ip, sn, code, rec, timeout=self.timeout, manual_overrides=overrides
        )
        try:
            payloads = build_command_payloads("project_file", cmd_params, snapshot=snap)
        except SafetyInterlockError as exc:
            if in_db:
                self.storage.log_audit(pid, "project_file", cmd_params, [], "blocked_safety", str(exc))
            raise CliSafetyError(str(exc)) from exc
        except ValueError as exc:
            raise CliValidationError(str(exc)) from exc

        control_mode = str(snap.get("control_mode", "offline"))
        if control_mode == "read_only_cloud":
            msg = (
                "Printer is currently in Cloud Mode (MQTT_SIGNATURE_REQUIRED=1). "
                "Local unsigned MQTT write commands and FTPS uploads are blocked. "
                "Enable LAN-Only + Developer Mode on the touchscreen to unlock 2-way control."
            )
            if in_db:
                self.storage.log_audit(pid, "project_file", cmd_params, payloads, "blocked_cloud_mode", msg)
            raise CliCloudBlockedError(msg)
        self._refuse_unsafe_send(pid, "project_file", cmd_params, payloads, snap, log=in_db)

        try:
            uploaded_bytes = upload_file_ftps(
                ip, code, local_path, f"/{remote_name}", timeout=max(self.timeout, 30.0)
            )
        except (*ftplib.all_errors, OSError) as exc:
            raise CliTransportError(
                sanitize_value(f"FTPS upload failed: {exc}", serial=sn, access_code=code)
            ) from exc

        _publish_direct_mqtt(ip, sn, code, payloads, timeout=min(self.timeout, 5.0))
        entry = (
            self.storage.log_audit(
                pid, "project_file", cmd_params, payloads, "sent", "Uploaded via FTPS & published to MQTT"
            )
            if in_db
            else None
        )
        res: dict[str, Any] = {
            "ok": True,
            "dry_run": False,
            "transport": "direct",
            "control_mode": control_mode,
            "upload": {"remote_path": f"/{remote_name}", "bytes": uploaded_bytes},
            "payloads": payloads,
            "snapshot_summary": self._snapshot_summary(snap),
        }
        if entry is not None:
            res["audit"] = entry
        return sanitize_value(res, serial=sn, access_code=code)

    def print_sd_file(
        self,
        printer_id: str | None,
        remote_path: str,
        plate: int = 1,
        ams_mapping: list[int] | None = None,
        bed_leveling: bool = True,
        flow_cali: bool = True,
        timelapse: bool = True,
        use_ams: bool = True,
        bed_clear: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        clean_remote = _validate_remote_path(remote_path, allow_root=False)
        if plate < 1:
            raise CliValidationError("plate must be >= 1")
        if not dry_run and not bed_clear:
            raise CliValidationError(
                "Build plate confirmation required: pass --bed-clear (or use --dry-run to preview)."
            )
        rel_path = clean_remote.lstrip("/")
        cmd_params = {
            "remote_path": rel_path,
            "plate": plate,
            "ams_mapping": ams_mapping if ams_mapping is not None else [0],
            "bed_leveling": bed_leveling,
            "flow_cali": flow_cali,
            "timelapse": timelapse,
            "use_ams": use_ams,
            "subtask_name": f"{Path(rel_path).stem}_P{plate}",
        }
        return self.execute_command(printer_id, "project_file", cmd_params, dry_run=dry_run)

    def camera_status(self, printer_id: str | None = None) -> dict[str, Any]:
        pid = self.resolve_printer_id(printer_id)
        if self._use_hub():
            resp = self._request("GET", f"/api/printers/{pid}/camera/status")
            return sanitize_value(resp.json())
        rec, ip, sn, code, in_db = self._resolve_direct_target(pid)
        overrides = self.storage.get_manual_spools(pid) if in_db else {}
        snap = fetch_direct_snapshot(
            ip, sn, code, rec, timeout=self.timeout, manual_overrides=overrides
        )
        return sanitize_value(CameraService().get_status(rec, snap), serial=sn, access_code=code)

    def camera_snapshot(
        self,
        printer_id: str | None,
        source: str = "auto",
        out_path: Path = Path("snap.jpg"),
    ) -> dict[str, Any]:
        norm_source = "timelapse_frame" if source == "timelapse" else source
        if norm_source not in {"auto", "rtsp", "tcp6000", "timelapse_frame"}:
            raise CliValidationError(
                f"Invalid camera source '{source}'; expected auto, rtsp, tcp6000, or timelapse."
            )

        pid = self.resolve_printer_id(printer_id)
        dest = Path(out_path)
        if self._use_hub():
            resp = self._request(
                "GET",
                f"/api/printers/{pid}/camera/snapshot",
                params={"source": norm_source},
            )
            written = _write_atomic_bytes(dest, resp.content)
            used_source = resp.headers.get("x-camera-source", norm_source)
            return {"ok": True, "out_path": str(dest), "source": used_source, "bytes": written}

        rec, ip, sn, code, in_db = self._resolve_direct_target(pid)
        overrides = self.storage.get_manual_spools(pid) if in_db else {}
        snap = fetch_direct_snapshot(
            ip, sn, code, rec, timeout=self.timeout, manual_overrides=overrides
        )
        try:
            jpg, used_source = CameraService().get_snapshot_jpeg(rec, snap, source=norm_source)
        except Exception as exc:
            raise CliTransportError(
                sanitize_value(str(exc), serial=sn, access_code=code)
            ) from exc
        written = _write_atomic_bytes(dest, jpg)
        return {"ok": True, "out_path": str(dest), "source": used_source, "bytes": written}

    def list_media(self, printer_id: str | None, media_type: str = "timelapse") -> dict[str, Any]:
        if media_type not in {"timelapse", "model"}:
            raise CliValidationError("media_type must be 'timelapse' or 'model'")
        pid = self.resolve_printer_id(printer_id)
        if self._use_hub():
            resp = self._request(
                "GET", f"/api/printers/{pid}/media", params={"media_type": media_type}
            )
            return sanitize_value(resp.json())

        _rec, ip, sn, code, _in_db = self._resolve_direct_target(pid)
        try:
            with Tcp6000MediaClient(ip, sn, code, timeout=max(self.timeout, 10.0)) as client:
                files = client.list_files(media_type=media_type)
        except (Tcp6000Error, OSError) as exc:
            raise CliTransportError(
                sanitize_value(str(exc), serial=sn, access_code=code)
            ) from exc
        return sanitize_value(
            {"printer_id": pid, "media_type": media_type, "files": files},
            serial=sn,
            access_code=code,
        )

    def download_media(
        self,
        printer_id: str | None,
        remote_path: str,
        out_path: Path,
        media_type: str = "timelapse",
    ) -> dict[str, Any]:
        if media_type not in {"timelapse", "model"}:
            raise CliValidationError("media_type must be 'timelapse' or 'model'")
        clean_remote = (remote_path or "").strip()
        if not clean_remote or "\x00" in clean_remote:
            raise CliValidationError("Remote media path is required.")

        pid = self.resolve_printer_id(printer_id)
        dest = Path(out_path)
        if self._use_hub():
            resp = self._request(
                "GET",
                f"/api/printers/{pid}/media/file",
                params={
                    "path": clean_remote,
                    "name": Path(clean_remote).name,
                    "media_type": media_type,
                    "download": "true",
                },
            )
            written = _write_atomic_bytes(dest, resp.content)
            return {"ok": True, "remote_path": clean_remote, "out_path": str(dest), "bytes": written}

        _rec, ip, sn, code, _in_db = self._resolve_direct_target(pid)
        try:
            with Tcp6000MediaClient(ip, sn, code, timeout=max(self.timeout, 12.0)) as client:
                written = client.download_file(clean_remote, dest)
        except (Tcp6000Error, OSError) as exc:
            raise CliTransportError(
                sanitize_value(str(exc), serial=sn, access_code=code)
            ) from exc
        return {"ok": True, "remote_path": clean_remote, "out_path": str(dest), "bytes": written}

    def list_files(self, printer_id: str | None, remote_dir: str = "/") -> dict[str, Any]:
        clean_dir = _validate_remote_path(remote_dir, allow_root=True)
        pid = self.resolve_printer_id(printer_id)
        if self._use_hub():
            resp = self._request("GET", f"/api/printers/{pid}/files", params={"dir": clean_dir})
            return sanitize_value(resp.json())

        _rec, ip, sn, code, _in_db = self._resolve_direct_target(pid)
        try:
            files = list_files_ftps(ip, code, remote_dir=clean_dir, timeout=max(self.timeout, 15.0))
        except (*ftplib.all_errors, OSError) as exc:
            raise CliTransportError(
                sanitize_value(f"FTPS list failed: {exc}", serial=sn, access_code=code)
            ) from exc
        return sanitize_value(
            {"printer_id": pid, "dir": clean_dir, "files": files},
            serial=sn,
            access_code=code,
        )

    def upload_file(
        self,
        printer_id: str | None,
        local_path: Path,
        remote_path: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        src = Path(local_path)
        if not src.is_file():
            raise CliValidationError(f"Local file not found: {src}")
        clean_remote = _validate_remote_path(remote_path or f"/{src.name}", allow_root=False)
        pid = self.resolve_printer_id(printer_id)

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "local_path": str(src),
                "remote_path": clean_remote,
                "bytes": src.stat().st_size,
            }

        snap = self.get_status(pid)
        in_db = self.direct_creds is None and self.storage.get_printer(pid) is not None
        if snap.get("control_mode") == "read_only_cloud":
            msg = (
                "Printer is currently in Cloud Mode (MQTT_SIGNATURE_REQUIRED=1). "
                "Local FTPS upload commands are blocked in read-only cloud mode. "
                "Enable LAN-Only + Developer Mode on the touchscreen to unlock 2-way control."
            )
            if in_db:
                self.storage.log_audit(
                    pid, "upload_file", {"local_path": str(src), "remote_path": clean_remote}, [], "blocked_cloud_mode", msg
                )
            raise CliCloudBlockedError(msg)
        self._refuse_unsafe_send(
            pid, "upload_file", {"local_path": str(src), "remote_path": clean_remote}, [], snap, log=in_db
        )

        ip, sn, code, in_db = self._resolve_local_creds_for_ftps(pid)
        try:
            written = upload_file_ftps(ip, code, src, clean_remote, timeout=max(self.timeout, 30.0))
        except (*ftplib.all_errors, OSError) as exc:
            raise CliTransportError(
                sanitize_value(f"FTPS upload failed: {exc}", serial=sn, access_code=code)
            ) from exc

        if in_db:
            self.storage.log_audit(
                pid, "upload_file", {"local_path": str(src), "remote_path": clean_remote}, [], "sent", "Uploaded via FTPS"
            )
        return {
            "ok": True,
            "dry_run": False,
            "local_path": str(src),
            "remote_path": clean_remote,
            "bytes": written,
        }

    def download_file(
        self,
        printer_id: str | None,
        remote_path: str,
        out_path: Path,
    ) -> dict[str, Any]:
        clean_remote = _validate_remote_path(remote_path, allow_root=False)
        pid = self.resolve_printer_id(printer_id)
        dest = Path(out_path)
        ip, sn, code, _in_db = self._resolve_local_creds_for_ftps(pid)
        try:
            written = download_file_ftps(
                ip, code, clean_remote, dest, timeout=max(self.timeout, 30.0)
            )
        except (*ftplib.all_errors, OSError) as exc:
            raise CliTransportError(
                sanitize_value(f"FTPS download failed: {exc}", serial=sn, access_code=code)
            ) from exc
        return {"ok": True, "remote_path": clean_remote, "out_path": str(dest), "bytes": written}

    def delete_file(
        self,
        printer_id: str | None,
        remote_path: str,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        clean_remote = _validate_remote_path(remote_path, allow_root=False)
        pid = self.resolve_printer_id(printer_id)
        if self._use_hub():
            resp = self._request(
                "DELETE",
                f"/api/printers/{pid}/files",
                params={"path": clean_remote, "dry_run": str(dry_run).lower()},
            )
            return sanitize_value(resp.json())

        rec, ip, sn, code, in_db = self._resolve_direct_target(pid)
        if dry_run:
            if in_db:
                self.storage.log_audit(pid, "delete_file", {"path": clean_remote}, [], "dry_run", "transport=direct")
            return {"ok": True, "dry_run": True, "path": clean_remote}

        overrides = self.storage.get_manual_spools(pid) if in_db else {}
        snap = fetch_direct_snapshot(
            ip, sn, code, rec, timeout=self.timeout, manual_overrides=overrides
        )
        if snap.get("control_mode") == "read_only_cloud":
            msg = (
                "Printer is currently in Cloud Mode (MQTT_SIGNATURE_REQUIRED=1). "
                "Local FTPS delete commands are blocked in read-only cloud mode. "
                "Enable LAN-Only + Developer Mode on the touchscreen to unlock 2-way control."
            )
            if in_db:
                self.storage.log_audit(pid, "delete_file", {"path": clean_remote}, [], "blocked_cloud_mode", msg)
            raise CliCloudBlockedError(msg)
        self._refuse_unsafe_send(pid, "delete_file", {"path": clean_remote}, [], snap, log=in_db)

        try:
            delete_file_ftps(ip, code, clean_remote, timeout=max(self.timeout, 15.0))
        except (*ftplib.all_errors, OSError) as exc:
            raise CliTransportError(
                sanitize_value(f"FTPS delete failed: {exc}", serial=sn, access_code=code)
            ) from exc

        if in_db:
            self.storage.log_audit(pid, "delete_file", {"path": clean_remote}, [], "sent", "Deleted via FTPS")
        return {"ok": True, "dry_run": False, "deleted": clean_remote}
