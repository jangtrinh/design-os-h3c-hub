"""Zero-secret printer auto-discovery (slicer configs + LAN SSDP) and read-only MQTT connectivity probe."""
from __future__ import annotations

import ipaddress
import json
import socket
import ssl
import threading
import time
from typing import Any

import paho.mqtt.client as mqtt

from backend.config import (
    MQTT_PORT,
    discover_active_studio_ips,
    infer_model_from_serial,
    list_slicer_conf_printers,
    mask_serial,
)
from backend.protocol.parser import deep_merge_print_state, is_full_report, parse_printer_snapshot
from backend.protocol.printer_address import PublicAddressError, printer_address

_SSDP_MCAST_ADDR = "239.255.255.250"
_SSDP_PORTS = (2021, 1990)


def _parse_ssdp_packet(raw: bytes, sender_ip: str) -> dict[str, Any] | None:
    text = raw.decode("utf-8", errors="replace")
    if "bambu" not in text.lower() and "Location:" not in text and "USN:" not in text:
        return None
    fields: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        fields[k.strip().lower()] = v.strip()

    serial = fields.get("usn", "").strip()
    if not serial and "location" in fields:
        serial = fields["location"].strip()
    dev_model = fields.get("devmodel.bambu.com") or infer_model_from_serial(serial)
    dev_name = fields.get("devname.bambu.com") or f"Bambu Lab {dev_model}"
    return {
        "ip": sender_ip,
        "serial": serial,
        "serial_masked": mask_serial(serial),
        "model": dev_model,
        "name": dev_name,
    }


def discover_lan_ssdp(timeout: float = 1.1) -> list[dict[str, Any]]:
    """Listen passively on Bambu Lab LAN SSDP announcements (ports 2021 / 1990)."""
    socks: list[socket.socket] = []
    found: dict[str, dict[str, Any]] = {}

    for port in _SSDP_PORTS:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.settimeout(0.25)
            sock.bind(("", port))
            try:
                mreq = socket.inet_aton(_SSDP_MCAST_ADDR) + socket.inet_aton("0.0.0.0")
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            except OSError:
                pass
            socks.append(sock)
        except OSError:
            continue

    if not socks:
        return []

    deadline = time.monotonic() + max(0.2, timeout)
    try:
        while time.monotonic() < deadline:
            for sock in socks:
                try:
                    data, addr = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    continue
                parsed = _parse_ssdp_packet(data, addr[0])
                if parsed:
                    key = parsed["serial"] or parsed["ip"]
                    found[key] = parsed
    finally:
        for sock in socks:
            try:
                sock.close()
            except OSError:
                pass

    return list(found.values())


def discover_printers() -> dict[str, Any]:
    """Return masked discovery candidates combining slicer config, active sockets, and LAN SSDP."""
    slicer_entries = list_slicer_conf_printers()
    studio_ips = discover_active_studio_ips()
    ssdp_hits = discover_lan_ssdp(timeout=1.0)

    ssdp_by_sn = {h["serial"]: h for h in ssdp_hits if h.get("serial")}
    candidates: list[dict[str, Any]] = []
    used_ips: set[str] = set()

    for idx, entry in enumerate(slicer_entries):
        sn = str(entry["serial"])
        ssdp = ssdp_by_sn.get(sn)
        ip = (ssdp["ip"] if ssdp else "") or (studio_ips[0] if idx == 0 and studio_ips else "")
        if ip:
            used_ips.add(ip)
        model = (ssdp["model"] if ssdp else entry["model"]) or "H3C"
        candidates.append(
            {
                "import_id": entry["import_id"],
                "source": entry["source"],
                "name": ssdp["name"] if ssdp else f"Bambu Lab {model}",
                "model": model,
                "ip": ip,
                "serial_masked": entry["serial_masked"],
                "cred_source": "bambu_studio_conf",
                "has_access_code": True,
            }
        )

    for h in ssdp_hits:
        if h["ip"] in used_ips:
            continue
        candidates.append(
            {
                "import_id": "",
                "source": "LAN SSDP",
                "name": h["name"],
                "model": h["model"],
                "ip": h["ip"],
                "serial_masked": h["serial_masked"],
                "cred_source": "custom",
                "has_access_code": False,
            }
        )

    for ip in studio_ips:
        if ip in used_ips:
            continue
        candidates.append(
            {
                "import_id": "",
                "source": "Active Slicer",
                "name": "Bambu Lab Printer",
                "model": "H3C",
                "ip": ip,
                "serial_masked": "***",
                "cred_source": "custom",
                "has_access_code": False,
            }
        )

    return {
        "candidates": candidates,
        "active_studio_ips": studio_ips,
    }


