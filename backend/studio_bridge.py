"""Read-only bridge into h3c-print-studio (catalog, print-log, 3MF variants, live AMS readiness)."""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

import yaml

from backend.config import STUDIO_ROOT
from backend.protocol.ams_slots import print_slot

DEFAULT_PRODUCT = "nodestack-service-pack-v19"
KNOWN_COLORS = {
    "FFFFFF": "White",
    "000000": "Black",
    "FF671F": "Orange",
    "009639": "Green",
    "7F7E83": "Dark Gray",
}


def require_sliced_plate(path: Path, plate_index: int) -> None:
    """Raise ValueError unless the 3MF carries G-code for the plate; the printer can run nothing else."""
    try:
        with zipfile.ZipFile(path) as zf:
            entries = set(zf.namelist())
    except (OSError, zipfile.BadZipFile) as exc:
        raise ValueError(f"{path.name} is not a readable 3MF file") from exc
    if f"Metadata/plate_{plate_index}.gcode" in entries:
        return
    if any(name.startswith("Metadata/plate_") and name.endswith(".gcode") for name in entries):
        raise ValueError(f"{path.name} has no G-code for plate {plate_index}")
    raise ValueError(f"{path.name} is not sliced. Slice it in Bambu Studio and export the sliced file first")


def require_slot_per_filament(path: Path, plate_index: int, ams_mapping: list[int]) -> None:
    """Raise ValueError unless ams_mapping gives a slot to every filament that the plate's G-code uses."""
    try:
        with zipfile.ZipFile(path) as zf:
            used = StudioBridge._parse_sliced_filaments(zf).get(plate_index, [])
    except (zipfile.BadZipFile, ET.ParseError, KeyError, ValueError) as exc:
        raise ValueError(f"{path.name} has an unreadable filament list") from exc
    for number in (f["id"] for f in used):
        if not 1 <= number <= len(ams_mapping) or ams_mapping[number - 1] < 0:
            raise ValueError(
                f"Plate {plate_index} uses filament {number}, but ams_mapping gives it no slot. "
                "Give one number per filament of the file, -1 if unused"
            )


