from __future__ import annotations

import json
from collections.abc import Mapping

import pandas as pd
import pypsa
import pytest

from services import found_values as F


def test_plan_accounts_for_rows_typed_states_and_current_value_in_id():
    plan = {
        "component_class": "Line",
        "source": {"filename": "synthetic.csv", "sha256": "a" * 64},
        "cells": [
            {
                "name": "L1",
                "field": "s_nom",
                "label": "Rating",
                "value": 10,
                "unit": "MW",
                "currency": None,
                "money_year": None,
                "source": {
                    "filename": "synthetic.csv",
                    "sha256": "a" * 64,
                    "cell": "B2",
                    "row": 2,
                    "column": "B",
                },
            },
            {
                "name": "L1",
                "field": "x",
                "label": "Reactance",
                "value": 0,
                "unit": "Ohm",
                "currency": None,
                "money_year": None,
                "source": {
                    "filename": "synthetic.csv",
                    "sha256": "a" * 64,
                    "cell": "C2",
                    "row": 2,
                    "column": "C",
                },
            },
            {
                "name": "L2",
                "field": "active",
                "label": "Active",
                "value": False,
                "unit": "",
                "currency": None,
                "money_year": None,
                "source": {
                    "filename": "synthetic.csv",
                    "sha256": "a" * 64,
                    "cell": "D2",
                    "row": 2,
                    "column": "D",
                },
            },
            {
                "name": "L3",
                "field": "note",
                "label": "Note",
                "value": "",
                "unit": "",
                "currency": None,
                "money_year": None,
                "source": {
                    "filename": "synthetic.csv",
                    "sha256": "a" * 64,
                    "cell": "E2",
                    "row": 2,
                    "column": "E",
                },
            },
        ],
        "unmapped": [
            {"kind": "empty_cell", "message": "empty"},
            {"kind": "unit_mismatch", "message": "bad unit"},
        ],
    }
    rows = F.from_plan(
        plan,
        now={
            ("Line", "L1", "s_nom"): 5,
            ("Line", "L1", "x"): 0.0,
            ("Line", "L2", "active"): False,
        },
        typed={("Line", "L1", "s_nom")},
    )
    assert len(rows.values) == 4
    assert len(rows.left_out) == 2
    assert rows.counts["Line"]["values"] == 4
    by_field = {
        r.target["field"]: r for r in rows.values if isinstance(r.target, Mapping)
    }
    assert (
        by_field["s_nom"].state == "replaces_typed"
        and by_field["s_nom"].ticked is False
    )
    assert by_field["x"].state == "same" and not by_field["x"].ticked
    assert by_field["active"].state == "same" and by_field["active"].value is False
    assert by_field["note"].value == "" and by_field["note"].state == "new"
    assert (
        by_field["s_nom"].id
        != F.from_plan(plan, now={("Line", "L1", "s_nom"): 6}).values[0].id
    )
    assert all(not r.ticked for r in rows.values if r.state not in {"new", "replaces"})


def test_json_roundtrip_strict_and_chosen_refuses_unknown_duplicate_and_conflicts():
    left = F.from_plan(
        {
            "component_class": "Bus",
            "source": {"filename": "a.csv", "sha256": "b" * 64},
            "cells": [
                {
                    "name": "B",
                    "field": "v_nom",
                    "label": "Voltage",
                    "value": 110,
                    "unit": "kV",
                    "source": {"filename": "a.csv", "sha256": "b" * 64, "cell": "B2"},
                }
            ],
            "unmapped": [],
        }
    )
    row = left.values[0]
    assert (
        F.FoundValue.from_dict(json.loads(json.dumps(row.to_dict(), allow_nan=False)))
        == row
    )
    with pytest.raises(ValueError, match="unknown"):
        F.chosen(left, ["bad-id"])
    with pytest.raises(ValueError, match="twice"):
        F.chosen(left, [row.id, row.id])
    right = F.from_plan(
        {
            "component_class": "Bus",
            "source": {"filename": "b.csv", "sha256": "c" * 64},
            "cells": [
                {
                    "name": "B",
                    "field": "v_nom",
                    "label": "Voltage",
                    "value": 120,
                    "unit": "kV",
                    "source": {"filename": "b.csv", "sha256": "c" * 64, "cell": "B2"},
                }
            ],
            "unmapped": [],
        }
    )
    joined = F.join(left.values, right.values)
    assert [r.state for r in joined.values] == ["conflict", "conflict"]
    assert not any(r.ticked for r in joined.values)
    with pytest.raises(ValueError, match="conflict"):
        F.chosen(joined, [r.id for r in joined.values])


