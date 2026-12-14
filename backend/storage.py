"""SQLite persistence for printers, manual spool overrides, telemetry history, and audit trail."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any, Iterator

from backend.config import (
    DB_PATH,
    discover_h3c_lan_ip,
    ensure_data_dirs,
    mask_serial,
    read_bambu_studio_conf_credentials,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class HubStorage:
    """Thread-safe SQLite store for Bambu Hub."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DB_PATH
        self._lock = threading.RLock()
        if self.db_path == DB_PATH:
            ensure_data_dirs()
        else:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            con = sqlite3.connect(str(self.db_path), timeout=10.0)
            con.row_factory = sqlite3.Row
            try:
                yield con
                con.commit()
            finally:
                con.close()

    def _init_schema(self) -> None:
        with self._conn() as con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS printers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    model TEXT NOT NULL,
                    ip TEXT NOT NULL,
                    serial TEXT NOT NULL DEFAULT '',
                    cred_source TEXT NOT NULL DEFAULT 'bambu_studio_conf',
                    custom_access_code TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS manual_spools (
                    printer_id TEXT NOT NULL,
                    ams_id TEXT NOT NULL,
                    ui_slot INTEGER NOT NULL,
                    remain_g INTEGER NOT NULL,
                    total_g INTEGER NOT NULL DEFAULT 1000,
                    color_hex TEXT,
                    material TEXT,
                    note TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (printer_id, ams_id, ui_slot)
                );
                CREATE TABLE IF NOT EXISTS telemetry_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    printer_id TEXT NOT NULL,
                    ts INTEGER NOT NULL,
                    bed_c REAL,
                    nozzle_c REAL,
                    chamber_c REAL,
                    zone0_rh REAL,
                    zone1_rh REAL,
                    progress_pct INTEGER,
                    gcode_state TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_samples_printer_ts
                    ON telemetry_samples (printer_id, ts);
                CREATE TABLE IF NOT EXISTS command_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    printer_id TEXT NOT NULL,
                    ts TEXT NOT NULL,
                    action TEXT NOT NULL,
                    params_json TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT NOT NULL
                );
                """
            )

    def seed_defaults(self) -> None:
        """Seed main H3C printer and non-RFID Slot 3 initial manual estimate if missing."""
        with self._conn() as con:
            row = con.execute("SELECT id FROM printers WHERE id = 'h3c-main'").fetchone()
            if row is None:
                ip, _ = discover_h3c_lan_ip()
                conf = read_bambu_studio_conf_credentials()
                serial = conf[0] if conf else ""
                con.execute(
                    """
                    INSERT INTO printers (id, name, model, ip, serial, cred_source, custom_access_code, enabled, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                    """,
                    ("h3c-main", "Bambu Lab H3C", "H3C", ip, serial, "bambu_studio_conf", "", utc_now_iso()),
                )

            slot3 = con.execute(
                "SELECT ui_slot FROM manual_spools WHERE printer_id = 'h3c-main' AND ams_id = '32' AND ui_slot = 3"
            ).fetchone()
            if slot3 is None:
                con.execute(
                    """
                    INSERT INTO manual_spools (printer_id, ams_id, ui_slot, remain_g, total_g, color_hex, material, note, updated_at)
                    VALUES ('h3c-main', '32', 3, 379, 1000, '#FFFFFF', 'PETG Basic', ?, ?)
                    """,
                    ("Estimated remaining after NodeStack V19.5.1 P1 (620.54 g used)", utc_now_iso()),
                )

    def list_printers(self, include_secrets: bool = False) -> list[dict[str, Any]]:
        with self._conn() as con:
            rows = con.execute("SELECT * FROM printers ORDER BY created_at ASC").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["enabled"] = bool(item["enabled"])
            item["serial_masked"] = mask_serial(item.get("serial"))
            if not include_secrets:
                item.pop("custom_access_code", None)
                item.pop("serial", None)
            out.append(item)
        return out

    def get_printer(self, printer_id: str, include_secrets: bool = False) -> dict[str, Any] | None:
        with self._conn() as con:
            row = con.execute("SELECT * FROM printers WHERE id = ?", (printer_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["enabled"] = bool(item["enabled"])
        item["serial_masked"] = mask_serial(item.get("serial"))
        if not include_secrets:
            item.pop("custom_access_code", None)
            item.pop("serial", None)
        return item

    def upsert_printer(self, payload: dict[str, Any]) -> dict[str, Any]:
        pid = payload["id"].strip()
        with self._conn() as con:
            con.execute(
                """
                INSERT INTO printers (id, name, model, ip, serial, cred_source, custom_access_code, enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    model=excluded.model,
                    ip=excluded.ip,
                    serial=excluded.serial,
                    cred_source=excluded.cred_source,
                    custom_access_code=CASE
                        WHEN excluded.custom_access_code != '' THEN excluded.custom_access_code
                        ELSE printers.custom_access_code
                    END,
                    enabled=excluded.enabled
                """,
                (
                    pid,
                    payload["name"].strip(),
                    payload["model"].strip().upper(),
                    payload["ip"].strip(),
                    payload.get("serial", "").strip(),
                    payload.get("cred_source", "custom"),
                    payload.get("access_code", "").strip(),
                    1 if payload.get("enabled", True) else 0,
                    utc_now_iso(),
                ),
            )
        rec = self.get_printer(pid, include_secrets=False)
        assert rec is not None
        return rec

    def delete_printer(self, printer_id: str) -> bool:
        with self._conn() as con:
            cur = con.execute("DELETE FROM printers WHERE id = ?", (printer_id,))
            return cur.rowcount > 0

    def get_manual_spools(self, printer_id: str) -> dict[tuple[str, int], dict[str, Any]]:
        with self._conn() as con:
            rows = con.execute(
                "SELECT * FROM manual_spools WHERE printer_id = ?", (printer_id,)
            ).fetchall()
        return {(str(r["ams_id"]), int(r["ui_slot"])): dict(r) for r in rows}

    def set_manual_spool(
        self,
        printer_id: str,
        ams_id: str,
        ui_slot: int,
        remain_g: int,
        total_g: int = 1000,
        color_hex: str | None = None,
        material: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._conn() as con:
            con.execute(
                """
                INSERT INTO manual_spools (printer_id, ams_id, ui_slot, remain_g, total_g, color_hex, material, note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(printer_id, ams_id, ui_slot) DO UPDATE SET
                    remain_g=excluded.remain_g,
                    total_g=excluded.total_g,
                    color_hex=COALESCE(excluded.color_hex, manual_spools.color_hex),
                    material=COALESCE(excluded.material, manual_spools.material),
                    note=COALESCE(excluded.note, manual_spools.note),
                    updated_at=excluded.updated_at
                """,
                (printer_id, str(ams_id), int(ui_slot), int(remain_g), int(total_g), color_hex, material, note, now),
            )
        return self.get_manual_spools(printer_id)[(str(ams_id), int(ui_slot))]

    def record_sample(self, printer_id: str, snap: dict[str, Any]) -> None:
        th = snap.get("thermals") or {}
        job = snap.get("job") or {}
        zones = (((snap.get("ams") or {}).get("units") or [{}])[0]).get("zones") or []
        z0_rh = next((z.get("humidity_pct") for z in zones if z.get("zone_id") == 0), None)
        z1_rh = next((z.get("humidity_pct") for z in zones if z.get("zone_id") == 1), None)
        now_ts = int(time.time())
        cutoff = now_ts - 7 * 86400
        with self._conn() as con:
            con.execute(
                """
                INSERT INTO telemetry_samples (printer_id, ts, bed_c, nozzle_c, chamber_c, zone0_rh, zone1_rh, progress_pct, gcode_state)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    printer_id,
                    now_ts,
                    th.get("bed_c"),
                    th.get("nozzle_c"),
                    th.get("chamber_c"),
                    z0_rh,
                    z1_rh,
                    job.get("progress_pct"),
                    job.get("gcode_state"),
                ),
            )
            con.execute("DELETE FROM telemetry_samples WHERE ts < ?", (cutoff,))

    def get_history(self, printer_id: str, hours: float = 6.0) -> list[dict[str, Any]]:
        since_ts = int(time.time() - max(0.1, hours) * 3600)
        with self._conn() as con:
            rows = con.execute(
                """
                SELECT ts, bed_c, nozzle_c, chamber_c, zone0_rh, zone1_rh, progress_pct, gcode_state
                FROM telemetry_samples
                WHERE printer_id = ? AND ts >= ?
                ORDER BY ts ASC
                LIMIT 1500
                """,
                (printer_id, since_ts),
            ).fetchall()
        return [dict(r) for r in rows]

    def log_audit(
        self,
        printer_id: str,
        action: str,
        params: dict[str, Any],
        payloads: list[dict[str, Any]],
        status: str,
        detail: str = "",
    ) -> dict[str, Any]:
        ts = utc_now_iso()
        with self._conn() as con:
            cur = con.execute(
                """
                INSERT INTO command_audit (printer_id, ts, action, params_json, payload_json, status, detail)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (printer_id, ts, action, json.dumps(params), json.dumps(payloads), status, detail),
            )
            row_id = cur.lastrowid
        return {
            "id": row_id,
            "printer_id": printer_id,
            "ts": ts,
            "action": action,
            "params": params,
            "payloads": payloads,
            "status": status,
            "detail": detail,
        }

    def list_audit(self, printer_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self._conn() as con:
            if printer_id:
                rows = con.execute(
                    "SELECT * FROM command_audit WHERE printer_id = ? ORDER BY id DESC LIMIT ?",
                    (printer_id, limit),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT * FROM command_audit ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["params"] = json.loads(item.pop("params_json"))
            item["payloads"] = json.loads(item.pop("payload_json"))
            out.append(item)
        return out
