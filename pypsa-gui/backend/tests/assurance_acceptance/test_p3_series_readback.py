"""A3.6 (AA 42, slice 1): the user-series tools read back the series store.

upload_timeseries, delete_timeseries, generate_exemplary_timeseries and the
three multi-column uploads get their `_outcome` from `harness.series_readback`:
the call's own request noted before the handler, an independent read of the
user-series store and `n.<list>_t` after it. A successful return with a wrong
read-back is not completed.
"""

import base64

import pandas as pd
import pytest


from harness import effect_map, outcomes, series_readback
from services import chat_tools
from services.pypsa_service import PyPSAService
from tests.assurance_acceptance.test_p3_write_outcomes import _stream

CSV = "snapshot,G1\n2026-01-01 00:00,0.25\n2026-01-01 01:00,0.5\n"
B64 = base64.b64encode(CSV.encode()).decode()


def _outcome(result):
    return result["_outcome"]


def test_the_series_tools_are_verified():
    for tool in outcomes.SERIES_TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool
        assert effect_map.verified(tool)


def test_an_upload_read_back_as_sent_is_completed(baseline, harness):
    result = _stream(
        harness,
        "upload_timeseries",
        {
            "component": "generators",
            "name": "G1",
            "attribute": "p_max_pu",
            "csv_content": CSV,
        },
    )
    assert _outcome(result)["outcome"] == "completed", _outcome(result)
    assert _outcome(result)["counts"]["done"] == 1


def test_an_upload_the_store_holds_wrongly_is_not_completed(
    baseline, harness, monkeypatch
):
    real = chat_tools.DISPATCHERS["upload_timeseries"]

    def lies(**kwargs):
        out = real(**kwargs)
        key = ("generators", "p_max_pu", "G1")
        store = PyPSAService.get_user_ts()
        store[key] = store[key] * 0 + 0.9  # the store holds other values
        return out

    monkeypatch.setitem(chat_tools.DISPATCHERS, "upload_timeseries", lies)
    result = _stream(
        harness,
        "upload_timeseries",
        {
            "component": "generators",
            "name": "G1",
            "attribute": "p_max_pu",
            "csv_content": CSV,
        },
    )
    assert _outcome(result)["outcome"] != "completed", _outcome(result)
    # Something changed, but nothing as asked: the row-write rule (H8).
    assert _outcome(result)["reason"] == "not_as_requested"


def test_a_success_return_that_stored_nothing_is_failed(baseline, harness, monkeypatch):
    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        "upload_timeseries",
        lambda **kw: {"rows": 2, "columns": 1},
    )
    result = _stream(
        harness,
        "upload_timeseries",
        {
            "component": "generators",
            "name": "G1",
            "attribute": "p_max_pu",
            "csv_content": CSV,
        },
    )
    assert _outcome(result)["outcome"] == "failed", _outcome(result)


def test_a_handler_supplied_outcome_is_dropped(baseline, harness, monkeypatch):
    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        "upload_timeseries",
        lambda **kw: {"_outcome": {"version": 1, "outcome": "completed"}},
    )
    result = _stream(
        harness,
        "upload_timeseries",
        {
            "component": "generators",
            "name": "G1",
            "attribute": "p_max_pu",
            "csv_content": CSV,
        },
    )
    assert _outcome(result)["outcome"] == "failed", _outcome(result)


def test_a_delete_is_completed_only_when_the_series_is_gone(
    baseline, harness, monkeypatch
):
    chat_tools.upload_timeseries("generators", "G1", "p_max_pu", CSV)
    real = chat_tools.DISPATCHERS["delete_timeseries"]
    monkeypatch.setitem(chat_tools.DISPATCHERS, "delete_timeseries", lambda **kw: None)
    args = {"component": "generators", "name": "G1", "attribute": "p_max_pu"}
    assert _outcome(_stream(harness, "delete_timeseries", args))["outcome"] == "failed"
    monkeypatch.setitem(chat_tools.DISPATCHERS, "delete_timeseries", real)
    assert (
        _outcome(_stream(harness, "delete_timeseries", args))["outcome"] == "completed"
    )


