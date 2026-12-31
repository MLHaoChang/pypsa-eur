"""Run-start rules and a source tripwire for unclassified warnings."""

from __future__ import annotations

import ast
from copy import deepcopy
from pathlib import Path

import pytest

from routers.projects import _TEMPLATE_DEFAULT_NAMES
from services import finding_kinds as F
from services import flow_service

SERVICES = Path(__file__).resolve().parents[1] / "services"


def _item(code="line_loss_high", *, severity="warning", value=12, **fields):
    return {
        "code": code,
        "severity": severity,
        "target": {"section": "connection", "entity": "line 1"},
        "_value": value,
        **fields,
    }


def test_error_kind_takes_precedence_over_warning_classification():
    assert F.kind_of(_item("assumed_default", severity="error")) == F.MISSING_OR_WRONG


def test_unknown_warning_is_reported_and_requires_confirmation():
    code = "brand_new_warning"
    warning = _item(code)
    assert F.kind_of(warning) == F.UNUSUAL
    assert set(
        F.unknown_codes([warning, _item(severity="error"), _item("assumed_default")])
    ) == {code}
    verdict = F.start_verdict([warning], None)
    assert not verdict["start"]
    assert verdict["newly_appeared"] == verdict["to_confirm"]


@pytest.mark.parametrize(
    "code",
    [
        "line_loss_high",
        "reserve_margin_myopic_report_is_partial",
        "assumed_range_unreadable",
        "myopic_sclopf_cost",
        "sclopf_large_contingency_set",
    ],
)
def test_unusual_findings_cover_outliers_partial_results_and_costs(code):
    assert F.kind_of(_item(code)) == F.UNUSUAL


def test_assumed_values_and_notes_never_stop_start():
    items = [_item(f"assumed_run_grid_price_{index}") for index in range(100)]
    items.extend(
        [
            _item("asset_build_year_assumed"),
            _item("study_chain_unreadable"),
            _item("future_note", severity="info"),
        ]
    )
    assert all(F.kind_of(item) == F.ASSUMED for item in items)
    assert F.start_verdict(items, None) == {
        "start": True,
        "blocked_by": [],
        "to_confirm": [],
        "newly_appeared": [],
    }


@pytest.mark.parametrize(
    "code",
    [
        "generator_p_nom_invalid",
        "fuel_curve_invalid",
        "nonfinite_cost_partial_coverage",
    ],
)
def test_a_switched_off_part_warning_is_a_note_but_the_same_error_blocks(code):
    warning = _item(code)
    error = {**warning, "severity": "error"}
    assert F.kind_of(warning) == F.ASSUMED
    assert F.start_verdict([warning], None)["start"]
    assert F.start_verdict([error], None)["blocked_by"] == [error]


def test_only_unacknowledged_in_scope_unusual_items_are_confirmed_in_order():
    first = _item("myopic_sclopf_cost")
    second = _item("line_loss_high")
    items = [
        first,
        _item("p_max_pu_above_one", acknowledged=True),
        _item("myopic_sclopf_cost", in_scope=False),
        _item("assumed_default"),
        second,
    ]
    before = deepcopy(items)
    confirmations = F.to_confirm(items)
    assert confirmations == [
        {**first, "value_hash": flow_service._ack_hash(first)},
        {**second, "value_hash": flow_service._ack_hash(second)},
    ]
    assert items == before


def test_new_warning_stops_start_even_after_the_existing_warning_was_seen():
    old, new = _item(), _item("myopic_sclopf_cost")
    old_confirmation, new_confirmation = F.to_confirm([old, new])
    seen = {old_confirmation["value_hash"], "unrelated hash"}
    assert F.start_verdict([old, new], seen) == {
        "start": False,
        "blocked_by": [],
        "to_confirm": [old_confirmation, new_confirmation],
        "newly_appeared": [new_confirmation],
    }
    seen.add(new_confirmation["value_hash"])
    assert F.start_verdict([old, new], seen) == {
        "start": True,
        "blocked_by": [],
        "to_confirm": [old_confirmation, new_confirmation],
        "newly_appeared": [],
    }