def test_mqtt_connection(
    ip: str,
    serial: str,
    access_code: str,
    model: str = "H3C",
    timeout: float = 4.5,
) -> dict[str, Any]:
    """Perform a strictly read-only TLS 8883 probe (connect + pushall, never modifies state)."""
    clean_ip = (ip or "").strip()
    clean_sn = (serial or "").strip()
    clean_code = (access_code or "").strip()

    try:
        ipaddress.ip_address(clean_ip)
    except ValueError:
        return {
            "ok": False,
            "status": "invalid_ip",
            "message": "Enter a valid IPv4 address (e.g. 192.168.1.50).",
        }
    try:
        address = printer_address(clean_ip)
    except PublicAddressError as exc:
        return {"ok": False, "status": "invalid_ip", "message": str(exc)}

    if not clean_sn or not clean_code:
        return {
            "ok": False,
            "status": "missing_credentials",
            "message": "Enter Serial and 8-character Access Code, or select a Bambu Studio entry.",
        }

    done_evt = threading.Event()
    result: dict[str, Any] = {
        "ok": False,
        "status": "unreachable",
        "message": f"Cannot reach port {MQTT_PORT} on {clean_ip}. Verify power, IP, and local subnet.",
    }
    raw_print: dict[str, Any] = {}
    state_complete = False

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id="bambu-hub-probe",
        protocol=mqtt.MQTTv311,
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    client.tls_set_context(ctx)
    client.username_pw_set("bblp", clean_code)

    def on_connect(cli: mqtt.Client, _ud: Any, _flags: Any, rc: Any, _props: Any = None) -> None:
        rc_str = str(rc)
        if rc_str in {"0", "Success"}:
            result["status"] = "serial_mismatch"
            result["message"] = "Connected to printer IP, but no report arrived for this Serial. Check Settings / Device."
            cli.subscribe(f"device/{clean_sn}/report", qos=0)
            cli.publish(
                f"device/{clean_sn}/request",
                json.dumps({"pushing": {"sequence_id": "0", "command": "pushall"}}),
            )
        else:
            result["ok"] = False
            result["status"] = "auth_failed"
            result["message"] = "Access Code rejected. Check Settings / Network on your printer screen."
            done_evt.set()

    def on_message(_cli: mqtt.Client, _ud: Any, msg: mqtt.MQTTMessage) -> None:
        nonlocal raw_print, state_complete
        try:
            data = json.loads(msg.payload.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            return
        if isinstance(data, dict) and isinstance(data.get("print"), dict):
            raw_print = deep_merge_print_state(raw_print, data["print"])
            state_complete = state_complete or is_full_report(data["print"])
            snap = parse_printer_snapshot(
                {"id": "probe", "name": "Probe", "model": model, "ip": clean_ip, "serial": clean_sn},
                raw_print,
                connected=True,
                access_code=clean_code,
                state_complete=state_complete,
            )
            result.clear()
            result.update(
                {
                    "ok": True,
                    "status": "connected",
                    "message": "Connected cleanly to printer telemetry.",
                    "control_mode": snap["control_mode"],
                    "rtsp_enabled": bool((snap.get("camera") or {}).get("rtsp_enabled")),
                    "gcode_state": (snap.get("job") or {}).get("gcode_state"),
                    "nozzle_c": (snap.get("thermals") or {}).get("nozzle_c"),
                    "bed_c": (snap.get("thermals") or {}).get("bed_c"),
                }
            )
            if state_complete:
                done_evt.set()

    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(address, MQTT_PORT, keepalive=10)
        client.loop_start()
        done_evt.wait(timeout=max(1.5, timeout))
    except OSError:
        result = {
            "ok": False,
            "status": "unreachable",
            "message": f"Cannot reach port {MQTT_PORT} on {clean_ip}. Verify power, IP, and local subnet.",
        }
    finally:
        try:
            client.disconnect()
            client.loop_stop()
        except Exception:
            pass

    return result