class StudioBridge:
    """Parses h3c-print-studio catalog, print-log, print plans, and .3mf variants."""

    def __init__(self, studio_root: Path | None = None) -> None:
        self.root = studio_root or STUDIO_ROOT

    def get_catalog(self) -> dict[str, Any]:
        path = self.root / "CATALOG.json"
        if not path.is_file():
            return {"studio": "H3C Print Studio", "studio_configured": False, "product_count": 0, "products": []}
        data = json.loads(path.read_text(encoding="utf-8"))
        data["studio_configured"] = True
        return data

    def get_printers_config(self) -> dict[str, Any]:
        path = self.root / "machine" / "printers.yaml"
        if not path.is_file():
            return {}
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    def get_print_log(self, limit: int = 40) -> list[dict[str, str]]:
        path = self.root / "machine" / "print-log.md"
        if not path.is_file():
            return []
        rows: list[dict[str, str]] = []
        headers = ["date", "product", "fit_pair", "params", "machine_filament", "result", "status"]
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s.startswith("|") or s.startswith("| Ngày") or s.startswith("| :---"):
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) >= 7:
                row = {headers[i]: cells[i].strip("`") for i in range(7)}
                row["raw_status"] = cells[6]
                rows.append(row)
        return rows[:limit]

    def _logged_status_for_plate(self, plate_index: int, is_black_variant: bool, log_rows: list[dict[str, str]]) -> str | None:
        # Match against V19.5.1 production rows in print-log.md
        needle = f"Production P{plate_index}"
        for r in log_rows:
            prod = r.get("product", "")
            if "V19.5.1" in prod and needle in prod:
                if plate_index == 9 and is_black_variant and "Black" in prod:
                    return r.get("status")
                if plate_index != 9:
                    return r.get("status")
        return None

    @staticmethod
    def _inspect_3mf_variants(product_dir: Path) -> list[dict[str, Any]]:
        print_dir = product_dir / "print"
        variants: list[dict[str, Any]] = []
        if not print_dir.is_dir():
            return variants
        for p in sorted(print_dir.rglob("*.3mf")):
            rel = str(p.relative_to(product_dir))
            variants.append({
                "id": p.stem,
                "filename": p.name,
                "rel_path": rel,
                "abs_path": str(p),
                "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                "is_black_drawers": "black-drawers" in p.stem,
                "is_sliced": "sliced" in p.stem,
            })
        return variants

    @staticmethod
    def _parse_3mf_plate_overrides(zf: zipfile.ZipFile) -> tuple[dict[int, str], dict[int, list[str]], dict[int, set[int]]]:
        """Return (plate_names, filament_colors_1idx, plate_object_extruders)."""
        proj_cfg = json.loads(zf.read("Metadata/project_settings.config"))
        colors = [str(c).upper() for c in (proj_cfg.get("filament_colour") or [])]

        root = ET.fromstring(zf.read("Metadata/model_settings.config"))
        obj_extruders: dict[str, int] = {}
        obj_brims: dict[str, str] = {}
        for obj in root.findall("object"):
            oid = obj.attrib.get("id", "")
            ext = next((m.attrib.get("value") for m in obj.findall("metadata") if m.attrib.get("key") == "extruder"), "1")
            brim = next((m.attrib.get("value") for m in obj.findall("metadata") if m.attrib.get("key") == "brim_type"), "")
            obj_extruders[oid] = int(ext) if str(ext).isdigit() else 1
            obj_brims[oid] = brim

        plate_names: dict[int, str] = {}
        plate_exts: dict[int, set[int]] = {}
        plate_brims: dict[int, set[str]] = {}
        for pl in root.findall("plate"):
            pid_str = next((m.attrib.get("value") for m in pl.findall("metadata") if m.attrib.get("key") == "plater_id"), "")
            pname = next((m.attrib.get("value") for m in pl.findall("metadata") if m.attrib.get("key") == "plater_name"), "")
            if not pid_str.isdigit():
                continue
            pid = int(pid_str)
            plate_names[pid] = pname
            exts: set[int] = set()
            brims: set[str] = set()
            for inst in pl.findall("model_instance"):
                oid = next((m.attrib.get("value") for m in inst.findall("metadata") if m.attrib.get("key") == "object_id"), "")
                if oid in obj_extruders:
                    exts.add(obj_extruders[oid])
                if oid in obj_brims and obj_brims[oid]:
                    brims.add(obj_brims[oid])
            plate_exts[pid] = exts
            plate_brims[pid] = brims
        return plate_names, {i + 1: c for i, c in enumerate(colors)}, {"ext": plate_exts, "brim": plate_brims}

    @staticmethod
    def _parse_sliced_filaments(zf: zipfile.ZipFile) -> dict[int, list[dict[str, Any]]]:
        """Return the filaments each plate's G-code uses, or {} when the 3MF is not sliced."""
        if "Metadata/slice_info.config" not in zf.namelist():
            return {}
        used: dict[int, list[dict[str, Any]]] = {}
        for plate in ET.fromstring(zf.read("Metadata/slice_info.config")).findall("plate"):
            index = next((m.attrib.get("value") for m in plate.findall("metadata") if m.attrib.get("key") == "index"), "")
            filaments = [
                {"id": int(f.attrib["id"]), "color": f.attrib["color"], "used_g": float(f.attrib.get("used_g") or 0)}
                for f in plate.findall("filament")
            ]
            if str(index).isdigit() and filaments:
                used[int(index)] = filaments
        return used

    @staticmethod
    def _default_variant(variants: list[dict[str, Any]], plan: dict[str, Any]) -> dict[str, Any] | None:
        """Open the sliced file the print plan names, since the printer can only run a sliced file."""
        named = (plan.get("production") or {}).get("sliced_3mf")
        return (
            next((v for v in variants if v["rel_path"] == named), None)
            or next((v for v in variants if v["is_black_drawers"]), None)
            or (variants[0] if variants else None)
        )

    @staticmethod
    def _ams_mapping(matches: list[dict[str, Any]], filament_count: int) -> list[int] | None:
        """Return the slot number for each filament of the file, -1 where the plate does not use it.

        None means the plate cannot be printed as loaded: a colour is missing or the AMS is unknown.
        """
        if not matches or any(m["print_slot"] is None or not m["filament_id"] for m in matches):
            return None
        mapping = [-1] * max(filament_count, *(m["filament_id"] for m in matches))
        for m in matches:
            mapping[m["filament_id"] - 1] = m["print_slot"]
        return mapping

    @staticmethod
    def _match_ams_readiness(
        color_reqs: list[dict[str, Any]],
        printer_snapshot: dict[str, Any] | None,
    ) -> dict[str, Any]:
        if not printer_snapshot or not (printer_snapshot.get("ams") or {}).get("units"):
            return {"status": "unknown", "matches": []}
        unit = printer_snapshot["ams"]["units"][0]
        trays = unit.get("trays") or []
        matches = []
        worst = "ready"
        for req in color_reqs:
            hex_c = str(req["color"]).upper()
            need_g = float(req.get("grams") or 0)
            cands = [
                t for t in trays
                if t.get("loaded") and str(t.get("color_hex") or "").upper() == hex_c
                and str(t.get("filament_type") or "").upper() == "PETG"
            ]
            # Prefer RFID GFG00 Bambu PETG Basic and slots with enough grams
            cands.sort(key=lambda t: (
                0 if t.get("tray_info_idx") == "GFG00" else 1,
                -(t.get("effective_remain_g") or 0),
            ))
            best = cands[0] if cands else None
            avail_g = best.get("effective_remain_g") if best else 0
            total_color_g = sum(t.get("effective_remain_g") or 0 for t in cands)
            if not cands or (avail_g is not None and total_color_g < need_g):
                status = "insufficient"
                worst = "insufficient"
            elif avail_g is not None and avail_g < need_g:
                status = "needs_refill"
                if worst == "ready":
                    worst = "needs_refill"
            elif avail_g is not None and (avail_g - need_g) < 35:
                status = "low_margin"
                if worst == "ready":
                    worst = "low_margin"
            else:
                status = "ready"
            matches.append({
                "filament_id": req.get("filament_id"),
                "color": hex_c,
                "color_name": KNOWN_COLORS.get(hex_c.lstrip("#"), hex_c),
                "need_g": round(need_g, 2),
                "best_slot": best.get("ui_slot") if best else None,
                "print_slot": print_slot(unit, best) if best else None,
                "best_slot_avail_g": avail_g,
                "total_color_avail_g": total_color_g,
                "status": status,
            })
        return {"status": worst, "matches": matches}

    def get_plates(
        self,
        product_id: str = DEFAULT_PRODUCT,
        variant_id: str | None = None,
        printer_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        product_dir = self.root / "products" / product_id
        plan_path = product_dir / "print" / "h3c-print-plan.json"
        if not self.root.is_dir():
            return {
                "studio_configured": False,
                "product_id": product_id,
                "sku": "",
                "version": "",
                "variants": [],
                "selected_variant": None,
                "plates": [],
            }
        if not plan_path.is_file():
            raise FileNotFoundError(f"No h3c-print-plan.json found for product '{product_id}'")

        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        variants = self._inspect_3mf_variants(product_dir)
        selected_variant = None
        if variant_id:
            selected_variant = next((v for v in variants if v["id"] == variant_id), None)
        if selected_variant is None:
            selected_variant = self._default_variant(variants, plan)

        log_rows = self.get_print_log(limit=50)
        is_black = bool(selected_variant and selected_variant["is_black_drawers"])

        override_names: dict[int, str] = {}
        override_colors: dict[int, str] = {}
        override_meta: dict[str, Any] = {}
        sliced_filaments: dict[int, list[dict[str, Any]]] = {}
        if selected_variant and Path(selected_variant["abs_path"]).is_file():
            try:
                with zipfile.ZipFile(selected_variant["abs_path"], "r") as zf:
                    sliced_filaments = self._parse_sliced_filaments(zf)
                    override_names, override_colors, override_meta = self._parse_3mf_plate_overrides(zf)
            except Exception:
                pass

        sliced_plates = (plan.get("production") or {}).get("sliced_plates") or []
        plates: list[dict[str, Any]] = []
        for sp in sliced_plates:
            pidx = int(sp["plate_index"])
            name = override_names.get(pidx, sp["name"])
            color_reqs: list[dict[str, Any]] = []
            # If black-drawers variant swapped single-color P6-P9 to extruder 3 (#000000)
            exts = (override_meta.get("ext") or {}).get(pidx)
            if is_black and exts == {3}:
                total_w = float(sp.get("weight_grams") or 0)
                if pidx == 9:
                    total_w = 267.49
                color_reqs = [{"filament_id": 3, "color": "#000000", "grams": total_w}]
            else:
                for f in sliced_filaments.get(pidx) or sp.get("filaments") or []:
                    color_reqs.append({
                        "filament_id": f.get("id"), "color": str(f["color"]).upper(), "grams": float(f["used_g"]),
                    })

            brims = (override_meta.get("brim") or {}).get(pidx) or set()
            readiness = self._match_ams_readiness(color_reqs, printer_snapshot)
            plates.append({
                "plate_index": pidx,
                "name": name,
                "mode": sp.get("mode"),
                "prediction_seconds": sp.get("prediction_seconds"),
                "prediction_human": "8h 17m 00s" if (is_black and pidx == 9) else sp.get("prediction_human"),
                "weight_grams": 267.49 if (is_black and pidx == 9) else sp.get("weight_grams"),
                "colors": [{"color": c["color"], "grams": c["grams"]} for c in color_reqs],
                "brim": ", ".join(sorted(brims)) if brims else "no_brim",
                "logged_status": self._logged_status_for_plate(pidx, is_black, log_rows),
                "readiness": readiness,
                "ams_mapping": self._ams_mapping(readiness["matches"], len(override_colors)),
                "thumb_url": f"/api/studio/plate-thumb?product={product_id}&variant={selected_variant['id'] if selected_variant else ''}&plate={pidx}",
            })

        return {
            "product_id": product_id,
            "sku": plan.get("sku"),
            "version": plan.get("version"),
            "variants": variants,
            "selected_variant": selected_variant,
            "plates": plates,
        }

    def find_printable_file(self, product_id: str, variant_id: str, plate_index: int) -> Path:
        """Return the exact 3MF to print. Unlike get_plates, never falls back to another variant."""
        variants: list[dict[str, Any]] = []
        if product_id not in {"", ".", ".."} and Path(product_id).name == product_id:
            variants = self._inspect_3mf_variants(self.root / "products" / product_id)
        variant = next((v for v in variants if v["id"] == variant_id), None)
        if variant is None:
            raise FileNotFoundError(f"3MF variant '{variant_id}' not found for product '{product_id}'")
        path = Path(variant["abs_path"])
        require_sliced_plate(path, plate_index)
        return path

    def get_plate_thumbnail(
        self, product_id: str, plate_index: int, variant_id: str | None = None
    ) -> bytes | None:
        product_dir = self.root / "products" / product_id
        variants = self._inspect_3mf_variants(product_dir)
        target = next((v for v in variants if v["id"] == variant_id), None) if variant_id else None
        if target is None and variants:
            target = variants[0]
        if target is None:
            return None
        try:
            with zipfile.ZipFile(target["abs_path"], "r") as zf:
                entry = f"Metadata/plate_{plate_index}.png"
                if entry in zf.namelist():
                    return zf.read(entry)
        except Exception:
            return None
        return None

    def find_cover_for_job(
        self, current_file: str | None, gcode_file: str | None
    ) -> bytes | None:
        """Resolve embedded plate PNG from h3c-print-studio .3mf matching an active printer job."""
        haystack = f"{current_file or ''} {gcode_file or ''}".strip()
        if not haystack:
            return None

        plate_num: int | None = None
        m_plate = re.search(r"plate_(\d+)\.gcode", haystack, re.IGNORECASE)
        if m_plate:
            plate_num = int(m_plate.group(1))
        else:
            m_p = re.search(r"_P(\d+)\b", haystack, re.IGNORECASE)
            if m_p:
                plate_num = int(m_p.group(1))
        if plate_num is None:
            return None

        products_dir = self.root / "products"
        if not products_dir.is_dir():
            return None

        candidates = list(products_dir.glob("*/print/**/*.3mf"))
        # Prefer longest stem match appearing in current_file (e.g. ...-black-drawers before base)
        matched = [p for p in candidates if p.stem.lower() in haystack.lower()]
        matched.sort(key=lambda p: len(p.stem), reverse=True)
        for mf in matched:
            try:
                with zipfile.ZipFile(mf, "r") as zf:
                    entry = f"Metadata/plate_{plate_num}.png"
                    if entry in zf.namelist():
                        return zf.read(entry)
            except Exception:
                continue
        return None

