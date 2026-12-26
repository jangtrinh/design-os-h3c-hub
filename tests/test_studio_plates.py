"""The Queue: which 3MF it opens first, and which AMS slot each colour of a plate is printed from."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import zipfile

import pytest

from backend.protocol.ams_slots import check_slots_exist
from backend.studio_bridge import StudioBridge

WHITE, ORANGE, BLACK = "#FFFFFF", "#FF671F", "#000000"


def _filament(number: int, color: str, grams: float = 50.0) -> dict[str, Any]:
    return {"id": number, "type": "PETG", "color": color, "used_g": grams}


def _write_3mf(path: Path, sliced: dict[int, list[dict[str, Any]]] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("Metadata/project_settings.config", json.dumps({"filament_colour": [WHITE, ORANGE, BLACK]}))
        zf.writestr("Metadata/model_settings.config", "<config/>")
        if sliced is None:
            return
        plates = ""
        for index, filaments in sliced.items():
            zf.writestr(f"Metadata/plate_{index}.gcode", "G28\n")
            used = "".join(
                f'<filament id="{f["id"]}" type="PETG" color="{f["color"]}" used_m="1" used_g="{f["used_g"]}"/>' for f in filaments
            )
            plates += f'<plate><metadata key="index" value="{index}"/>{used}</plate>'
        zf.writestr("Metadata/slice_info.config", f"<config>{plates}</config>")


PLAN = {
    1: [_filament(1, WHITE)],
    2: [_filament(3, BLACK)],
    3: [_filament(1, WHITE), _filament(3, BLACK)],
    4: [_filament(2, ORANGE)],
}


@pytest.fixture
def studio(tmp_path: Path) -> StudioBridge:
    print_dir = tmp_path / "products" / "demo" / "print"
    _write_3mf(print_dir / "fit-test" / "demo-fit-test-sliced.3mf", {1: [_filament(2, ORANGE, 5.0)]})
    _write_3mf(print_dir / "production" / "demo-black-drawers.3mf")
    _write_3mf(print_dir / "production" / "demo-spare-sliced.3mf", PLAN)
    _write_3mf(print_dir / "production" / "demo-xl-sliced.3mf", PLAN)
    _write_3mf(print_dir / "production" / "demo-xl.3mf")
    _write_plan(tmp_path, "print/production/demo-xl-sliced.3mf")
    return StudioBridge(tmp_path)


def _write_plan(root: Path, sliced_3mf: str | None) -> None:
    plates = [{"plate_index": i, "name": f"P{i}", "weight_grams": 50.0, "filaments": f} for i, f in PLAN.items()]
    plan = {"production": {"sliced_plates": plates, **({"sliced_3mf": sliced_3mf} if sliced_3mf else {})}}
    (root / "products" / "demo" / "print" / "h3c-print-plan.json").write_text(json.dumps(plan))


def _loaded(unit_id: int = 32, **slots: str) -> dict[str, Any]:
    trays = [
        {"ui_slot": int(name[1:]), "loaded": True, "color_hex": color, "filament_type": "PETG", "effective_remain_g": 900}
        for name, color in slots.items()
    ]
    return {"ams": {"units": [{"unit_id_int": unit_id, "trays": trays}]}}


def _mappings(result: dict[str, Any]) -> dict[int, list[int] | None]:
    return {plate["plate_index"]: plate["ams_mapping"] for plate in result["plates"]}


def test_the_sliced_file_named_by_the_plan_opens_first(studio):
    assert studio.get_plates("demo")["selected_variant"]["id"] == "demo-xl-sliced"
    assert studio.get_plates("demo", "demo-xl")["selected_variant"]["id"] == "demo-xl"


@pytest.mark.parametrize("named", [None, "print/production/missing-sliced.3mf"])
def test_without_a_named_sliced_file_the_choice_is_unchanged(studio, named):
    _write_plan(studio.root, named)
    assert studio.get_plates("demo")["selected_variant"]["id"] == "demo-black-drawers"


def test_each_filament_of_the_file_gets_its_own_entry(studio):
    result = studio.get_plates("demo", printer_snapshot=_loaded(s2=BLACK, s4=ORANGE, s6=WHITE))
    assert _mappings(result) == {1: [33, -1, -1], 2: [-1, -1, 29], 3: [33, -1, 29], 4: [-1, 31, -1]}


def test_a_colour_that_is_not_loaded_has_no_mapping(studio):
    result = studio.get_plates("demo", printer_snapshot=_loaded(s6=WHITE))
    assert _mappings(result) == {1: [33, -1, -1], 2: None, 3: None, 4: None}
    assert [m["best_slot"] for m in result["plates"][2]["readiness"]["matches"]] == [6, None]


@pytest.mark.parametrize("snapshot", [None, {"ams": {"units": []}}])
def test_an_unknown_ams_has_no_mapping(studio, snapshot):
    assert set(map(str, _mappings(studio.get_plates("demo", printer_snapshot=snapshot)).values())) == {"None"}


def test_a_chosen_sliced_file_is_matched_by_its_own_filaments(studio):
    result = studio.get_plates("demo", "demo-fit-test-sliced", _loaded(s1=WHITE, s4=ORANGE))
    first = result["plates"][0]
    assert first["colors"] == [{"color": ORANGE, "grams": 5.0}]
    assert first["ams_mapping"] == [-1, 31, -1]


@pytest.mark.parametrize(("unit_id", "expected"), [(0, 1), (1, 5), (16, 25), (32, 29), (33, 38)])
def test_slots_are_numbered_by_ams_unit(studio, unit_id, expected):
    """The numbers of DevAms::GetTrayId in Bambu Studio."""
    result = studio.get_plates("demo", printer_snapshot=_loaded(unit_id, s2=BLACK))
    assert _mappings(result)[2] == [-1, -1, expected]


def test_an_ams_unit_with_unknown_numbering_has_no_mapping(studio):
    assert _mappings(studio.get_plates("demo", printer_snapshot=_loaded(128, s1=BLACK)))[2] is None


@pytest.mark.parametrize("trays", [[], [{"ui_slot": 1}]])
def test_slots_are_not_judged_next_to_a_unit_with_unknown_numbering(trays):
    regular = {"unit_id_int": 0, "trays": [{"ui_slot": 1}]}
    with pytest.raises(ValueError, match="slot 16"):
        check_slots_exist([16], {"ams": {"units": [regular]}})
    check_slots_exist([16], {"ams": {"units": [regular, {"unit_id_int": 128, "trays": trays}]}})
