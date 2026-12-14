"""Runtime configuration and credential resolution (zero hardcoded secrets)."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

HOST = "127.0.0.1"
PORT = 4109

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
DATA_DIR = Path(os.environ.get("BAMBU_HUB_DATA_DIR", str(REPO_ROOT / "data")))
DB_PATH = DATA_DIR / "bambu_hub.db"
MEDIA_CACHE_DIR = DATA_DIR / "media_cache"
HMS_DIR = BACKEND_DIR / "data" / "hms"
FRONTEND_DIST_DIR = REPO_ROOT / "frontend" / "dist"

STUDIO_ROOT = Path(
    os.environ.get("BAMBU_STUDIO_REPO", "/Users/jangtrinh/Products/h3c-print-studio")
)
BAMBU_STUDIO_CONF = (
    Path.home() / "Library" / "Application Support" / "BambuStudio" / "BambuStudio.conf"
)

DEFAULT_H3C_FALLBACK_IP = "192.168.68.52"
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


def discover_h3c_lan_ip(configured_ip: str | None = None) -> tuple[str, str]:
    """Resolve H3C LAN IP: env H3C_IP -> live BambuStudio lsof -> configured/fallback."""
    env_ip = os.environ.get("H3C_IP", "").strip()
    if env_ip:
        return env_ip, "env:H3C_IP"

    try:
        proc = subprocess.run(
            ["lsof", "-nP", "-iTCP:8883", "-sTCP:ESTABLISHED", "-a", "-c", "BambuStudio"],
            capture_output=True,
            text=True,
            timeout=2.5,
            check=False,
        )
        for line in proc.stdout.splitlines():
            m = _LSOF_PEER_RE.search(line)
            if m and _is_rfc1918(m.group(1)):
                return m.group(1), "lsof:BambuStudio"
    except (OSError, subprocess.SubprocessError):
        pass

    if configured_ip:
        return configured_ip.strip(), "configured"
    return DEFAULT_H3C_FALLBACK_IP, "fallback"


def read_bambu_studio_conf_credentials(
    target_serial: str | None = None,
) -> tuple[str, str] | None:
    """Read (serial, access_code) from local BambuStudio.conf without logging secrets."""
    if not BAMBU_STUDIO_CONF.is_file():
        return None
    try:
        data = json.loads(BAMBU_STUDIO_CONF.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    code_maps: list[dict[str, Any]] = []
    for key in ("access_code", "user_access_code"):
        val = data.get(key)
        if isinstance(val, dict):
            code_maps.append(val)

    if target_serial:
        for cmap in code_maps:
            code = cmap.get(target_serial)
            if isinstance(code, str) and code.strip():
                return target_serial, code.strip()
        return None

    for cmap in code_maps:
        for sn, code in cmap.items():
            if isinstance(sn, str) and sn.strip() and isinstance(code, str) and code.strip():
                return sn.strip(), code.strip()
    return None


def resolve_printer_credentials(printer_record: dict[str, Any]) -> tuple[str, str]:
    """Resolve runtime (serial, access_code) from env, DB record, or BambuStudio.conf."""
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
        f"(cred_source={cred_source}). Configure access_code or BambuStudio.conf."
    )