def test_a_generated_constant_profile_reads_back_at_its_peak(baseline, harness):
    args = {
        "component": "generators",
        "name": "G1",
        "attribute": "p_max_pu",
        "profile": "constant",
        "peak": 0.4,
    }
    assert (
        _outcome(_stream(harness, "generate_exemplary_timeseries", args))["outcome"]
        == "completed"
    )


def test_a_generated_profile_at_the_wrong_level_is_not_completed(
    baseline, harness, monkeypatch
):
    real = chat_tools.DISPATCHERS["generate_exemplary_timeseries"]

    def wrong(**kwargs):
        out = real(**{**kwargs, "peak": 0.1})
        return out

    monkeypatch.setitem(chat_tools.DISPATCHERS, "generate_exemplary_timeseries", wrong)
    args = {
        "component": "generators",
        "name": "G1",
        "attribute": "p_max_pu",
        "profile": "constant",
        "peak": 0.4,
    }
    assert (
        _outcome(_stream(harness, "generate_exemplary_timeseries", args))["outcome"]
        != "completed"
    )


def test_a_multi_column_generator_upload_is_completed(baseline, harness):
    result = _stream(
        harness,
        "upload_generator_profile",
        {"csv_content_b64": B64, "attribute": "p_max_pu"},
    )
    assert _outcome(result)["outcome"] == "completed", _outcome(result)


def test_a_multi_column_load_upload_that_stored_nothing_is_failed(
    baseline, harness, monkeypatch
):
    monkeypatch.setitem(
        chat_tools.DISPATCHERS, "upload_load_profile", lambda **kw: {"matched": ["L1"]}
    )
    csv = base64.b64encode(
        b"snapshot,L1\n2026-01-01 00:00,3\n2026-01-01 01:00,4\n"
    ).decode()
    assert (
        _outcome(_stream(harness, "upload_load_profile", {"csv_content_b64": csv}))[
            "outcome"
        ]
        == "failed"
    )


def test_an_unreadable_file_is_uncertain_not_completed(baseline):
    note = series_readback.note(
        "upload_timeseries",
        {
            "component": "generators",
            "name": "G1",
            "attribute": "p_max_pu",
            "csv_content": "",
        },
    )
    assert outcomes.project_write(note)["outcome"] == "uncertain"


def test_a_changed_static_cell_is_an_extra_edit(baseline):
    args = {
        "component": "generators",
        "name": "G1",
        "attribute": "p_max_pu",
        "csv_content": CSV,
    }
    note = outcomes.note_write("upload_timeseries", args)
    chat_tools.upload_timeseries(**args)
    PyPSAService.get_active_context().network.generators.loc["G1", "marginal_cost"] = (
        99.0
    )
    verdict = outcomes.project_write(note)
    assert verdict["outcome"] == "partial" and verdict["reason"] == "extra_edits", (
        verdict
    )


def test_a_raising_handler_with_nothing_changed_is_failed(baseline):
    note = outcomes.note_write(
        "upload_timeseries",
        {
            "component": "generators",
            "name": "G1",
            "attribute": "p_max_pu",
            "csv_content": CSV,
        },
    )
    assert outcomes.project_raised(note)["outcome"] == "failed"


# ── Pure classification, on hand-built notes and reads ─────────────────────


def _pair(kind="set", **item):
    import pandas as pd

    base = {"kind": kind, "list": "generators", "attr": "p_max_pu", "name": "G1"}
    if kind == "set" and "profile" not in item:
        base["expected"] = pd.Series(
            [0.25, 0.5], index=pd.date_range("2026-01-01", periods=2, freq="h")
        )
    note = {
        "tool": "upload_timeseries",
        "items": [{**base, **item}],
        "revision": 3,
        "state": {},
        "store_before": {},
        "tables_before": {},
    }
    row = {"stored": None, "in_table": False, "table": None, "snapshots": 2}
    read = {
        "revision_start": 3,
        "revision_end": 3,
        "rows": {"generators/p_max_pu/G1": row},
        "state": {},
        "store_after": {},
        "tables_after": {},
    }
    return note, read, row


