"""A3.6 (AA 42, slice 1): the user-series tools read back the series store.

upload_timeseries, delete_timeseries, generate_exemplary_timeseries and the
three multi-column uploads get their `_outcome` from `harness.series_readback`:
the call's own request noted before the handler, an independent read of the
user-series store and `n.<list>_t` after it. A successful return with a wrong
read-back is not completed.
"""

import base64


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