def test_grid_code_quote_and_unconfirmed_limit_are_reviewable():
    draft = {
        "id": "synthetic_code",
        "yaml": "synthetic",
        "unconfirmed": ["voltage_bands[0]"],
        "document": {"filename": "code.pdf", "sha256": "d" * 64},
        "profile": {
            "document": {"sha256": "d" * 64},
            "voltage_bands": [
                {
                    "kv_min": 1,
                    "kv_max": 10,
                    "v_min": 0.9,
                    "v_max": 1.1,
                    "clause": "4.2",
                    "page": 12,
                    "quote": "Voltage range",
                    "source": "extracted",
                }
            ],
            "q_range_demand": {"value": 0.4, "clause": "5", "page": 8, "quote": "Q/P"},
        },
        "review": {
            "limits": {
                "voltage_bands[0]": {"quote_found": True, "found_on_page": 12},
                "q_range_demand": {"quote_found": False, "found_on_page": 9},
            }
        },
    }
    rows = F.from_grid_code(draft)
    assert len(rows.values) == 2
    band = rows.values[0]
    assert band.target == "voltage_bands[0]" and band.state == "not_confirmed"
    assert band.value["kv_min"] == 1 and band.place["kind"] == "clause"
    assert band.place["text"] == "Page 12, clause 4.2, quote found on page 12"
    assert rows.values[1].place["text"] == "Page 8, clause 5, quote found on page 9"
    assert rows.values[1].state == "quote_not_found"


def test_network_reader_uses_real_pypsa_network_without_solving_and_row_place():
    imported = pypsa.Network()
    current = pypsa.Network()
    for n in (imported, current):
        n.set_snapshots(range(2))
        n.add("Bus", "b", v_nom=110)
    current.add("Line", "l", bus0="b", bus1="b", x=0.1, r=0.01, s_nom=100)
    imported.add("Line", "l", bus0="b", bus1="b", x=0.3, r=0.01, s_nom=200)
    imported.add("Line", "new-line", bus0="b", bus1="b", x=0.2, r=0.02, s_nom=50)
    rows = F.from_networks(
        imported, current, file={"filename": "network.nc", "sha256": "e" * 64}
    )
    values = {
        (r.target["class"], r.target["name"], r.target["field"]): r for r in rows.values
    }
    assert values[("Line", "l", "x")].value == 0.3
    assert values[("Line", "l", "s_nom")].value == 200
    assert values[("Line", "new-line", "s_nom")].state == "new"
    assert values[("Line", "new-line", "s_nom")].ticked
    assert values[("Line", "l", "x")].place["kind"] == "row"
    assert "cell" not in values[("Line", "l", "x")].place


def test_rows_defensively_freeze_caller_data_and_roundtrip():
    target = {"class": "Bus", "name": "B", "field": "v_nom"}
    place = {
        "kind": "cell",
        "file": "a.csv",
        "sha256": "f" * 64,
        "text": "Sheet S, cell B2",
    }
    value = {"low": 0.9, "high": 1.1}
    now = {"low": 1, "high": 1}
    row = F._make("Bus", target, "Voltage", value, now=now, now_known=True, place=place)
    issued_id = row.id
    target["name"] = "changed"
    place["text"] = "changed"
    value["low"] = 0
    now["low"] = 0
    assert row.id == issued_id
    assert row.target["name"] == "B" and row.place["text"] == "Sheet S, cell B2"
    assert row.value["low"] == 0.9 and row.now["low"] == 1
    back = F.FoundValue.from_dict(
        json.loads(json.dumps(row.to_dict(), allow_nan=False))
    )
    assert back == row and back.id == issued_id


