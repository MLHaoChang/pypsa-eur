"""A3.6 (AA 42, slice 2c): import_library_series and set_active_profile are read back.

import_library_series gets its `_outcome` from the organization's Library
(series list and stored values against the upload); set_active_profile from the
profile store. A successful return with a wrong read-back is not completed.
"""

import pandas as pd
import pytest

from harness import effect_map, library_readback, outcomes
from services import chat_tools, llm_config
from tests.test_assistant_b2a_tools import _csv, _project, _upload


def _lib_note(fid, name="spot"):
    return outcomes.note_write("import_library_series", {"file_id": fid, "name": name})


@pytest.fixture
def lib(client, install_network, tmp_projects_dir):
    _project(install_network, tmp_projects_dir)
    return _upload("P", _csv(n=24, freq="h"))


def _put(name, values, index=None):
    """Another Library series, stored directly."""
    from services import library_acl
    from services.library import series_store as S

    with chat_tools._acting() as (db, user):
        idx = (
            index
            if index is not None
            else pd.date_range("2030-01-01", periods=len(values), freq="h")
        )
        S.put_series(
            db,
            library_acl.org_of(db, user),
            name,
            pd.Series(values, index=idx),
            {"source": "upload"},
        )


def test_the_store_tools_are_verified():
    for tool in outcomes.STORE_TOOLS:
        assert effect_map.EFFECTS[tool] == "read_back", tool


def test_an_import_stored_as_uploaded_is_completed(lib):
    note = _lib_note(lib)
    chat_tools.import_library_series(file_id=lib, name="spot")
    out = outcomes.project_write(note)
    assert out["outcome"] == "completed", out


def test_an_import_that_stored_nothing_is_failed(lib):
    out = outcomes.project_write(_lib_note(lib))
    assert out["outcome"] == "failed" and out["reason"] == "not_stored", out


def test_an_import_under_another_name_is_not_completed(lib):
    note = _lib_note(lib, "spot")
    chat_tools.import_library_series(file_id=lib, name="other")
    out = outcomes.project_write(note)
    assert out["outcome"] != "completed", out