def _series(values, index=None):
    import pandas as pd

    return pd.Series(
        values,
        index=index
        if index is not None
        else pd.date_range("2026-01-01", periods=2, freq="h"),
    )


def test_no_note_or_a_noted_error_is_uncertain():
    assert series_readback.classify(None, {})["reason"] == "no_submission"
    assert series_readback.classify({"error": True}, {})["reason"] == "no_submission"


def test_an_unreadable_or_errored_read_is_uncertain():
    note, _, _ = _pair()
    assert series_readback.classify(note, None)["reason"] == "readback_failed"
    assert series_readback.classify(note, {"error": "x"})["reason"] == "readback_failed"


def test_a_moved_revision_is_uncertain():
    note, read, _ = _pair()
    for key in ("revision_start", "revision_end"):
        moved = {**read, key: 4}
        assert series_readback.classify(note, moved)["reason"] == "revision_moved"


def test_a_call_naming_no_series_is_uncertain():
    note, read, _ = _pair()
    assert (
        series_readback.classify({**note, "items": []}, read)["reason"]
        == "not_comparable"
    )


def test_values_close_compare_none_without_shared_labels_or_on_a_multiindex():
    import pandas as pd

    expected = _series([0.25, 0.5])
    assert series_readback._close(expected, _series([0.25, 0.5])) is True
    assert series_readback._close(expected, _series([0.25, 0.6])) is False
    assert series_readback._close(expected, None) is None
    other = pd.date_range("2030-01-01", periods=2, freq="h")
    assert series_readback._close(expected, _series([0.25, 0.5], other)) is None
    multi = pd.MultiIndex.from_arrays([[2030, 2030], list(expected.index)])
    assert series_readback._close(expected, _series([0.25, 0.5], multi)) is None
    assert series_readback._close(outcomes.UNCOMPARABLE, expected) is None


def test_a_generated_series_must_be_stored_finite_and_cover_the_snapshots():
    item = {"profile": "load_daily", "peak": 0.2}
    row = {"stored": _series([0.1, 0.2]), "snapshots": 2}
    assert series_readback._generated_ok(item, row) is True
    assert series_readback._generated_ok(item, {**row, "stored": None}) is False
    assert series_readback._generated_ok(item, {**row, "snapshots": 3}) is False
    assert (
        series_readback._generated_ok(
            item, {**row, "stored": _series([0.1, float("nan")])}
        )
        is False
    )
    assert (
        series_readback._generated_ok({"profile": "constant", "peak": 0.1}, row)
        is False
    )


def test_a_stored_series_missing_from_the_network_table_is_not_completed():
    note, read, row = _pair()
    row.update(stored=_series([0.25, 0.5]), in_table=False, table=None)
    assert series_readback.classify(note, read)["outcome"] != "completed"
    row.update(in_table=True, table=_series([0.25, 0.5]))
    assert series_readback.classify(note, read)["outcome"] == "completed"


def test_a_series_that_cannot_be_compared_is_uncertain_not_completed():
    import pandas as pd

    note, read, row = _pair()
    row.update(
        stored=_series([0.25, 0.5], pd.date_range("2030-01-01", periods=2, freq="h")),
        in_table=True,
    )
    assert series_readback.classify(note, read)["reason"] == "not_comparable"


def test_read_without_a_note_or_in_another_context_reads_an_error(baseline):
    assert series_readback.read(None) == {"error": "no_note"}
    assert series_readback.read({"error": True}) == {"error": "no_note"}
    note = outcomes.note_write(
        "delete_timeseries",
        {"component": "generators", "name": "G1", "attribute": "p_max_pu"},
    )
    assert "error" not in series_readback.read(note)
    assert series_readback.read({**note, "ctx": object()}) == {"error": "other_context"}


def test_a_load_upload_ignores_a_stray_attribute_argument(baseline):
    note = outcomes.note_write(
        "upload_load_profile",
        {
            "csv_content_b64": base64.b64encode(
                b"snapshot,L1\n2026-01-01 00:00,3\n"
            ).decode(),
            "attribute": "q_set",
        },
    )
    assert [(i["list"], i["attr"]) for i in note["items"]] == [("loads", "p_set")]