def test_actual_equipment_table_plan_retains_each_cell_and_unmapped_entry():
    from harness import edit_card
    from services import equipment_table as T

    n = pypsa.Network()
    n.add("Bus", "b0", v_nom=110)
    n.add("Bus", "b1", v_nom=110)
    n.add("Line", "L1", bus0="b0", bus1="b1", x=0.1, r=0.01, s_nom=100)
    n.add("Line", "L2", bus0="b0", bus1="b1", x=0.1, r=0.01, s_nom=100)
    table = {
        "headers": ["name", "rating"],
        "source": {
            "upload_id": "synthetic",
            "filename": "lines.csv",
            "sha256": "1" * 64,
            "sheet": "Lines",
        },
        "rows": [
            {
                "row": 2,
                "cells": {
                    "name": {"raw": "L1", "cell": "A2", "row": 2, "column": "A"},
                    "rating": {"raw": "200", "cell": "B2", "row": 2, "column": "B"},
                },
            },
            {
                "row": 3,
                "cells": {
                    "name": {"raw": "missing", "cell": "A3", "row": 3, "column": "A"},
                    "rating": {"raw": "220", "cell": "B3", "row": 3, "column": "B"},
                },
            },
            {
                "row": 4,
                "cells": {
                    "name": {"raw": "L2", "cell": "A4", "row": 4, "column": "A"},
                    "rating": {"raw": "", "cell": "B4", "row": 4, "column": "B"},
                },
            },
        ],
    }
    plan = T.plan(
        n,
        table,
        "Line",
        "name",
        {"rating": {"field": "s_nom", "unit": "MVA"}},
        fields=edit_card._fields("Line"),
    )
    rows = F.from_plan(plan)
    assert len(rows.values) == len(plan["cells"]) == 1
    assert len(rows.left_out) == len(plan["unmapped"]) == 2
    assert rows.values[0].place["text"] == "Sheet Lines, cell B2"


def test_unknown_typed_provenance_is_conservative_but_empty_set_means_not_typed():
    plan = {
        "component_class": "Bus",
        "source": {"filename": "bus.csv", "sha256": "9" * 64},
        "cells": [
            {
                "name": "B",
                "field": "v_nom",
                "label": "Voltage",
                "value": 120,
                "unit": "kV",
                "source": {"filename": "bus.csv", "sha256": "9" * 64, "cell": "B2"},
            }
        ],
        "unmapped": [],
    }
    target = ("Bus", "B", "v_nom")
    unknown = F.from_plan(plan, now={target: 110})
    explicit = F.from_plan(plan, now={target: 110}, typed=set())
    assert unknown.values[0].state == "replaces_typed"
    assert explicit.values[0].state == "replaces" and explicit.values[0].ticked


def test_document_shaped_plan_uses_page_and_quote_not_sheet_or_cell():
    plan = {
        "component_class": "Generator",
        "source": {"filename": "datasheet.pdf", "sha256": "8" * 64},
        "cells": [
            {
                "name": "G",
                "field": "p_nom",
                "label": "Power",
                "value": 8,
                "unit": "MW",
                "source": {
                    "filename": "datasheet.pdf",
                    "sha256": "8" * 64,
                    "page": 4,
                    "quote": "Rated power is 8 MW.",
                },
            }
        ],
        "unmapped": [],
    }
    row = F.from_plan(plan).values[0]
    assert row.place["kind"] == "page" and row.place["text"] == "Page 4"
    assert row.quote == "Rated power is 8 MW."


def test_nine_entry_hand_check_has_two_left_out_and_four_ticked():
    cells = []
    now = {}
    typed = set()
    for i, (value, current, is_typed) in enumerate(
        [
            (1, 1, False),
            (2, 2.0, False),
            (3, 30, True),
            (4, 40, False),
            (5, None, False),
            (6, None, False),
            (7, None, False),
        ],
        1,
    ):
        target = ("Bus", f"B{i}", "v_nom")
        cells.append(
            {
                "name": f"B{i}",
                "field": "v_nom",
                "label": "Voltage",
                "value": value,
                "unit": "kV",
                "source": {
                    "filename": "campus.csv",
                    "sha256": "7" * 64,
                    "cell": f"B{i + 1}",
                },
            }
        )
        if current is not None:
            now[target] = current
        if is_typed:
            typed.add(target)
    plan = {
        "component_class": "Bus",
        "source": {"filename": "campus.csv", "sha256": "7" * 64},
        "cells": cells
        + [
            {
                "name": "B8",
                "field": "v_nom",
                "label": "Voltage",
                "value": float("nan"),
                "unit": "kV",
                "source": {"filename": "campus.csv", "sha256": "7" * 64},
            }
        ],
        "unmapped": [{"kind": "unit_mismatch", "message": "unmapped"}],
    }
    rows = F.from_plan(plan, now=now, typed=typed)
    assert len(rows.values) == 7 and len(rows.left_out) == 2
    assert sum(row.ticked for row in rows.values) == 4
    assert [row.state for row in rows.values] == [
        "same",
        "same",
        "replaces_typed",
        "replaces",
        "new",
        "new",
        "new",
    ]


