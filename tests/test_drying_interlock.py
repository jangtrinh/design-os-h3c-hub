"""The PLA drying interlock, driven the way the web UI, the CLI and a real printer link reach it."""
from __future__ import annotations

import pytest

DRYER_SLOT = 5  # tray id 5 = UI slot 6, in the two-slot zone that the AMS 3H heats
STORAGE_SLOT = 3  # tray id 3 = UI slot 4, in the seven-slot zone


def _put_pla(report, tray_id, **fields):
    tray = report["ams"]["ams"][0]["tray"][tray_id]
    tray.update({"tray_type": "PLA", "tray_sub_brands": "PLA Basic", "tray_info_idx": "GFA00", **fields})
    return report


def _dry(hub, **params):
    return hub.command("ams_drying", {"ams_id": 32, "temp_c": 65, "duration_hours": 8, "mode": 1, **params})


def _assert_blocked(hub, response, status=422):
    assert hub.link.commands == []
    assert response.status_code == status, response.text


def test_petg_everywhere_still_dries(make_hub, full_report):
    hub = make_hub(full_report)
    assert _dry(hub, zone_id=1).status_code == 200
    assert hub.link.commands[0]["print"]["temp"] == 65


@pytest.mark.parametrize("zone_id", [0, 1, 7, None])
def test_pla_in_the_heated_zone_blocks_whatever_zone_was_asked_for(make_hub, full_report, zone_id):
    hub = make_hub(_put_pla(full_report, DRYER_SLOT))
    params = {} if zone_id is None else {"zone_id": zone_id}
    response = _dry(hub, **params)
    _assert_blocked(hub, response)
    assert "Slot 6" in response.json()["detail"]["message"]


def test_pla_outside_the_heated_zone_does_not_block_that_zone(make_hub, full_report):
    hub = make_hub(_put_pla(full_report, STORAGE_SLOT))
    assert _dry(hub, zone_id=0).status_code == 200


def test_partial_ams_report_does_not_hide_the_spools(make_hub, full_report):
    hub = make_hub(_put_pla(full_report, DRYER_SLOT))
    hub.link.report({"command": "push_status", "msg": 1, "ams": {"ams": [{"id": "32", "temp": "41.0"}]}})
    hub.link.report({
        "command": "push_status",
        "msg": 1,
        "ams": {"ams": [{"id": "32", "tray": [{"id": "0", "remain": 40}], "zone_info": [{"zone_id": 0, "temp": 41}]}]},
    })
    unit = hub.api.get("/api/printers/lab/state").json()["printer"]["ams"]["units"][0]
    assert len(unit["trays"]) == 9 and len(unit["zones"]) == 2
    assert unit["trays"][0]["remain_pct"] == 40 and unit["trays"][0]["filament_type"] == "PETG"
    _assert_blocked(hub, _dry(hub, zone_id=0))


def test_emptied_slot_stops_blocking(make_hub, full_report):
    hub = make_hub(_put_pla(full_report, DRYER_SLOT))
    hub.link.report({"command": "push_status", "msg": 1, "ams": {"ams": [{"id": "32", "tray": [{"id": "5", "state": 8}]}]}})
    assert _dry(hub, zone_id=0).status_code == 200


@pytest.mark.parametrize("state", [3, 11, 15])
def test_state_change_of_a_loaded_spool_keeps_what_is_known_about_it(make_hub, full_report, state):
    hub = make_hub(_put_pla(full_report, DRYER_SLOT, tag_uid="A1B2C3D4E5F60708"))
    hub.store.set_manual_spool("lab", "32", DRYER_SLOT + 1, remain_g=500, material="PETG")
    hub.link.report({
        "command": "push_status", "msg": 1, "ams": {"ams": [{"id": "32", "tray": [{"id": "5", "state": state}]}]},
    })
    _assert_blocked(hub, _dry(hub, zone_id=0))


def test_state_change_of_a_wide_spool_keeps_what_is_known_about_it(make_hub, full_report):
    full_report["vir_slot"] = [{"id": str(255 - DRYER_SLOT), "tray_type": "PLA", "state": 257}]
    full_report["ams"]["ams"][0]["tray"][DRYER_SLOT] = {"id": str(DRYER_SLOT), "state": 8}
    hub = make_hub(full_report)
    hub.store.set_manual_spool("lab", "32", DRYER_SLOT + 1, remain_g=500, material="PETG")
    hub.link.report({"command": "push_status", "msg": 1, "vir_slot": [{"id": str(255 - DRYER_SLOT), "state": 257}]})
    _assert_blocked(hub, _dry(hub, zone_id=0))
    hub.link.report({"command": "push_status", "msg": 1, "vir_slot": [{"id": str(255 - DRYER_SLOT), "state": 256}]})
    assert _dry(hub, zone_id=0).status_code == 200