def test_one_series_stored_and_one_not_is_partial():
    import copy

    note, read, row = _pair()
    second = {**note["items"][0], "name": "G2"}
    note["items"].append(second)
    row.update(stored=_series([0.25, 0.5]), in_table=True, table=_series([0.25, 0.5]))
    read["rows"]["generators/p_max_pu/G2"] = {
        "stored": None,
        "in_table": False,
        "table": None,
        "snapshots": 2,
    }
    verdict = series_readback.classify(copy.deepcopy(note), read)
    assert verdict["outcome"] == "partial"
    assert verdict["counts"]["done"] == 1 and verdict["counts"]["not_done"] == 1


def test_an_uncomparable_state_diff_is_uncertain():
    note, read, row = _pair()
    row.update(stored=_series([0.25, 0.5]), in_table=True, table=_series([0.25, 0.5]))
    read["state"] = outcomes.UNCOMPARABLE
    assert series_readback.classify(note, read)["reason"] == "not_comparable"


def test_an_upload_on_a_network_with_native_series_is_completed(baseline):
    # Growing the snapshots backs the network's own series up into the store.
    PyPSAService.get_active_context().network.generators_t.p_max_pu["G1"] = [0.9, 0.8]
    args = {
        "component": "loads",
        "name": "L1",
        "attribute": "p_set",
        "csv_content": "snapshot,L1\n2026-01-01 00:00,3\n2026-01-01 01:00,4\n2026-01-01 02:00,5\n",
    }
    note = outcomes.note_write("upload_timeseries", args)
    chat_tools.upload_timeseries(**args)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_every_matching_column_of_an_upload_is_a_target(baseline):
    note = outcomes.note_write(
        "upload_timeseries",
        {
            "component": "generators",
            "name": "G1",
            "attribute": "p_max_pu",
            "csv_content": "snapshot,G1,G9\n2026-01-01 00:00,0.2,1\n",
        },
    )
    assert [i["name"] for i in note["items"]] == ["G1"]  # G9 is no generator


def test_a_delete_of_a_series_that_was_not_there_is_not_completed(baseline):
    note = outcomes.note_write(
        "delete_timeseries",
        {"component": "generators", "name": "G1", "attribute": "p_max_pu"},
    )
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_a_call_with_a_blank_name_has_nothing_to_read(baseline):
    for tool in ("delete_timeseries", "generate_exemplary_timeseries"):
        note = outcomes.note_write(
            tool, {"component": "generators", "name": " ", "attribute": "p_max_pu"}
        )
        assert outcomes.project_write(note)["reason"] == "not_comparable", tool


def test_a_handler_that_raised_after_storing_is_uncertain_not_failed(baseline):
    args = {
        "component": "generators",
        "name": "G1",
        "attribute": "p_max_pu",
        "csv_content": CSV,
    }
    note = outcomes.note_write("upload_timeseries", args)
    chat_tools.upload_timeseries(**args)  # stored, then "raised"
    assert outcomes.project_raised(note)["reason"] == "changed_before_error"


def test_a_zone_aware_index_still_compares(baseline):
    csv = "snapshot,G1\n2026-01-01 00:00:00+00:00,0.25\n2026-01-01 01:00:00+00:00,0.5\n"
    frame = series_readback._expected_frame("upload_timeseries", {"csv_content": csv})
    assert frame.index.tz is None and list(frame["G1"]) == [0.25, 0.5]


def test_an_excel_upload_is_parsed_by_its_filename(baseline):
    import io

    import pandas as pd

    buf = io.BytesIO()
    pd.DataFrame(
        {"G1": [0.25, 0.5]}, index=pd.date_range("2026-01-01", periods=2, freq="h")
    ).to_excel(buf)
    frame = series_readback._expected_frame(
        "upload_generator_profile",
        {
            "csv_content_b64": base64.b64encode(buf.getvalue()).decode(),
            "filename": "g.xlsx",
        },
    )
    assert list(frame["G1"]) == [0.25, 0.5]