def test_network_series_is_one_summary_row_per_field():
    imported = pypsa.Network()
    current = pypsa.Network()
    for n in (imported, current):
        n.set_snapshots(range(2))
        n.add("Bus", "b", v_nom=110)
        n.add("Load", "demand", bus="b", p_set=1)
    imported.loads_t.p_set = __import__("pandas").DataFrame(
        {"demand": [2.0, 4.0]}, index=imported.snapshots
    )
    current.loads_t.p_set = __import__("pandas").DataFrame(
        {"demand": [1.0, 1.0]}, index=current.snapshots
    )
    rows = F.from_networks(
        imported, current, {"filename": "series.nc", "sha256": "6" * 64}
    )
    series_rows = [row for row in rows.values if row.target["field"] == "p_set"]
    assert len(series_rows) == 1
    assert dict(series_rows[0].value) == {"lowest": 2.0, "average": 3.0, "highest": 4.0}


def test_grid_code_enumerates_compound_limits_and_leaves_nonfinite_out():
    rows = F.from_grid_code(
        {
            "profile": {
                "document": {"filename": "code.pdf", "sha256": "5" * 64},
                "harmonic_limits_pct": {
                    "h3": float("inf"),
                    "h5": 2,
                    "source": "extracted",
                    "clause": "8",
                    "page": 10,
                    "quote": "Harmonics",
                },
            },
            "review": {"limits": {"harmonic_limits_pct": {"quote_found": True}}},
        }
    )
    assert len(rows.values) == 0
    assert len(rows.left_out) == 1 and rows.left_out[0]["reason"] == "non_finite_value"


def test_timeseries_id_binds_current_samples_even_when_summary_matches():
    def networks(current_values, current_snapshots=range(2)):
        imported, current = pypsa.Network(), pypsa.Network()
        snapshots = range(len(current_values))
        imported.set_snapshots(snapshots)
        current.set_snapshots(
            current_snapshots
            if len(current_snapshots) == len(current_values)
            else range(len(current_values))
        )
        for n in (imported, current):
            n.add("Bus", "b", v_nom=110)
            n.add("Load", "demand", bus="b", p_set=1)
        imported_values = (
            [2.0, 4.0] if len(imported.snapshots) == 2 else [2.0, 4.0, 6.0]
        )
        imported.loads_t.p_set = __import__("pandas").DataFrame(
            {"demand": imported_values}, index=imported.snapshots
        )
        current.loads_t.p_set = __import__("pandas").DataFrame(
            {"demand": current_values}, index=current.snapshots
        )
        return F.from_networks(
            imported, current, {"filename": "series.nc", "sha256": "4" * 64}
        )

    first = networks([1.0, 3.0])
    second = networks([3.0, 1.0])
    shifted_index = networks([1.0, 3.0], current_snapshots=[10, 11])
    current_missing = networks([1.0, float("nan"), 3.0])
    current_complete = networks([1.0, 2.0, 3.0])
    first_id = next(row.id for row in first.values if row.target["field"] == "p_set")
    second_id = next(row.id for row in second.values if row.target["field"] == "p_set")
    shifted_id = next(
        row.id for row in shifted_index.values if row.target["field"] == "p_set"
    )
    missing_id = next(
        row.id for row in current_missing.values if row.target["field"] == "p_set"
    )
    complete_id = next(
        row.id for row in current_complete.values if row.target["field"] == "p_set"
    )
    assert first_id != second_id and first_id != shifted_id
    assert missing_id != complete_id  # same summary, distinct missing sample identity