@pytest.mark.parametrize("zone_info", [None, []])
def test_wide_spool_counts_when_the_rack_reports_no_zones(make_hub, full_report, zone_info):
    unit = full_report["ams"]["ams"][0]
    unit["zone_info"] = zone_info
    unit["tray"][DRYER_SLOT] = {"id": str(DRYER_SLOT), "state": 8}
    full_report["vir_slot"] = [{"id": str(255 - DRYER_SLOT), "tray_type": "PLA", "state": 257}]
    _assert_blocked(hub := make_hub(full_report), _dry(hub))


def test_an_empty_wide_slot_does_not_stand_in_for_an_unreported_tray(make_hub, full_report):
    trays = full_report["ams"]["ams"][0]["tray"]
    full_report["ams"]["ams"][0]["tray"] = [t for t in trays if t["id"] != str(DRYER_SLOT)]
    full_report["vir_slot"] = [{"id": str(255 - DRYER_SLOT), "state": 256}]
    hub = make_hub(full_report)
    response = _dry(hub, zone_id=0)
    _assert_blocked(hub, response)
    assert "Slot 6 (not reported)" in response.json()["detail"]["message"]


def test_an_empty_wide_slot_does_not_inherit_an_outdated_hand_typed_material(make_hub, full_report):
    full_report["ams"]["ams"][0]["tray"][DRYER_SLOT].update({"tray_type": "PETG", "tag_uid": "A1B2C3D4E5F60708"})
    full_report["vir_slot"] = [{"id": str(255 - DRYER_SLOT)}]
    hub = make_hub(full_report)
    hub.store.set_manual_spool("lab", "32", DRYER_SLOT + 1, remain_g=500, material="PLA")
    assert _dry(hub, zone_id=0).status_code == 200


@pytest.mark.parametrize("filament_id", ["GFS02", "GFS05", "GFA00"])
def test_a_pla_filament_id_counts_whatever_type_is_reported(make_hub, full_report, filament_id):
    fields = {"tray_type": "Support", "tray_sub_brands": "", "tray_info_idx": filament_id}
    hub = make_hub(_put_pla(full_report, DRYER_SLOT, **fields))
    _assert_blocked(hub, _dry(hub, zone_id=0))


def test_support_material_for_pla_counts_as_pla(make_hub, full_report):
    hub = make_hub(_put_pla(full_report, DRYER_SLOT, tray_type="Support for PLA", tray_sub_brands="", tray_info_idx=""))
    _assert_blocked(hub, _dry(hub, zone_id=0))


def test_cleared_alerts_and_removed_units_do_not_linger(make_hub, full_report):
    full_report["hms"] = [{"attr": 0x07000100, "code": 0x00020001}]
    hub = make_hub(full_report)
    assert len(hub.api.get("/api/printers/lab/state").json()["printer"]["hms"]) == 1
    hub.link.report({"command": "push_status", "msg": 1, "hms": []})
    assert hub.api.get("/api/printers/lab/state").json()["printer"]["hms"] == []
    hub.link.report({**full_report, "ams": {"ams": []}})
    assert hub.api.get("/api/printers/lab/state").json()["printer"]["ams"]["units"] == []


def test_wide_spool_reported_as_virtual_slot_counts(make_hub, full_report):
    full_report["vir_slot"] = [{"id": str(255 - DRYER_SLOT), "tray_type": "PLA", "tray_color": "FFFFFFFF", "state": 257}]
    trays = full_report["ams"]["ams"][0]["tray"]
    trays[DRYER_SLOT] = {"id": str(DRYER_SLOT), "state": 8}
    hub = make_hub(full_report)
    response = _dry(hub, zone_id=0)
    _assert_blocked(hub, response)
    assert "Slot 6" in response.json()["detail"]["message"]


def test_material_typed_by_hand_counts_when_the_spool_has_no_tag(make_hub, full_report):
    full_report["ams"]["ams"][0]["tray"][DRYER_SLOT] = {
        "id": str(DRYER_SLOT), "tray_type": "", "tray_color": "FFFFFFFF", "tag_uid": "0" * 16,
    }
    hub = make_hub(full_report)
    hub.store.set_manual_spool("lab", "32", DRYER_SLOT + 1, remain_g=500, material="PLA Matte")
    response = _dry(hub, zone_id=0)
    _assert_blocked(hub, response)
    assert "PLA Matte" in response.json()["detail"]["message"]


def test_spool_of_unknown_material_blocks_until_overridden(make_hub, full_report):
    full_report["ams"]["ams"][0]["tray"][DRYER_SLOT] = {"id": str(DRYER_SLOT), "state": 9}
    hub = make_hub(full_report)
    response = _dry(hub, zone_id=0)
    _assert_blocked(hub, response)
    assert "unknown filament" in response.json()["detail"]["message"]
    assert _dry(hub, zone_id=0, force_override=True).status_code == 200