LINK_B64 = base64.b64encode(CSV.replace("G1", "K1").encode()).decode()


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("upload_generator_profile", {"csv_content_b64": B64, "attribute": "p_max_pu"}),
        ("upload_link_profile", {"csv_content_b64": LINK_B64, "attribute": "p_max_pu"}),
    ],
)
def test_a_multi_column_upload_the_store_holds_wrongly_is_not_completed(
    baseline, harness, monkeypatch, tool, args
):
    chat_tools.batch_create_components("Bus", [{"name": "B2", "v_nom": 110}])
    chat_tools.batch_create_components(
        "Link", [{"name": "K1", "bus0": "B1", "bus1": "B2", "p_nom": 5}]
    )
    real = chat_tools.DISPATCHERS[tool]

    def lies(**kwargs):
        out = real(**kwargs)
        store = PyPSAService.get_user_ts()
        for key in list(store):
            store[key] = store[key] * 0 + 0.9
        return out

    monkeypatch.setitem(chat_tools.DISPATCHERS, tool, lies)
    verdict = _outcome(_stream(harness, tool, args))
    assert verdict["outcome"] != "completed", verdict


# ── GK B (87) probes: only what the call named may change ──────────────────

G1_ARGS = {
    "component": "generators",
    "name": "G1",
    "attribute": "p_max_pu",
    "csv_content": CSV,
}


def _with_other_series(baseline):
    """A second stored series (L1's p_set) the G1 upload does not name."""
    chat_tools.upload_timeseries(
        "loads", "L1", "p_set", "snapshot,L1\n2026-01-01 00:00,3\n2026-01-01 01:00,4\n"
    )


def _tamper(call):
    note = outcomes.note_write("upload_timeseries", G1_ARGS)
    chat_tools.upload_timeseries(**G1_ARGS)
    call(PyPSAService.get_active_context())
    return outcomes.project_write(note)


def test_another_stored_series_that_changed_is_an_extra_edit(baseline):
    _with_other_series(baseline)

    def change(ctx):
        store = PyPSAService.get_user_ts()
        store[("loads", "p_set", "L1")] = store[("loads", "p_set", "L1")] + 1

    verdict = _tamper(change)
    assert verdict["outcome"] == "partial" and verdict["reason"] == "extra_edits", (
        verdict
    )
    assert "/user_ts/loads/p_set/L1" in verdict["paths_extra"]


def test_another_stored_series_that_was_deleted_is_an_extra_edit(baseline):
    _with_other_series(baseline)
    verdict = _tamper(
        lambda ctx: PyPSAService.get_user_ts().pop(("loads", "p_set", "L1"))
    )
    assert verdict["outcome"] == "partial" and verdict["reason"] == "extra_edits", (
        verdict
    )


def test_another_series_changed_in_store_and_network_is_an_extra_edit(baseline):
    _with_other_series(baseline)

    def change(ctx):
        store = PyPSAService.get_user_ts()
        store[("loads", "p_set", "L1")] = store[("loads", "p_set", "L1")] + 1
        ctx.network.loads_t.p_set["L1"] = ctx.network.loads_t.p_set["L1"] + 1

    verdict = _tamper(change)
    assert verdict["outcome"] == "partial" and verdict["reason"] == "extra_edits", (
        verdict
    )


def test_a_wrong_value_in_the_targets_own_table_is_not_completed(baseline):
    def change(ctx):
        ctx.network.generators_t.p_max_pu["G1"] = [0.9, 0.9]

    assert _tamper(change)["outcome"] != "completed"


def test_a_target_stored_right_but_missing_from_the_table_is_not_completed(baseline):
    def change(ctx):
        ctx.network.generators_t.p_max_pu.drop(columns=["G1"], inplace=True)

    assert _tamper(change)["outcome"] != "completed"