def test_actual_document_values_plan_keeps_page_quote_and_unmapped_entry():
    from harness import edit_card
    from services import document_values as D

    n = pypsa.Network()
    n.add("Bus", "b", v_nom=110)
    n.add("Generator", "PV1", bus="b", p_nom=5)
    doc = {
        "source": {
            "upload_id": "synthetic",
            "filename": "datasheet.pdf",
            "sha256": "3" * 64,
            "pages": 1,
            "truncated": [],
        },
        "pages": ["Nominal output is 8 MW."],
    }
    plan = D.plan(
        n,
        doc,
        "Generator",
        [
            {
                "names": ["PV1"],
                "field": "p_nom",
                "page": 1,
                "quote": "Nominal output is 8 MW.",
                "unit": "MW",
            },
            {
                "names": ["PV1"],
                "field": "p_nom",
                "page": 1,
                "quote": "Missing citation 9 MW",
                "unit": "MW",
            },
        ],
        fields=edit_card._fields("Generator"),
    )
    rows = F.from_plan(plan)
    assert len(rows.values) == len(plan["cells"]) == 1
    assert len(rows.left_out) == len(plan["unmapped"]) == 1
    assert (
        rows.values[0].place["kind"] == "page"
        and rows.values[0].quote == "Nominal output is 8 MW."
    )


def test_prepared_network_import_preserves_report_gaps_and_new_static_columns():
    from gridspine.ingest.import_result import ImportReport, Unmapped
    from services.excel_workbook import Prepared

    imported, current = pypsa.Network(), pypsa.Network()
    for n in (imported, current):
        n.add("Bus", "b", v_nom=110)
        n.add("Line", "l", bus0="b", bus1="b", x=0.1, r=0.01, s_nom=100)
    current.components["lines"].static.drop(columns=["x"], inplace=True)
    report = ImportReport(
        "excel", ["synthetic.xlsx"], unmapped=[Unmapped("sheet row 4", "unknown field")]
    )
    prepared = Prepared(imported, {}, report, [], "a" * 64, True, "synthetic.xlsx")

    rows = F.from_networks(prepared, current, None)
    assert any(r.target["field"] == "x" and r.state == "new" for r in rows.values)
    report_gaps = [row for row in rows.left_out if row["reason"] == "unmapped"]
    assert len(report_gaps) == 1
    assert report_gaps[0]["item"] == {
        "source_item": "sheet row 4",
        "reason": "unknown field",
    }
    json.dumps(rows.to_dict(), allow_nan=False)


def test_network_import_requires_digest_and_timeseries_preserves_missing_and_equal_summary_difference():
    imported, current = pypsa.Network(), pypsa.Network()
    for n in (imported, current):
        n.set_snapshots(range(3))
        n.add("Bus", "b", v_nom=110)
        n.add("Load", "demand", bus="b", p_set=1)
    imported.loads_t.p_set = __import__("pandas").DataFrame(
        {"demand": [2.0, 4.0, 6.0]}, index=imported.snapshots
    )
    current.loads_t.p_set = __import__("pandas").DataFrame(
        {"demand": [6.0, 2.0, 4.0]}, index=current.snapshots
    )
    with pytest.raises(ValueError, match="sha256"):
        F.from_networks(imported, current, "filename-only.xlsx")
    rows = F.from_networks(
        imported, current, {"filename": "series.xlsx", "sha256": "a" * 64}
    )
    series = next(row for row in rows.values if row.target["field"] == "p_set")
    assert series.state.startswith("replaces")
    assert series.value == {"lowest": 2.0, "average": 4.0, "highest": 6.0}

    imported.loads_t.p_set = __import__("pandas").DataFrame(
        {"demand": [1.0, float("nan"), 2.0]}, index=imported.snapshots
    )
    missing = F.from_networks(
        imported, current, {"filename": "series.xlsx", "sha256": "a" * 64}
    )
    assert any(
        row["reason"] == "missing_time_series_values" for row in missing.left_out
    )
    assert not any(row.target["field"] == "p_set" for row in missing.values)


def test_relative_tolerance_has_no_absolute_zero_fallback_and_duplicate_join_ids_are_ambiguous():
    assert not F._same(0.0, 1e-13, "MW")
    plan = {
        "component_class": "Bus",
        "source": {"filename": "b.csv", "sha256": "2" * 64},
        "cells": [
            {
                "name": "B",
                "field": "v_nom",
                "label": "Voltage",
                "value": 110,
                "unit": "kV",
                "source": {"filename": "b.csv", "sha256": "2" * 64, "cell": "B2"},
            }
        ],
        "unmapped": [],
    }
    one = F.from_plan(plan)
    joined = F.join(one, one)
    assert len(joined.values) == 2
    with pytest.raises(ValueError, match="ambiguous confirmation id"):
        F.chosen(joined, [one.values[0].id])


