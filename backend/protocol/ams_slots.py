"""Number AMS slots the way a print command does."""
from __future__ import annotations

from typing import Any

from backend.protocol.constants import WIDE_SPOOL_IDS

# First slot number of each AMS unit id, from DevAms::GetTrayId in Bambu Studio. Units 0-3 are the
# regular AMS, 16 the AMS Lite of an A2L, 32 the AMS 3H and 33 the AMS 3P. The AMS HT is left out:
# Bambu Studio numbers it two ways.
_FIRST_SLOT = {0: 0, 1: 4, 2: 8, 3: 12, 16: 24, 32: 28, 33: 37}
_EXTERNAL_SPOOLS = {254, 255, *WIDE_SPOOL_IDS}


def print_slot(unit: dict[str, Any], tray: dict[str, Any]) -> int | None:
    """Return the ams_mapping number of a tray, or None when it is not known."""
    first = _FIRST_SLOT.get(unit.get("unit_id_int", -1))
    ui_slot = tray.get("ui_slot")
    return None if first is None or not ui_slot else first + ui_slot - 1


def check_slots_exist(ams_mapping: list[int], snapshot: dict[str, Any]) -> None:
    """Raise ValueError if ams_mapping names a slot that the printer did not report."""
    units = (snapshot.get("ams") or {}).get("units") or []
    slots = [print_slot(unit, tray) for unit in units for tray in unit.get("trays") or []]
    if not slots or None in slots or any(unit.get("unit_id_int") not in _FIRST_SLOT for unit in units):
        return
    wrong = [n for n in ams_mapping if n != -1 and n not in slots and n not in _EXTERNAL_SPOOLS]
    if wrong:
        raise ValueError(
            f"ams_mapping names slot {wrong[0]}, which this printer does not have. "
            f"Give one number per filament of the file, -1 if unused. Its slots are {', '.join(map(str, slots))}"
        )