def test_a_value_change_requires_confirmation_again():
    original = _item(value=12)
    changed = _item(value=24)
    original_confirmation, changed_confirmation = F.to_confirm([original, changed])
    seen = {original_confirmation["value_hash"]}
    assert F.start_verdict([original], seen)["start"]
    assert original_confirmation["value_hash"] != changed_confirmation["value_hash"]
    verdict = F.start_verdict([changed], seen)
    assert not verdict["start"]
    assert verdict["newly_appeared"] == [changed_confirmation]


def test_acknowledged_warning_starts_without_any_seen_hashes():
    item = _item(acknowledged=True)
    assert F.start_verdict([item], None) == {
        "start": True,
        "blocked_by": [],
        "to_confirm": [],
        "newly_appeared": [],
    }


def test_only_blocking_in_scope_errors_stop_start_and_hashes_cannot_override_them():
    blocker = _item("buses_empty", severity="error", blocking=True)
    display_error = _item("presence_loads", severity="error", blocking=False)
    out_of_scope = _item(
        "eh_study_refused", severity="error", blocking=True, in_scope=False
    )
    implicit_blocker = _item("snapshots_empty", severity="error")
    items = [blocker, display_error, out_of_scope, implicit_blocker]
    assert F.start_verdict(items, {flow_service._ack_hash(item) for item in items}) == {
        "start": False,
        "blocked_by": [blocker, implicit_blocker],
        "to_confirm": [],
        "newly_appeared": [],
    }


@pytest.mark.parametrize(
    ("number", "label"),
    [
        (0, "Calculate"),
        (1, "Confirm 1 and calculate"),
        (12, "Confirm 12 and calculate"),
    ],
)
def test_calculate_button(number, label):
    assert F.button_words(number) == label


@pytest.mark.parametrize(
    "code",
    [
        "storage_initial_ignored",
        "multi_period_no_extendable",
        "reserve_margin_left_to_the_solve",
        "rolling_horizon_exceeds_snapshots",
        "voll_no_loads",
        "eh_scr_not_established",
        "commercial.arbitrage_loop_via_storage",
        "tariff_export_exceeds_import_via_storage",
    ],
)
def test_reviewed_notes_do_not_require_confirmation(code):
    item = _item(code)
    assert F.kind_of(item) == F.ASSUMED
    assert F.unknown_codes([item]) == []
    assert F.start_verdict([item], None) == {
        "start": True,
        "blocked_by": [],
        "to_confirm": [],
        "newly_appeared": [],
    }


@pytest.mark.parametrize(
    "code",
    [
        "co2_price_no_fossil",
        "discount_rate_no_effect",
        "commercial.preflight_incomplete",
        "commercial_bind_failed",
        "finance_bind_failed",
        "eh_import_energy_note",
        "eh_no_critical_load",
        "eh_readiness_unavailable",
        "eh_readiness_note",
        "commercial.arbitrage_loop",
        "tariff_export_exceeds_import",
        "series_averaged_to_steps",
        "time_step_weights_miscounted",
    ],
)
def test_reviewed_unusual_warnings_require_confirmation_in_scope(code):
    item = _item(code)
    assert F.kind_of(item) == F.UNUSUAL
    assert F.unknown_codes([item]) == []
    confirmation = {**item, "value_hash": flow_service._ack_hash(item)}
    assert F.start_verdict([item], None) == {
        "start": False,
        "blocked_by": [],
        "to_confirm": [confirmation],
        "newly_appeared": [confirmation],
    }
    assert F.start_verdict([item], {confirmation["value_hash"]})["start"]
    assert F.start_verdict([{**item, "in_scope": False}], None)["start"]


@pytest.mark.parametrize(
    "template_id",
    sorted(key for key in _TEMPLATE_DEFAULT_NAMES if key.startswith("eh_")),
)
def test_shipped_energy_hub_template_does_not_ask_for_confirmation(
    client, tmp_projects_dir, template_id
):
    response = client.post(
        f"/api/projects/from_template/{template_id}", params={"name": "hub"}
    )
    assert response.status_code == 200, response.text
    response = client.get("/api/projects/hub/flow")
    assert response.status_code == 200, response.text
    flow = response.json()
    assert not flow["deferred"], flow["deferred_reason"]
    items = [item for section in flow["sections"] for item in section["items"]]
    reviewed_note = {
        "eh_datacenter": "eh_scr_not_established",
        "eh_datacenter_staged": "eh_scr_not_established",
        "eh_ipp_hybrid": "commercial.arbitrage_loop_via_storage",
    }.get(template_id)
    if reviewed_note is not None:
        assert any(item["code"] == reviewed_note and item["in_scope"] for item in items)
    questions = [
        (item["code"], item["message"])
        for item in items
        if item["in_scope"]
        and not item["acknowledged"]
        and F.kind_of(item) == F.UNUSUAL
    ]
    assert questions == []