def test_prepared_nan_current_field_is_treated_as_absent():
    from gridspine.ingest.import_result import ImportReport
    from services.excel_workbook import Prepared

    imported, current = pypsa.Network(), pypsa.Network()
    for network in (imported, current):
        network.add("Bus", "B1", v_nom=110)
        network.add("Generator", "G1", bus="B1", p_nom=20.0)
    imported.generators.at["G1", "ramp_limit_up"] = 0.25
    assert pd.isna(current.generators.at["G1", "ramp_limit_up"])
    prepared = Prepared(
        imported,
        {},
        ImportReport("excel", ["synthetic.xlsx"]),
        [],
        "b" * 64,
        True,
        "synthetic.xlsx",
    )
    rows = F.from_networks(prepared, current)
    matching = [
        row
        for row in rows.values
        if row.target == {"class": "Generator", "name": "G1", "field": "ramp_limit_up"}
    ]
    assert len(matching) == 1
    assert (
        matching[0].value,
        matching[0].now_known,
        matching[0].state,
        matching[0].ticked,
    ) == (0.25, False, "new", True)
    json.dumps(rows.to_dict(), allow_nan=False)


def test_grid_compound_limit_compares_numeric_leaves_relatively():
    proposed = {
        "source": "code",
        "kv_min": 0.1 + 0.2,
        "kv_max": 30,
        "v_min": 0.9,
        "v_max": 1.1,
    }
    draft = {"profile": {"voltage_bands": [proposed]}}
    current = {"voltage_bands[0]": {**proposed, "kv_min": 0.3, "kv_max": 30.0}}
    row = F.from_grid_code(draft, current).values[0]
    assert (row.state, row.ticked) == ("same", False)


def test_timeseries_confirmation_carries_native_field_unit():
    imported, current = pypsa.Network(), pypsa.Network()
    for network in (imported, current):
        network.set_snapshots(pd.date_range("2030", periods=2, freq="h"))
        network.add("Bus", "B1", v_nom=110)
        network.add("Load", "L1", bus="B1", p_set=1.0)
    imported.loads_t.p_set = pd.DataFrame({"L1": [3.0, 5.0]}, index=imported.snapshots)
    current.loads_t.p_set = pd.DataFrame({"L1": [1.0, 2.0]}, index=current.snapshots)
    rows = F.from_networks(imported, current, b"ordinary-series-source")
    row = next(
        row
        for row in rows.values
        if row.target == {"class": "Load", "name": "L1", "field": "p_set"}
    )
    assert dict(row.value) == {"lowest": 3.0, "average": 4.0, "highest": 5.0}
    assert row.unit == imported.components["loads"].defaults.at["p_set", "unit"] == "MW"


def test_empty_known_values_are_new_and_grid_code_ignores_source_metadata():
    plan = {
        "component_class": "Generator",
        "source": {"filename": "values.csv", "sha256": "a" * 64},
        "cells": [{"name": "G1", "field": "p_nom", "value": 10.0}],
    }
    target = {"class": "Generator", "name": "G1", "field": "p_nom"}
    canonical = json.dumps(target, sort_keys=True, separators=(",", ":"))
    row = F.from_plan(plan, now={canonical: float("nan")}).values[0]
    assert (row.state, row.ticked, row.now_known, row.now) == ("new", True, False, None)

    proposed = {
        "source": "code",
        "limit": 50,
        "clause": "4.2",
        "page": 12,
        "quote": "Limit",
    }
    draft = {
        "document": {"filename": "code.pdf", "sha256": "b" * 64},
        "profile": {"rvc_limit_pct": proposed},
    }
    current = {
        "rvc_limit_pct": {
            "source": "other",
            "limit": 50.0,
            "clause": "9",
            "page": 3,
            "quote": "Different citation",
        }
    }
    row = F.from_grid_code(draft, current, typed={"rvc_limit_pct"}).values[0]
    assert (row.state, row.ticked, row.now_known) == ("same", False, True)
    assert dict(row.value) == {"limit": 50}
    missing = F.from_grid_code(draft, {"rvc_limit_pct": {"limit": float("nan")}})
    assert (missing.values[0].state, missing.values[0].now_known) == ("new", False)


