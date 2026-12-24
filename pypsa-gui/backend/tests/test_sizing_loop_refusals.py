"""The sizing loop's `commercial` refusal (GK A, #1711; AS-20): the loop applies the import tariff per solve, as
the project solve does, so it admits the keys with no effect on the LP and a tariff whose LP terms are per-hour
energy adders; it refuses anything else by name."""

from __future__ import annotations

import json
import pathlib

import pytest

from services.adequacy.sizing_loop_runner import (
    COMMERCIAL_APPLIED_KEYS,
    COMMERCIAL_NO_LP_KEYS,
    refusals,
)

TEMPLATES = pathlib.Path(__file__).resolve().parent.parent / "project_templates"


class _Cfg:
    island_constraints = False
    fixed_sizes = "off"

    def __init__(self, commercial):
        self.commercial = commercial


def _lines(commercial) -> list[str]:
    return refusals(_Cfg(commercial))


def test_a_block_with_only_the_lp_free_keys_is_admitted():
    block = {
        "poc_link": "grid_import",
        "site_party": "site",
        "timezone": "UTC",
        "value_flows": {"asset_owners": []},
        "import_tariff": None,
        "contracts": [],
        "group_members": [],
        "export_link": None,
    }
    assert _lines(block) == []
    assert _lines(None) == [] and _lines({}) == []


@pytest.mark.parametrize(
    "key,value",
    [
        ("import_price_ref", {"id": "p"}),
        ("export_price_ref", {"id": "p"}),
        ("connection", {"id": "agreement"}),
        ("contracts", [{"id": "ppa"}]),
        ("group_contract", {"id": "g"}),
        ("group_cap_mw", 10.0),
        ("demand_items", [{"id": "d"}]),
        ("power_factor", 0.9),
        ("a_key_added_later", 1),
    ],
)
def test_any_other_truthy_key_refuses(key, value):
    lines = _lines({"poc_link": "grid_import", "value_flows": {"x": 1}, key: value})
    assert len(lines) == 1 and "commercial bindings" in lines[0]


def test_the_allowlist_is_exactly_the_keys_without_an_lp_effect_and_the_tariff_the_loop_applies():
    assert COMMERCIAL_NO_LP_KEYS == {
        "co2_price",
        "poc_link",
        "reference_purchases",
        "site_party",
        "timezone",
        "value_flows",
    }
    assert COMMERCIAL_APPLIED_KEYS == {
        "import_tariff",
        "import_tariff_id",
        "import_tariff_ref",
    }


def _tariff(*items) -> dict:
    return {
        "poc_link": "grid_import",
        "timezone": "UTC",
        "import_tariff": {
            "id": "t",
            "name": "t",
            "jurisdiction": "DE",
            "valid_from": "2027-01-01",
            "items": list(items),
        },
    }


ENERGY = {
    "id": "network_energy",
    "kind": "energy",
    "unit": "per_kwh",
    "periods": [
        {"name": "day", "rate": 0.035, "start_hour": 8, "end_hour": 20},
        {"name": "night", "rate": 0.020},
    ],
}


def test_an_energy_only_tariff_is_admitted():
    assert _lines(_tariff(ENERGY)) == []
    assert _lines({**_tariff(ENERGY), "import_tariff_id": "t"}) == []


@pytest.mark.parametrize(
    "item, named",
    [
        (
            {
                "id": "peak",
                "kind": "demand",
                "unit": "per_kw_month",
                "periods": [{"name": "all", "rate": 5.0}],
            },
            "demand charges (peak)",
        ),
        (
            {
                "id": "tiered",
                "kind": "energy",
                "unit": "per_kwh",
                "tiers": [
                    {"threshold": 0, "rate": 0.03},
                    {"threshold": 1000, "rate": 0.05},
                ],
                "periods": [{"name": "all", "rate": 0.0}],
            },
            "tiered energy rates (tiered)",
        ),
        (
            {
                "id": "cap",
                "kind": "capacity",
                "unit": "per_kw_year",
                "measured_on": "peak_import",
                "periods": [{"name": "all", "rate": 20.0}],
            },
            "capacity charges (cap)",
        ),
    ],
)
def test_a_tariff_item_the_reduced_year_cannot_carry_is_refused_by_name(item, named):
    lines = _lines(_tariff(ENERGY, item))
    assert len(lines) == 1 and named in lines[0], lines


def test_a_tariff_that_does_not_validate_is_refused():
    lines = _lines(
        {
            "poc_link": "grid_import",
            "import_tariff": {"items": [{"id": "network_energy"}]},
        }
    )
    assert len(lines) == 1 and "cannot be read" in lines[0]


def test_the_single_year_dc_template_ships_its_tariff_and_is_admitted():
    cfg = json.loads((TEMPLATES / "eh_datacenter" / "solver_config.json").read_text())
    assert [i["kind"] for i in cfg["commercial"]["import_tariff"]["items"]] == [
        "energy"
    ]
    assert cfg["commercial"]["value_flows"]["tariff_payees"] == []
    assert _lines(cfg["commercial"]) == []


def test_the_staged_dc_templates_energy_tariff_is_admitted():
    cfg = json.loads(
        (TEMPLATES / "eh_datacenter_staged" / "solver_config.json").read_text()
    )
    assert cfg["commercial"]["import_tariff"]
    assert _lines(cfg["commercial"]) == []


@pytest.mark.parametrize(
    "commercial", [[{"import_tariff": 1}], ("poc_link",), object()]
)
def test_a_truthy_commercial_that_is_not_a_dict_refuses(commercial):
    lines = _lines(commercial)
    assert len(lines) == 1 and "commercial bindings" in lines[0]