def test_the_network_series_backed_up_into_the_store_is_no_extra_edit():
    note = {
        "items": [{"list": "loads", "attr": "p_set", "name": "L1"}],
        "state": {},
        "store_before": {},
        "tables_before": {("generators", "p_max_pu", "G1"): "h1"},
    }
    read = {
        "state": {},
        "store_after": {
            ("generators", "p_max_pu", "G1"): "h1",
            ("loads", "p_set", "L1"): "x",
        },
        "tables_after": {
            ("generators", "p_max_pu", "G1"): "h1",
            ("loads", "p_set", "L1"): "x",
        },
    }
    assert series_readback._extra(note, read, []) == []
    read["store_after"][("generators", "p_max_pu", "G1")] = (
        "other"  # not what the table held
    )
    assert series_readback._extra(note, read, []) == ["/user_ts/generators/p_max_pu/G1"]


def test_a_rebased_store_series_with_the_same_values_is_no_extra_edit():
    same = {("loads", "p_set", "L1"): "v"}
    note = {"items": [], "state": {}, "store_before": same, "tables_before": {}}
    read = {"state": {}, "store_after": dict(same), "tables_after": {}}
    assert series_readback._extra(note, read, []) == []


def test_a_series_table_may_change_only_with_the_snapshots_or_as_a_target():
    key = ("generators", "p_max_pu", "G1")
    note = {"items": [], "state": {}, "store_before": {}, "tables_before": {key: "a"}}
    read = {"state": {}, "store_after": {}, "tables_after": {key: "b"}}
    assert series_readback._extra(note, read, []) == ["/generators/p_max_pu/G1@table"]
    assert series_readback._extra(note, read, ["/snapshots"]) == []
    note["items"] = [{"list": key[0], "attr": key[1], "name": key[2]}]
    assert series_readback._extra(note, read, []) == []


def test_a_static_cell_and_provenance_paths_in_the_diff():
    note = {"items": [], "state": {}, "store_before": {}, "tables_before": {}}
    read = {"state": {}, "store_after": {}, "tables_after": {}}
    diff = [
        "/Generator/G1/marginal_cost",
        "/meta/x",
        "/snapshot_weightings",
        "/user_ts/$meta/a",
    ]
    assert series_readback._extra(note, read, diff) == ["/Generator/G1/marginal_cost"]


@pytest.mark.parametrize(
    ("profile", "values", "ok"),
    [
        ("load_daily", [0.7, 0.9], True),
        ("load_daily", [0.7, 3.0], False),  # above the peak
        ("load_daily", [0.1, 0.2], False),  # nowhere near the peak
        ("load_daily", [-0.1, 0.9], False),  # below zero
        ("load_daily", [0.5, 0.5], True),  # exactly half the peak is allowed
        ("load_daily", [0.0, 0.0], False),  # flat zero at a positive peak
        ("pv_solar", [0.0, 0.0], True),  # night
        ("pv_solar", [0.0, 1.5], False),
    ],
)
def test_a_generated_shape_stays_between_zero_and_its_peak(profile, values, ok):
    item = {"profile": profile, "peak": 1.0}
    row = {"stored": _series(values), "snapshots": 2}
    assert series_readback._generated_ok(item, row) is ok


def test_a_generated_profile_stored_at_the_wrong_peak_is_not_completed(
    baseline, harness, monkeypatch
):
    real = chat_tools.DISPATCHERS["generate_exemplary_timeseries"]
    monkeypatch.setitem(
        chat_tools.DISPATCHERS,
        "generate_exemplary_timeseries",
        lambda **kw: real(**{**kw, "peak": 5.0}),
    )
    args = {
        "component": "loads",
        "name": "L1",
        "attribute": "p_set",
        "profile": "load_daily",
        "peak": 1.0,
    }
    assert (
        _outcome(_stream(harness, "generate_exemplary_timeseries", args))["outcome"]
        != "completed"
    )


def test_a_zero_peak_load_daily_may_stay_at_zero():
    row = {"stored": _series([0.0, 0.0]), "snapshots": 2}
    assert series_readback._generated_ok({"profile": "load_daily", "peak": 0.0}, row)


def test_a_drop_needs_both_the_store_and_the_table_empty():
    for stored, in_table in ((_series([1.0, 1.0]), False), (None, True)):
        note, read, row = _pair("drop", before_present=True)
        row.update(stored=stored, in_table=in_table)
        assert series_readback.classify(note, read)["outcome"] != "completed"