def test_network_skips_equal_missing_and_unlimited_defaults_and_output_fields():
    imported, current = pypsa.Network(), pypsa.Network()
    for network in (imported, current):
        network.add("Bus", "B1", v_nom=110)
        network.add("Generator", "G1", bus="B1", p_nom=10)
    imported.generators.at["G1", "p_nom_max"] = float("inf")
    current.generators.at["G1", "p_nom_max"] = float("inf")
    imported.generators.at["G1", "ramp_limit_up"] = float("nan")
    current.generators.at["G1", "ramp_limit_up"] = float("nan")
    imported.generators.at["G1", "p_nom"] = 20
    current.generators.at["G1", "p_nom"] = 10
    imported.generators_t.p = pd.DataFrame({"G1": [4.0]}, index=[0])
    rows = F.from_networks(
        imported,
        current,
        {"filename": "solved.nc", "sha256": "c" * 64},
        typed={("Generator", "G1", "p_nom")},
    )
    assert not any(x["reason"] == "non_finite_value" for x in rows.left_out)
    assert all(row.target["field"] != "p" for row in rows.values)
    row = next(row for row in rows.values if row.target["field"] == "p_nom")
    assert (row.state, row.ticked) == ("replaces_typed", False)


def test_network_unlimited_limit_is_explicit_in_both_directions_and_numeric_types_match():
    imported, current = pypsa.Network(), pypsa.Network()
    for network in (imported, current):
        network.add("Bus", "B1", v_nom=110)
        network.add("Generator", "G1", bus="B1", p_nom=10)
    current.generators.at["G1", "p_nom_max"] = 40.0
    imported.generators.at["G1", "p_nom_max"] = float("inf")
    imported.generators.at["G1", "build_year"] = 0
    current.generators.at["G1", "build_year"] = 0.0
    rows = F.from_networks(
        imported,
        current,
        {"filename": "limits.nc", "sha256": "d" * 64},
        typed={("Generator", "G1", "p_nom_max")},
    )
    limit = next(row for row in rows.values if row.target["field"] == "p_nom_max")
    assert limit.value == "no limit" and limit.now == 40.0
    assert (limit.state, limit.ticked) == ("replaces_typed", False)
    assert not any(row.target["field"] == "build_year" for row in rows.values)

    imported.generators.at["G1", "p_nom_max"] = 40.0
    current.generators.at["G1", "p_nom_max"] = float("inf")
    reverse = F.from_networks(
        imported,
        current,
        {"filename": "limits.nc", "sha256": "d" * 64},
        typed={("Generator", "G1", "p_nom_max")},
    )
    limit = next(row for row in reverse.values if row.target["field"] == "p_nom_max")
    assert limit.value == 40.0 and limit.now == "no limit" and limit.now_known
    assert (limit.state, limit.ticked) == ("replaces_typed", False)


def test_series_identity_is_a_stable_whole_series_digest():
    series = pd.Series([1.0, 2.0], index=pd.date_range("2030", periods=2, freq="h"))
    digest = F._series_identity(series)
    assert len(digest) == 64 and digest == F._series_identity(series.copy())
    assert digest != F._series_identity(series.iloc[::-1])


def test_series_digest_preserves_mixed_object_index_types():
    left = pd.Series([1.0, 2.0], index=pd.Index([1, "A"], dtype=object))
    right = pd.Series([1.0, 2.0], index=pd.Index(["1", "A"], dtype=object))
    assert F._series_identity(left) != F._series_identity(right)


def test_equal_numeric_dynamic_series_do_not_emit_replacement():
    imported, current = pypsa.Network(), pypsa.Network()
    for network in (imported, current):
        network.set_snapshots([0, 1])
        network.add("Bus", "B1", v_nom=110)
        network.add("Load", "L1", bus="B1", p_set=1.0)
    imported.loads_t.p_set = pd.DataFrame({"L1": [1, 2]}, index=imported.snapshots)
    current.loads_t.p_set = pd.DataFrame({"L1": [1.0, 2.0]}, index=current.snapshots)
    rows = F.from_networks(
        imported, current, {"filename": "equal.nc", "sha256": "e" * 64}
    )
    assert not any(row.target["field"] == "p_set" for row in rows.values)