# Tuples that start with "warning" but contain payload keys or status copy.
_NON_FINDING_TUPLES = {
    ("reports/assemble.py", "note"),
    ("reports/evidence.py", "note"),
    ("run_gates.py", "idle_warning"),
    ("flow_service.py", "its stored record cannot be read. Run it again."),
    ("flow_service.py", "failed: {reason}. Run it again."),
    (
        "flow_service.py",
        "out of date: an input it used has changed. Its results are kept. Run it again.",
    ),
}


def _literal(node):
    return (
        node.value
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
        else None
    )


def _literal_warning_codes(tree, path):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = (
                node.func.id
                if isinstance(node.func, ast.Name)
                else getattr(node.func, "attr", None)
            )
            if name == "_warn":
                arg = (
                    node.args[0]
                    if node.args
                    else next(
                        (
                            keyword.value
                            for keyword in node.keywords
                            if keyword.arg == "code"
                        ),
                        None,
                    )
                )
                if code := _literal(arg):
                    yield code
            if (
                name == "Issue"
                and len(node.args) >= 2
                and _literal(node.args[0]) == "warning"
            ):
                if code := _literal(node.args[1]):
                    yield code
            if path == "flow_service.py" and name in {"_item", "add"} and node.args:
                literal_warning = (
                    len(node.args) >= 2 and _literal(node.args[1]) == "warning"
                )
                keyword_warning = any(
                    k.arg == "severity" and _literal(k.value) == "warning"
                    for k in node.keywords
                )
                if (literal_warning or keyword_warning) and (
                    code := _literal(node.args[0])
                ):
                    yield code
        if (
            isinstance(node, ast.Tuple)
            and len(node.elts) >= 2
            and _literal(node.elts[0]) == "warning"
        ):
            code = _literal(node.elts[1])
            if code is not None and (path, code) not in _NON_FINDING_TUPLES:
                yield code


# Nonliteral codes from _warn/tuple/Issue producers and flow warning items.
# The f-strings island_{verdict}, assumed_{item}, assumed_run_{key}, and
# study_chain_{stage} are listed here using their possible kinds/families.
_NONLITERAL_AND_FLOW_CODES = {
    "asset_between_periods",
    "asset_retired_before_periods",
    "asset_unbuildable_period",
    "assumed_min_renewable_fraction",
    "assumed_operating_reserve",
    "assumed_run_battery_duration",
    "assumed_site_grid_limit",
    "commercial.contract_asset_missing",
    "commercial.contract_tariff_mismatch",
    "eh_connection_outage_data_missing",
    "eh_import_energy_note",
    "eh_outage_basis_refused",
    "eh_outage_data_missing",
    "eh_pack_not_applicable",
    "eh_readiness_unavailable",
    "eh_voll_zero",
    "island_no_supply",
    "island_under_capacity",
    "library_copy_only",
    "library_newer_version",
    "study_chain_inputs",
    "study_chain_load",
    "study_chain_time_base",
    "study_chain_ram",
    "study_chain_planning",
    "study_chain_dispatch",
    "study_chain_dynamics",
    "study_chain_report",
}


def test_every_warning_code_has_a_kind():
    found = set()
    for path in SERVICES.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if "_warn" not in source and "warning" not in source:
            continue
        tree = ast.parse(source, filename=str(path))
        found.update(
            _literal_warning_codes(tree, path.relative_to(SERVICES).as_posix())
        )
    # Pin the scan to real examples of each producer, across service subdirectories.
    assert {
        "fuel_curve_slope_low",
        "ens_cap_generous",
        "fixed_sizes_zero_nameplate",
        "commercial.demand_partial_months",
        "timeseries_scale_outlier",
    } <= found
    items = [_item(code) for code in sorted(found | _NONLITERAL_AND_FLOW_CODES)]
    assert not F.unknown_codes(items)
    assert all(F.kind_of(item) in {F.UNUSUAL, F.ASSUMED} for item in items)
