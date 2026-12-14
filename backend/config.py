"""Runtime configuration and cross-platform slicer credential resolution (zero hardcoded secrets)."""
from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any

HOST = os.environ.get("BAMBU_HUB_HOST", "127.0.0.1")
PORT = int(os.environ.get("BAMBU_HUB_PORT", "4109"))

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
DATA_DIR = Path(os.environ.get("BAMBU_HUB_DATA_DIR", str(REPO_ROOT / "data")))
DB_PATH = DATA_DIR / "bambu_hub.db"
MEDIA_CACHE_DIR = DATA_DIR / "media_cache"
HMS_DIR = BACKEND_DIR / "data" / "hms"
FRONTEND_DIST_DIR = REPO_ROOT / "frontend" / "dist"

STUDIO_ROOT = Path(
    os.environ.get("BAMBU_STUDIO_REPO", str(REPO_ROOT.parent / "h3c-print-studio"))
).expanduser()

DEFAULT_H3C_FALLBACK_IP = ""
MQTT_PORT = 8883
FTPS_PORT = 990
TCP6000_PORT = 6000
RTSPS_PORT = 322

_LSOF_PEER_RE = re.compile(r"->(\d{1,3}(?:\.\d{1,3}){3}):8883\b")


def ensure_data_dirs() -> None:
    """Create runtime data directories on disk."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MEDIA_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def mask_serial(serial: str | None) -> str:
    """Mask serial number so only its 4-character prefix is exposed."""
    if not serial:
        return "***"
    text = str(serial).strip()
    if len(text) <= 4:
        return "***"
    return f"{text[:4]}***"


def infer_model_from_serial(serial: str | None) -> str:
    """Infer likely Bambu Lab model prefix when known, else H3C/generic."""
    sn = (serial or "").strip().upper()
    if sn.startswith("32X"):
        return "H3C"
    if sn.startswith("00M"):
        return "X1C"
    if sn.startswith("01P"):
        return "P1S"
    if sn.startswith("01S"):
        return "P1P"
    if sn.startswith("039"):
        return "A1"
    if sn.startswith("030"):
        return "A1MINI"
    if sn.startswith("094"):
        return "H2D"
    return "H3C"


def sanitize_value(obj: Any, serial: str = "", access_code: str = "") -> Any:
    """Recursively strip or mask secrets (access codes, tokens, serials)."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if kl in {"access_code", "custom_access_code", "password", "token", "auth_token", "user_id"}:
                out[k] = "***"
            elif kl in {"sn", "serial", "dev_id", "device_id"} and isinstance(v, str):
                out[k] = mask_serial(v)
            else:
                out[k] = sanitize_value(v, serial, access_code)
        return out
    if isinstance(obj, list):
        return [sanitize_value(item, serial, access_code) for item in obj]
    if isinstance(obj, str):
        text = obj
        if access_code and access_code in text:
            text = text.replace(access_code, "***")
        if serial and serial in text:
            text = text.replace(serial, mask_serial(serial))
        return text
    return obj