def test_an_import_holding_other_values_is_not_completed(lib):
    note = _lib_note(lib)
    _put("spot", [1.0, 2.0, 3.0])  # the handler "stored" something else
    out = outcomes.project_write(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "not_as_requested", out


def test_an_import_that_also_wrote_another_series_is_partial(lib):
    note = _lib_note(lib)
    chat_tools.import_library_series(file_id=lib, name="spot")
    _put("stray", [1.0, 2.0])
    out = outcomes.project_write(note)
    assert out["outcome"] == "partial" and out["paths_extra"] == ["/library/stray"], out


def test_a_second_identical_import_is_completed(lib):
    chat_tools.import_library_series(file_id=lib, name="spot")
    note = _lib_note(lib)
    chat_tools.import_library_series(
        file_id=lib, name="spot"
    )  # same content: same version
    assert outcomes.project_write(note)["outcome"] == "completed"


def test_an_import_that_raised_before_storing_is_failed(lib):
    note = _lib_note(lib)
    assert outcomes.project_raised(note)["outcome"] == "failed"
    chat_tools.import_library_series(file_id=lib, name="spot")
    assert outcomes.project_raised(note)["outcome"] == "uncertain"


def test_an_unreadable_upload_reads_uncertain(lib):
    note = outcomes.note_write(
        "import_library_series", {"file_id": "nope", "name": "spot"}
    )
    out = outcomes.project_write(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "no_submission", out


# ── set_active_profile ──────────────────────────────────────────────────────


@pytest.fixture
def profiles(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path))
    return llm_config.load_profiles()[1]


def test_a_switch_read_back_is_completed(profiles):
    note = outcomes.note_write("set_active_profile", {"profile_id": "anthropic-opus"})
    assert note["before"]["active"] == "anthropic-sonnet"
    llm_config.set_active("anthropic-opus")
    out = outcomes.project_write(note)
    assert out["outcome"] == "completed", out


def test_a_switch_that_changed_nothing_is_failed(profiles):
    note = outcomes.note_write("set_active_profile", {"profile_id": "anthropic-opus"})
    out = outcomes.project_write(note)
    assert out["outcome"] == "failed" and out["reason"] == "not_as_requested", out


def test_a_switch_to_another_profile_is_not_completed(profiles):
    note = outcomes.note_write("set_active_profile", {"profile_id": "anthropic-opus"})
    llm_config.set_active("anthropic-sonnet")
    llm_config.set_active("anthropic-opus")
    llm_config.set_active("anthropic-sonnet")
    out = outcomes.project_write(note)
    assert out["outcome"] != "completed", out


def test_a_switch_that_also_rewrote_a_profile_is_partial(profiles, monkeypatch):
    note = outcomes.note_write("set_active_profile", {"profile_id": "anthropic-opus"})
    llm_config.set_active("anthropic-opus")
    read = library_readback.read(note)
    read["after"]["profiles"]["anthropic-sonnet"] = "changed"
    out = library_readback.classify(note, read)
    assert out["outcome"] == "partial" and out["paths_extra"] == [
        "/profiles/anthropic-sonnet"
    ], out


def test_a_raised_switch_reads_failed_only_while_unchanged(profiles):
    note = outcomes.note_write("set_active_profile", {"profile_id": "anthropic-opus"})
    assert outcomes.project_raised(note)["outcome"] == "failed"
    llm_config.set_active("anthropic-opus")
    assert outcomes.project_raised(note)["outcome"] == "uncertain"


def test_an_import_with_the_right_length_but_other_values_is_not_completed(lib):
    note = _lib_note(lib)
    _put("spot", [float(i) * 7 + 100 for i in range(24)])
    out = outcomes.project_write(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "not_as_requested", out


def test_an_empty_expectation_is_never_completed(lib):

    note = _lib_note(lib)
    chat_tools.import_library_series(file_id=lib, name="spot")
    read = library_readback.read(note)
    note["expected"] = note["expected"].iloc[:0]
    read["stored"] = read["stored"].iloc[:0]
    assert library_readback.classify(note, read)["outcome"] != "completed"


def test_another_organization_reads_uncertain(lib):
    note = _lib_note(lib)
    note["org"] = "someone-else"
    assert library_readback.read(note)["error"] == "other_org"
    assert (
        library_readback.classify(note, library_readback.read(note))["outcome"]
        == "uncertain"
    )


def test_an_import_stamped_in_another_zone_or_date_is_not_completed(lib):
    note = _lib_note(lib)
    values = note["expected"].to_numpy()
    _put(
        "spot",
        values,
        pd.date_range("2030-06-01", periods=len(values), freq="h", tz="Asia/Tokyo"),
    )
    assert outcomes.project_write(note)["outcome"] != "completed"


def test_an_import_shifted_by_a_day_is_not_completed(lib):
    note = _lib_note(lib)
    values = note["expected"].to_numpy()
    _put("spot", values, pd.date_range("2030-01-02", periods=len(values), freq="h"))
    out = outcomes.project_write(note)
    assert out["outcome"] != "completed", out


def test_a_zone_beside_naive_timestamps_reads_no_note(lib):
    # The library's own rule (422): the note cannot form an expectation.
    note = outcomes.note_write(
        "import_library_series",
        {"file_id": lib, "name": "spot", "timezone": "Europe/Berlin"},
    )
    assert note.get("error")
    assert outcomes.project_write(note)["reason"] == "no_submission"


# ── GK B asks on 2980626b ───────────────────────────────────────────────────


def _synthetic(expected, stored, before=None, after=None, name="spot"):
    note = {
        "tool": "import_library_series",
        "name": name,
        "expected": expected,
        "before": before or {},
    }
    read = {
        "after": after if after is not None else {name: ("v1", "h1")},
        "stored": stored,
    }
    return note, read


def _hourly(values):
    return pd.Series(
        values, index=pd.date_range("2030-01-01", periods=len(values), freq="h")
    )


def test_a_store_read_that_raises_reads_uncertain(lib, monkeypatch):
    note = _lib_note(lib)

    def boom(*a, **k):
        raise RuntimeError("store down")

    monkeypatch.setattr(library_readback, "_library", boom)
    assert library_readback.read(note) == {"error": "readback_failed"}
    out = outcomes.project_write(note)
    assert out["outcome"] == "uncertain" and out["reason"] == "readback_failed", out


def test_a_value_just_over_the_relative_tolerance_is_not_completed():
    exp = _hourly([100.0, 200.0])
    over = _hourly([100.0 * (1 + 2e-9), 200.0])
    note, read = _synthetic(exp, over, before={"spot": ("v0", "h0")})
    out = library_readback.classify(note, read)
    assert out["reason"] == "not_as_requested" and out["outcome"] == "uncertain", out
    within = _hourly([100.0 * (1 + 5e-10), 200.0])
    note, read = _synthetic(exp, within)
    assert library_readback.classify(note, read)["outcome"] == "completed"


def test_a_value_just_over_the_absolute_tolerance_is_not_completed():
    exp = _hourly([0.0, 1.0])
    over = _hourly([1e-11, 1.0])
    note, read = _synthetic(exp, over)
    assert library_readback.classify(note, read)["reason"] == "not_as_requested"
    within = _hourly([5e-13, 1.0])
    note, read = _synthetic(exp, within)
    assert library_readback.classify(note, read)["outcome"] == "completed"


def test_a_switch_that_changed_the_store_but_left_another_profile_active(profiles):
    note = outcomes.note_write("set_active_profile", {"profile_id": "anthropic-opus"})
    read = library_readback.read(note)
    read["after"]["profiles"]["anthropic-sonnet"] = "changed"
    out = library_readback.classify(note, read)
    assert out["outcome"] == "uncertain" and out["reason"] == "not_as_requested", out


def test_nothing_stored_beside_another_changed_series_reads_uncertain():
    exp = _hourly([1.0, 2.0])
    note, read = _synthetic(
        exp, None, before={"other": ("v1", "h1")}, after={"other": ("v2", "h2")}
    )
    out = library_readback.classify(note, read)
    assert out["outcome"] == "uncertain" and out["reason"] == "not_stored", out
    assert out["paths_extra"] == ["/library/other"]
    # with the store untouched it is a plain failure
    note, read = _synthetic(exp, None, after={})
    out = library_readback.classify(note, read)
    assert out["outcome"] == "failed" and out["reason"] == "not_stored", out


def test_a_raised_import_that_changed_another_series_reads_uncertain():
    exp = _hourly([1.0, 2.0])
    note, read = _synthetic(
        exp, None, before={"other": ("v1", "h1")}, after={"other": ("v2", "h2")}
    )
    import unittest.mock as m

    with m.patch.object(library_readback, "read", return_value=read):
        out = library_readback.project_raised(note)
    assert out == {"outcome": "uncertain", "reason": "changed_before_error"}, out


def test_the_store_tools_are_write_tools():
    assert outcomes.STORE_TOOLS <= outcomes.WRITE_TOOLS