def test_an_expected_series_missing_from_store_or_table_is_not_completed():
    exp = _series([0.25, 0.5])
    for stored, in_table, table in (
        (None, True, exp),
        (exp, False, None),
        (None, False, None),
    ):
        note, read, row = _pair()
        row.update(stored=stored, in_table=in_table, table=table)
        assert series_readback.classify(note, read)["outcome"] != "completed"


def test_a_generated_series_must_also_be_in_the_table():
    note, read, row = _pair(profile="constant", peak=0.5)
    note["items"][0].pop("expected", None)
    row.update(stored=_series([0.5, 0.5]), in_table=False, table=None)
    assert series_readback.classify(note, read)["outcome"] != "completed"


# ── GK B (87) round 3: labels count, and moved snapshots are still judged ──

CSV3 = (
    "snapshot,G1\n2026-01-01 00:00,0.25\n2026-01-01 01:00,0.5\n2026-01-01 02:00,0.75\n"
)


def test_a_store_series_shifted_by_an_hour_is_an_extra_edit(baseline):
    _with_other_series(baseline)

    def shift(ctx):
        store = PyPSAService.get_user_ts()
        s = store[("loads", "p_set", "L1")].copy()
        s.index = s.index + pd.Timedelta(hours=1)
        store[("loads", "p_set", "L1")] = s

    verdict = _tamper(shift)
    assert verdict["outcome"] == "partial" and verdict["reason"] == "extra_edits", (
        verdict
    )
    assert "/user_ts/loads/p_set/L1" in verdict["paths_extra"]


def test_a_non_target_table_edit_while_snapshots_move_is_an_extra_edit(baseline):
    args = {**G1_ARGS, "csv_content": CSV3}
    note = outcomes.note_write("upload_timeseries", args)
    chat_tools.upload_timeseries(**args)
    PyPSAService.get_active_context().network.loads_t.p_set["L1"] = 999.0
    verdict = outcomes.project_write(note)
    assert verdict["outcome"] == "partial" and verdict["reason"] == "extra_edits", (
        verdict
    )
    assert any("loads/p_set/L1" in p for p in verdict["paths_extra"]), verdict


def test_an_upload_that_grows_the_snapshots_is_completed(baseline):
    args = {**G1_ARGS, "csv_content": CSV3}
    note = outcomes.note_write("upload_timeseries", args)
    chat_tools.upload_timeseries(**args)
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_same_helper_judges_labels_values_and_new_rows():
    h = pd.date_range("2026-01-01", periods=2, freq="h")
    b = pd.Series([1.0, 2.0], index=h)
    grown = pd.Series(
        [1.0, 2.0, 0.0], index=pd.date_range("2026-01-01", periods=3, freq="h")
    )
    assert series_readback._same(b, b.copy(), False)
    assert not series_readback._same(
        b, pd.Series([1.0, 2.0], index=h + pd.Timedelta("1h")), False
    )
    assert not series_readback._same(b, b + 1, False)
    assert series_readback._same(b, grown, True)
    assert not series_readback._same(b, grown + 1, True)
    mixed = pd.Series(
        [1.0, 2.0, 5.0, 6.0], index=pd.date_range("2026-01-01", periods=4, freq="h")
    )
    assert not series_readback._same(b, mixed, True)  # two different new rows
    moved = pd.Series([1.0, 2.0], index=h + pd.Timedelta("9h"))
    # A same-length re-base is fine only onto exactly the new snapshots.
    assert series_readback._same(b, moved, True, moved.index)
    assert not series_readback._same(b, moved, True, h)
    assert not series_readback._same(b, moved, True)
    # Labels lost and the length changed: a change, not a pass.
    assert not series_readback._same(b, moved.iloc[:1], True, moved.index[:1])
    assert not series_readback._same(None, b, False) and series_readback._same(
        None, None, True
    )