def _is_rfc1918(ip_str: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if addr.version != 4:
        return False
    return addr.is_private


def discover_active_studio_ips() -> list[str]:
    """Inspect active local slicer TLS:8883 sockets to detect LAN printer IPs."""
    ips: list[str] = []
    env_ip = os.environ.get("H3C_IP", "").strip()
    if env_ip and _is_rfc1918(env_ip):
        ips.append(env_ip)

    for proc_name in ("BambuStudio", "OrcaSlicer"):
        try:
            proc = subprocess.run(
                ["lsof", "-nP", "-iTCP:8883", "-sTCP:ESTABLISHED", "-a", "-c", proc_name],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
            for line in proc.stdout.splitlines():
                m = _LSOF_PEER_RE.search(line)
                if m and _is_rfc1918(m.group(1)) and m.group(1) not in ips:
                    ips.append(m.group(1))
        except (OSError, subprocess.SubprocessError):
            pass
    return ips


def discover_h3c_lan_ip(configured_ip: str | None = None) -> tuple[str, str]:
    """Resolve LAN IP: env H3C_IP -> live BambuStudio/OrcaSlicer socket -> configured."""
    env_ip = os.environ.get("H3C_IP", "").strip()
    if env_ip:
        return env_ip, "env:H3C_IP"

    active = discover_active_studio_ips()
    if active:
        return active[0], "lsof:slicer"

    if configured_ip:
        return configured_ip.strip(), "configured"
    return "", "unconfigured"


def find_slicer_config_paths() -> list[tuple[str, Path]]:
    """Return candidate Bambu Studio and OrcaSlicer config paths across OSes."""
    override = os.environ.get("BAMBU_STUDIO_CONF", "").strip()
    if override:
        return [("Bambu Studio", Path(override).expanduser())]

    home = Path.home()
    candidates: list[tuple[str, Path]] = [
        ("Bambu Studio", home / "Library" / "Application Support" / "BambuStudio" / "BambuStudio.conf"),
        ("OrcaSlicer", home / "Library" / "Application Support" / "OrcaSlicer" / "OrcaSlicer.conf"),
        ("Bambu Studio", home / ".config" / "BambuStudio" / "BambuStudio.conf"),
        ("OrcaSlicer", home / ".config" / "OrcaSlicer" / "OrcaSlicer.conf"),
    ]
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        app_path = Path(appdata)
        candidates.extend(
            [
                ("Bambu Studio", app_path / "BambuStudio" / "BambuStudio.conf"),
                ("OrcaSlicer", app_path / "OrcaSlicer" / "OrcaSlicer.conf"),
            ]
        )
    return candidates


def list_slicer_conf_printers() -> list[dict[str, Any]]:
    """Read slicer printer entries internally; callers must mask before HTTP responses."""
    results: list[dict[str, Any]] = []
    seen_serials: set[str] = set()

    for source_label, conf_path in find_slicer_config_paths():
        if not conf_path.is_file():
            continue
        try:
            data = json.loads(conf_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue

        for key in ("access_code", "user_access_code"):
            cmap = data.get(key)
            if not isinstance(cmap, dict):
                continue
            for raw_sn, raw_code in cmap.items():
                sn = str(raw_sn or "").strip()
                code = str(raw_code or "").strip()
                if not sn or not code or sn in seen_serials:
                    continue
                seen_serials.add(sn)
                idx = len(results)
                results.append(
                    {
                        "import_id": f"studio:{idx}",
                        "source": source_label,
                        "serial": sn,
                        "access_code": code,
                        "serial_masked": mask_serial(sn),
                        "model": infer_model_from_serial(sn),
                        "has_access_code": True,
                    }
                )
    return results


def resolve_slicer_import(import_id: str) -> tuple[str, str, str] | None:
    """Resolve an opaque studio:<n> import_id into (serial, access_code, source)."""
    target = (import_id or "").strip()
    if not target:
        return None
    for item in list_slicer_conf_printers():
        if item["import_id"] == target:
            return str(item["serial"]), str(item["access_code"]), str(item["source"])
    return None


def read_bambu_studio_conf_credentials(
    target_serial: str | None = None,
) -> tuple[str, str] | None:
    """Read (serial, access_code) from local BambuStudio / OrcaSlicer config safely."""
    entries = list_slicer_conf_printers()
    if target_serial:
        for item in entries:
            if item["serial"] == target_serial:
                return str(item["serial"]), str(item["access_code"])
        return None
    if entries:
        return str(entries[0]["serial"]), str(entries[0]["access_code"])
    return None


def resolve_printer_credentials(printer_record: dict[str, Any]) -> tuple[str, str]:
    """Resolve runtime (serial, access_code) from env, DB record, or slicer config."""
    cred_source = (printer_record.get("cred_source") or "bambu_studio_conf").strip()
    rec_serial = (printer_record.get("serial") or "").strip()
    rec_code = (printer_record.get("custom_access_code") or "").strip()

    if printer_record.get("id") == "h3c-main":
        env_sn = os.environ.get("H3C_SERIAL", "").strip()
        env_code = os.environ.get("H3C_ACCESS_CODE", "").strip()
        if env_sn and env_code:
            return env_sn, env_code

    if cred_source == "custom" and rec_serial and rec_code:
        return rec_serial, rec_code

    conf_creds = read_bambu_studio_conf_credentials(rec_serial or None)
    if conf_creds:
        return conf_creds

    if rec_serial and rec_code:
        return rec_serial, rec_code

    raise RuntimeError(
        f"Credentials unavailable for printer '{printer_record.get('id')}' "
        f"(cred_source={cred_source}). Configure access_code or local slicer config."
    )
