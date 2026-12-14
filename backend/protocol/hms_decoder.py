"""Offline Bambu Lab HMS error & wiki link decoder (from ha-bambulab)."""
from __future__ import annotations

import gzip
import json
from pathlib import Path
from typing import Any

from backend.config import HMS_DIR
from backend.protocol.constants import (
    HMS_MODULES,
    HMS_SEVERITY_LEVELS,
    HMS_STATUS_CODES,
)


class HMSDecoder:
    """Decodes raw MQTT `hms` items into human-readable severity, text, and Wiki URL."""

    def __init__(self, hms_dir: Path | None = None) -> None:
        self._dir = hms_dir or HMS_DIR
        self._device_hms: dict[str, dict[str, list[str]]] = {}
        self._device_error: dict[str, dict[str, list[str]]] = {}
        self._wiki_links: dict[str, dict[str, list[str]]] = {}
        self._load()

    def _load_gz(self, filename: str) -> dict[str, Any]:
        path = self._dir / filename
        if not path.is_file():
            return {}
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}

    def _load(self) -> None:
        en_data = self._load_gz("hms_en.json.gz")
        self._device_hms = en_data.get("device_hms", {}) or {}
        self._device_error = en_data.get("device_error", {}) or {}
        self._wiki_links = self._load_gz("wiki_links.json.gz")

    @staticmethod
    def format_hms_code(attr: int, code: int) -> tuple[str, str]:
        """Return (display_code 'XXXX-XXXX-XXXX-XXXX', lookup_hex '0000111122223333')."""
        raw16 = f"{attr & 0xFFFFFFFF:08X}{code & 0xFFFFFFFF:08X}"
        underscored = f"{raw16[0:4]}_{raw16[4:8]}_{raw16[8:12]}_{raw16[12:16]}"
        dashed = f"HMS_{raw16[0:4]}-{raw16[4:8]}-{raw16[8:12]}-{raw16[12:16]}"
        return dashed, underscored

    @staticmethod
    def _pick_model_entry(
        code_entry: dict[str, list[str]] | None, model: str
    ) -> str | None:
        if not code_entry:
            return None
        model_u = (model or "").upper()
        for val, models in code_entry.items():
            if models and any(model_u == str(m).upper() for m in models):
                return val
        for val, models in code_entry.items():
            if not models:
                return val
        return next(iter(code_entry.keys()), None)

    def decode_item(self, item: dict[str, Any], model: str = "H3C") -> dict[str, Any] | None:
        """Decode one MQTT hms dict {'attr': int, 'code': int}. Skips routine status."""
        if not isinstance(item, dict):
            return None
        attr = int(item.get("attr") or 0)
        code = int(item.get("code") or 0)
        dashed, underscored = self.format_hms_code(attr, code)
        if underscored in HMS_STATUS_CODES:
            return None

        compact = underscored.replace("_", "").lower()
        compact_upper = compact.upper()

        sev_key = code >> 16
        severity = (
            HMS_SEVERITY_LEVELS.get(sev_key, HMS_SEVERITY_LEVELS["default"])
            if code > 0
            else HMS_SEVERITY_LEVELS["default"]
        )
        mod_key = (attr >> 24) & 0xFF
        module = (
            HMS_MODULES.get(mod_key, HMS_MODULES["default"])
            if attr > 0
            else HMS_MODULES["default"]
        )

        entry = self._device_hms.get(compact) or self._device_hms.get(compact_upper)
        message = self._pick_model_entry(entry, model) or f"Unknown HMS alert ({dashed})"

        wiki_entry = self._wiki_links.get(compact) or self._wiki_links.get(compact_upper)
        wiki_rel = self._pick_model_entry(wiki_entry, model)
        wiki_url = f"https://wiki.bambulab.com{wiki_rel}" if wiki_rel else None

        return {
            "code": dashed,
            "raw_code": underscored,
            "severity": severity,
            "module": module,
            "message": message,
            "wiki_url": wiki_url,
        }

    def decode_list(
        self, raw_hms: list[dict[str, Any]] | None, model: str = "H3C"
    ) -> list[dict[str, Any]]:
        if not isinstance(raw_hms, list):
            return []
        decoded: list[dict[str, Any]] = []
        for item in raw_hms:
            parsed = self.decode_item(item, model=model)
            if parsed is not None:
                decoded.append(parsed)
        return decoded

    def decode_print_error(self, print_error: int, model: str = "H3C") -> str | None:
        if not print_error:
            return None
        key = f"{print_error & 0xFFFFFFFF:08x}"
        entry = self._device_error.get(key) or self._device_error.get(key.upper())
        return self._pick_model_entry(entry, model)