def test_opposite_infinite_limits_remain_distinct():
    imported, current = pypsa.Network(), pypsa.Network()
    for network in (imported, current):
        network.add("Bus", "B1", v_nom=110)
        network.add("Generator", "G1", bus="B1", p_nom=10)
    imported.generators.at["G1", "p_nom_max"] = float("inf")
    current.generators.at["G1", "p_nom_max"] = float("-inf")
    rows = F.from_networks(
        imported, current, {"filename": "limits.nc", "sha256": "f" * 64}
    )
    limit = next(row for row in rows.values if row.target["field"] == "p_nom_max")
    assert limit.value == "no limit" and limit.now == "no lower limit"


def test_grid_code_with_only_citation_metadata_is_new():
    draft = {
        "profile": {
            "rvc_limit_pct": {
                "source": "code",
                "clause": "4.2",
                "page": 12,
                "quote": "Limit",
            }
        }
    }
    row = F.from_grid_code(
        draft,
        {
            "rvc_limit_pct": {
                "source": "other",
                "clause": "9",
                "page": 3,
                "quote": "Other",
            }
        },
        typed={"rvc_limit_pct"},
    ).values[0]
    assert dict(row.value) == {} and row.now is None
    assert (row.state, row.now_known, row.ticked) == ("new", False, True)


def test_multiindex_digest_preserves_typed_object_level_order():
    left_index = pd.MultiIndex(levels=[[1, "1"], ["A"]], codes=[[0, 1], [0, 0]])
    right_index = pd.MultiIndex(levels=[["1", 1], ["A"]], codes=[[0, 1], [0, 0]])
    assert F._series_identity(
        pd.Series([1, 2], index=left_index)
    ) != F._series_identity(pd.Series([1, 2], index=right_index))


def test_cross_dtype_series_comparison_preserves_large_int_and_complex_values():
    large = 2**53
    left = pd.Series(
        [large, 1 + 2j], dtype=object, index=pd.Index([1, "A"], dtype=object)
    )
    right = pd.Series(
        [large + 1, 1 + 2j], dtype=object, index=pd.Index([1, "A"], dtype=object)
    )
    assert not F._series_same(left, right)
    assert F._series_same(
        pd.Series([1, 1 + 2j], index=[0, 1]), pd.Series([1.0, 1 + 2j], index=[0, 1])
    )


def test_grid_code_scalar_zero_and_false_remain_known():
    draft = {"profile": {"rvc_limit_pct": {"source": "code", "limit": 0}}}
    zero = F.from_grid_code(draft, {"rvc_limit_pct": 0}).values[0]
    false = F.from_grid_code(draft, {"rvc_limit_pct": False}).values[0]
    assert zero.now_known and zero.now == 0
    assert false.now_known and false.now is False


@pytest.mark.parametrize(
    ("dtype", "left", "right"),
    [("float64", 1.0, 1.0000000001), ("complex64", 2j, 3j)],
)
def test_same_dtype_series_retains_changed_samples(dtype, left, right):
    assert not F._series_same(
        pd.Series([left], dtype=dtype), pd.Series([right], dtype=dtype)
    )


@pytest.mark.parametrize(
    ("field", "before", "after"),
    [
        ("p_nom_extendable", False, True),
        ("committable", True, False),
        ("active", True, False),
    ],
)
def test_network_confirmation_preserves_boolean_fields_from_both_tables(
    field, before, after
):
    imported, current = pypsa.Network(), pypsa.Network()
    for network, state in ((imported, after), (current, before)):
        network.add("Bus", "bus")
        network.add("Generator", "generator", bus="bus", **{field: state})

    found = F.from_networks(
        imported,
        current,
        {"filename": "example.nc", "sha256": "d" * 64},
        typed={("Generator", "generator", field)},
    )

    row = next(item for item in found.values if item.target["field"] == field)
    assert row.value is after and row.now is before
    assert (row.state, row.ticked, row.now_known) == ("replaces_typed", False, True)
    assert json.loads(json.dumps(row.to_dict(), allow_nan=False))["value"] is after