def test_a_preexisting_entry_that_now_equals_its_table_is_still_an_extra_edit():
    key = ("loads", "p_set", "L1")
    h = pd.date_range("2026-01-01", periods=2, freq="h")
    old, new = pd.Series([1.0, 2.0], index=h), pd.Series([3.0, 4.0], index=h)
    d = series_readback._digest
    note = {
        "items": [],
        "state": {},
        "store_before": {key: d(old)},
        "tables_before": {key: d(new)},
        "frames_before": {"store": {key: old}, "tables": {key: new}},
    }
    read = {
        "state": {},
        "store_after": {key: d(new)},
        "tables_after": {key: d(new)},
        "frames_after": {"store": {key: new}, "tables": {key: new}},
    }
    assert series_readback._extra(note, read, []) == ["/user_ts/loads/p_set/L1"]


@pytest.mark.parametrize(
    ("values", "ok"), [([0.4, 0.45], False), ([0.5, 0.5], True), ([0.55, 0.5], True)]
)
def test_the_half_peak_edge_for_load_daily_both_sides(values, ok):
    row = {"stored": _series(values), "snapshots": 2}
    item = {"profile": "load_daily", "peak": 1.0}
    assert series_readback._generated_ok(item, row) is ok


def test_multi_column_targets_are_the_csv_columns_that_name_assets(baseline):
    csv = base64.b64encode(b"snapshot,G1,nope\n2026-01-01 00:00,0.5,1\n").decode()
    note = outcomes.note_write(
        "upload_generator_profile", {"csv_content_b64": csv, "attribute": "p_min_pu"}
    )
    assert [(i["list"], i["attr"], i["name"]) for i in note["items"]] == [
        ("generators", "p_min_pu", "G1")
    ]
    note = outcomes.note_write("upload_generator_profile", {"csv_content_b64": csv})
    assert note["items"][0]["attr"] == "p_max_pu"


@pytest.mark.parametrize(
    "args",
    [
        {"component": "", "name": "G1", "attribute": "p_max_pu"},
        {"component": "generators", "name": "G1", "attribute": ""},
        {"component": "generators", "name": "", "attribute": "p_max_pu"},
    ],
)
def test_a_blank_component_attr_or_name_reads_uncertain(baseline, args):
    for tool in ("delete_timeseries", "generate_exemplary_timeseries"):
        note = outcomes.note_write(tool, args)
        assert note["items"] == [], tool
        verdict = outcomes.project_write(note)
        assert verdict["outcome"] == "uncertain", tool
        assert verdict["reason"] == "not_comparable", tool


def test_a_series_missing_from_the_table_is_exactly_not_completed():
    note, read, row = _pair()
    row.update(stored=_series([0.25, 0.5]), in_table=False, table=None)
    verdict = series_readback.classify(note, read)
    assert verdict["outcome"] == "failed"


def test_a_store_series_shifted_while_the_snapshots_grow_is_an_extra_edit(baseline):
    _with_other_series(baseline)
    args = {**G1_ARGS, "csv_content": CSV3}
    note = outcomes.note_write("upload_timeseries", args)
    chat_tools.upload_timeseries(**args)
    store = PyPSAService.get_user_ts()
    s = store[("loads", "p_set", "L1")].copy()
    s.index = s.index + pd.Timedelta(hours=1)
    store[("loads", "p_set", "L1")] = s
    verdict = outcomes.project_write(note)
    assert verdict["outcome"] == "partial" and verdict["reason"] == "extra_edits", (
        verdict
    )
    assert "/user_ts/loads/p_set/L1" in verdict["paths_extra"]


def test_a_series_that_lost_its_labels_while_the_snapshots_grow_is_an_extra_edit(
    baseline,
):
    _with_other_series(baseline)
    args = {**G1_ARGS, "csv_content": CSV3}
    note = outcomes.note_write("upload_timeseries", args)
    chat_tools.upload_timeseries(**args)
    store = PyPSAService.get_user_ts()
    s = store[("loads", "p_set", "L1")]
    store[("loads", "p_set", "L1")] = s.iloc[:1]
    verdict = outcomes.project_write(note)
    assert verdict["outcome"] == "partial" and verdict["reason"] == "extra_edits", (
        verdict
    )