@pytest.mark.parametrize("params", [{"zone_id": 0}, {}])
def test_heated_slot_missing_from_the_report_blocks(make_hub, full_report, params):
    trays = full_report["ams"]["ams"][0]["tray"]
    trays[:] = [t for t in trays if str(t["id"]) != str(DRYER_SLOT)]
    hub = make_hub(full_report)
    response = _dry(hub, **params)
    _assert_blocked(hub, response)
    assert "Slot 6 (not reported)" in response.json()["detail"]["message"]


@pytest.mark.parametrize(
    ("spool", "label"),
    [
        ({"state": 257}, "unknown filament"),
        ({"tray_info_idx": "GFA00"}, "PLA GFA00"),
        ({"tray_info_idx": "P1234567", "state": 257}, "unknown filament P1234567"),
    ],
)
def test_wide_spool_without_a_type_counts(make_hub, full_report, spool, label):
    full_report["vir_slot"] = [{"id": str(255 - DRYER_SLOT), **spool}]
    full_report["ams"]["ams"][0]["tray"][DRYER_SLOT] = {"id": str(DRYER_SLOT), "state": 8}
    hub = make_hub(full_report)
    response = _dry(hub, zone_id=0)
    _assert_blocked(hub, response)
    assert f"Slot 6 ({label})" in response.json()["detail"]["message"]


def test_wide_spool_typed_by_hand_as_petg_is_accepted(make_hub, full_report):
    full_report["vir_slot"] = [{"id": str(255 - DRYER_SLOT), "state": 257}]
    full_report["ams"]["ams"][0]["tray"][DRYER_SLOT] = {"id": str(DRYER_SLOT), "state": 8}
    hub = make_hub(full_report)
    hub.store.set_manual_spool("lab", "32", DRYER_SLOT + 1, remain_g=500, material="PETG")
    assert _dry(hub, zone_id=0).status_code == 200


@pytest.mark.parametrize(
    ("filament_id", "status"),
    [("P1234567", 422), ("GFL77", 422), ("GFS02", 422), ("GFL03", 422), ("GFG00", 200), ("GFL99", 422), ("GFB99", 200)],
)
def test_filament_id_alone_must_be_a_known_safe_one(make_hub, full_report, filament_id, status):
    full_report["ams"]["ams"][0]["tray"][DRYER_SLOT] = {
        "id": str(DRYER_SLOT), "state": 9, "tray_info_idx": filament_id,
    }
    hub = make_hub(full_report)
    assert _dry(hub, zone_id=0).status_code == status
    assert len(hub.link.commands) == (1 if status == 200 else 0)


def test_unit_the_printer_never_reported_blocks(make_hub, full_report):
    hub = make_hub(full_report)
    _assert_blocked(hub, _dry(hub, ams_id=0))


@pytest.mark.parametrize("value", ["false", "0", 0, None])
def test_override_needs_a_real_true(make_hub, full_report, value):
    hub = make_hub(_put_pla(full_report, DRYER_SLOT))
    _assert_blocked(hub, _dry(hub, force_override=value))


def test_override_true_still_works(make_hub, full_report):
    hub = make_hub(_put_pla(full_report, DRYER_SLOT))
    assert _dry(hub, force_override=True).status_code == 200


@pytest.mark.parametrize(
    "params",
    [
        {"temp_c": 50, "cooling_temp_c": 300},
        {"temp_c": 50, "cooling_temp_c": 60},
        {"mode": 2},
        {"force_override": "maybe"},
    ],
)
def test_out_of_range_drying_requests_are_rejected(make_hub, full_report, params):
    hub = make_hub(full_report)
    _assert_blocked(hub, _dry(hub, **params), status=400)


def test_ams_2_pro_is_capped_at_its_own_limit(make_hub, full_report):
    unit = full_report["ams"]["ams"][0]
    unit.update({"id": "0", "info": "1003"})
    unit.pop("zone_info")
    unit["tray"] = unit["tray"][:4]
    hub = make_hub(full_report)
    _assert_blocked(hub, _dry(hub, ams_id=0, temp_c=70), status=400)
    assert _dry(hub, ams_id=0, temp_c=65).status_code == 200


def test_cold_extrusion_blocks_when_the_temperature_is_unknown(make_hub, full_report):
    full_report["device"].pop("extruder")
    hub = make_hub(full_report)
    _assert_blocked(hub, hub.command("extrude_retract", {"distance_mm": 10}))


def test_text_false_turns_things_off(make_hub, full_report):
    hub = make_hub(full_report)
    assert hub.command("chamber_light", {"on": "false"}).status_code == 200
    assert hub.link.commands[0]["system"]["led_mode"] == "off"
