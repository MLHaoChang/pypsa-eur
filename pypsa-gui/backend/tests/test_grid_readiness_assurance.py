"""grid-readiness/1 (checked-results S9): scorecard rows checked by their declared rule."""

# ruff: noqa: F811 -- imported shared fixtures.
import json

import pytest

from harness import grid_readiness_calculations as R
from services.adequacy import grid_readiness as G
from tests.assurance_acceptance.support import approval, public_text
from tests.test_answer_assurance import checked  # noqa: F401
from tests.test_assurance_metrics import NumericalProvider
from tests.test_grid_readiness import (
    PROFILE,
    T,
    _harmonic_site,
    _project,
    _rows,
    _with_envelope,
)
from tests.test_workflow_tools import baseline  # noqa: F401


@pytest.fixture(autouse=True)
def private_store(tmp_path, monkeypatch):
    monkeypatch.setenv("PYPSAGUI_APP_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setenv("PYPSA_GUI_ANSWER_ASSURANCE_PROFILES", R.PROFILE)


def raw_for(rows):
    return {
        "version": 1,
        "profile": R.PROFILE,
        "entity_id": "network",
        "index": ["saved scorecard"],
        "grid_code": {"id": PROFILE, "title": "EU RfG"},
        "rows": rows,
        "unsaved_edits": False,
    }


def card(tmp_path, tid="eh_datacenter", dc_load=None):
    d, n = _project(tmp_path, tid, dc_load=dc_load)
    return G.grid_readiness(d, n, PROFILE)["rows"]


def scr_card(tmp_path, tid="eh_datacenter", dc_load=None, sk=None):
    """The card with the PoC's IBR capacity stated (50 MVA, above the template's
    44 MVA of converters), so the SCR row carries a checkable verdict (DC walk 05)."""
    d, n = _project(tmp_path, tid, dc_load=dc_load)
    n.buses.at["grid", "eh_ibr_mva"] = 50.0
    if sk is not None:
        n.buses.at["grid", "eh_sk_mva"] = sk
    return G.grid_readiness(d, n, PROFILE)["rows"]


def counts(rows):
    scope = {"version": 1, "profile": R.PROFILE, "entity_id": "network"}
    facts, _ = R.calculate(raw_for(rows), scope)
    return {f["metric"]: f["value"] for f in facts}


@pytest.mark.parametrize(
    "tid, dc_load",
    [
        ("eh_datacenter", {}),
        ("eh_datacenter", None),
        ("eh_h2_hub", None),
        ("eh_microgrid_staged", None),
    ],
)
def test_every_row_has_one_disposition_and_the_counts_add_up(tmp_path, tid, dc_load):
    rows = card(tmp_path, tid, dc_load)
    c = counts(rows)
    assert c["checked_pass"] + c["checked_warn"] + c["checked_fail"] + c[
        "not_checked"
    ] == len(rows)
    lines = R.notes(raw_for(rows), str)
    # The grid-code line, then at least one sentence per row (a caveat or an assumed limit adds more).
    assert lines[0].startswith("Against ")
    for row in rows:
        name = str(row.get("requirement") or row["id"])
        assert sum(1 for x in lines if x.startswith(name + " is ")) == 1, name


def test_each_declared_rule_checks_its_row(tmp_path):
    rows = {r["id"]: r for r in scr_card(tmp_path, "eh_datacenter", {})}
    for rid in ("scr", "ramp_rate", "rapid_voltage_change"):
        kind, verdict = R.disposition(rows[rid])
        assert kind == "checked" and verdict == rows[rid]["verdict"], rid
    reactive = dict(
        rows["reactive_range"], project_value=5.0, limit=4.0, verdict="pass"
    )
    assert R.disposition(reactive) == ("checked", "pass")
    assert "This is before mitigation. It is a screening upper bound." in "\n".join(
        R.notes(raw_for([rows["rapid_voltage_change"]]), str)
    )


@pytest.mark.parametrize(
    "swing, verdict",
    [
        (5.0, "pass"),  # both pass: d = 0.6791 %, bound 2.0100 %
        (
            20.0,
            "warn",
        ),  # the bound decides: d = 2.7164 % at the assumed X/R 4, bound 8.0399 %
        (22.09, "warn"),  # the voltage form decides: d = 3.0003 %
    ],
)
def test_the_voltage_change_row_re_judges_in_every_regime(tmp_path, swing, verdict):
    """AS-16: the stored value is the figure that decided the verdict, so no regime is a disagreement."""
    d, n = _with_envelope(tmp_path, swing=swing)
    row = _rows(G.grid_readiness(d, n, PROFILE))["rapid_voltage_change"]
    assert R.disposition(row) == ("checked", verdict)


def test_a_rounded_boundary_is_withheld_not_re_verdicted(tmp_path):
    # SCR 2.9996 at a stated 50 MVA: stored 3.0, the engine says warn
    row = _rows({"rows": scr_card(tmp_path, sk=149.98)})["scr"]
    assert R.disposition(row) == ("boundary_disagreement", "pass")
    assert counts([row]) == {
        "checked_pass": 0,
        "checked_warn": 0,
        "checked_fail": 0,
        "not_checked": 1,
    }


def test_unknown_not_scalar_and_categorical_are_named(tmp_path):
    rows = card(tmp_path, "eh_datacenter", None)
    kinds = {r["id"]: R.disposition(r)[0] for r in rows}
    assert kinds["ramp_rate"] == "unknown"  # no AI-training profile: no value
    assert kinds["lole"] == "not_scalar" and kinds["oscillation"] == "not_scalar"
    assert any(
        k.startswith("energization_peak:") and v == "not_scalar"
        for k, v in kinds.items()
    )
    assert kinds["grid_former"] == "categorical"
    text = "\n".join(R.notes(raw_for(rows), str))
    assert (
        "is not checked, because its verdict rests on inputs the scorecard does not store"
        in text
    )
    assert (
        "is not checked, because it is a yes-or-no requirement" in text
        and "is not checked, because an input is missing" in text
    )


@pytest.mark.parametrize("source", ["6-pulse", "12-pulse"])
def test_the_harmonic_row_is_not_scalar_since_its_verdict_reads_each_order(
    tmp_path, source
):
    row = _rows(G.grid_readiness(tmp_path, _harmonic_site(source), PROFILE))[
        "harmonic_distortion"
    ]
    assert row["project_value"] is not None
    assert R.disposition(row)[0] == "not_scalar"


def test_a_rule_that_is_not_the_codes_rule_is_withheld(tmp_path):
    row = _rows({"rows": scr_card(tmp_path, "eh_datacenter", {})})["scr"]
    loose = dict(row, rule={**row["rule"], "comparator": "<="})
    assert R.disposition(loose)[0] == "rule_mismatch"
    stray = dict(row, id="made_up_row")
    assert R.disposition(stray)[0] == "rule_mismatch"


# ── end to end ────────────────────────────────────────────────────────────


@pytest.fixture
def hub(baseline):
    ctx, _project_id, path = baseline
    T.BUILDERS["eh_datacenter"]().export_to_netcdf(str(path / "network.nc"))
    T.write_sidecars(path, "eh_datacenter")
    return ctx, path


def ask(checked, ctx, values):
    scope = {
        "version": 1,
        "profile": R.PROFILE,
        "project_id": ctx.project_uuid,
        "entity_id": "network",
        "retain": False,
    }
    return checked.run(
        NumericalProvider(values),
        message="Check the grid readiness.",
        checked_scope=scope,
    )


def test_a_checked_answer_states_counts_and_a_line_per_row(hub, checked):
    from harness import calculations

    ctx, _ = hub
    scope = {"version": 1, "profile": R.PROFILE, "entity_id": "network"}
    raw = calculations.scoped_source(ctx, scope)
    facts, _ = calculations.scoped_calculate(raw, scope)
    values = {f["metric"]: f["value"] for f in facts}
    frames = ask(checked, ctx, values)
    record = approval(frames)
    answer = checked.client.get("/api/chat/answers/" + record["answer_id"]).json()
    assert {b["metric"]: b["value"] for b in answer["blocks"]} == values
    text = public_text(frames)
    assert (
        "from the project's saved network" in text
        and "Short-circuit ratio at the connection point" in text
    )


def test_unsaved_edits_are_said(hub, checked):
    from harness import calculations
    from services import dirty_state

    ctx, _ = hub
    dirty_state.mark_dirty(ctx)
    raw = calculations.scoped_source(
        ctx, {"version": 1, "profile": R.PROFILE, "entity_id": "network"}
    )
    assert "Unsaved edits are not included." in R.notes(raw, str)


def test_no_saved_network_and_an_unknown_grid_code_are_refused(hub, checked):
    from harness import calculations
    from services import campus_electrical_service as ce

    ctx, path = hub
    scope = {"version": 1, "profile": R.PROFILE, "entity_id": "network"}
    (path / ce.SUBDIR).mkdir(exist_ok=True)
    (path / ce.SUBDIR / ce.SETTINGS_FILE).write_text(json.dumps({"profile": "nope"}))
    with pytest.raises(ValueError, match="unknown_grid_code_profile"):
        calculations.scoped_source(ctx, scope)
    (path / ce.NETWORK_FILE).unlink()
    with pytest.raises(ValueError, match="no_saved_project"):
        calculations.scoped_source(ctx, scope)


def test_an_edited_limit_makes_the_checked_evidence_stale(hub, checked):
    from fastapi import HTTPException

    from harness import calculations
    from services import assurance_records
    from services.adequacy import grid_limits

    ctx, path = hub
    scope = {
        "version": 1,
        "profile": R.PROFILE,
        "project_id": ctx.project_uuid,
        "entity_id": "network",
        "retain": False,
    }
    grid_limits.set_limit(path, "fault_level", source="code", note="TSO letter")
    record = assurance_records.capture_scoped(assurance_records.actor_id(), scope)
    assert assurance_records.evidence(
        assurance_records.actor_id(), record["evidence_id"]
    )
    rows = calculations.scoped_source(ctx, scope)["rows"]
    # A note-only edit leaves every row as it was; the sidecar's bytes still differ.
    grid_limits.set_limit(
        path, "fault_level", source="code", note="TSO letter, revised"
    )
    assert calculations.scoped_source(ctx, scope)["rows"] == rows
    with pytest.raises(HTTPException):
        assurance_records.evidence(assurance_records.actor_id(), record["evidence_id"])


def test_a_limits_file_appearing_makes_the_checked_evidence_stale(hub, checked):
    from fastapi import HTTPException

    from harness import calculations
    from services import assurance_records
    from services.adequacy import grid_limits

    ctx, path = hub
    scope = {
        "version": 1,
        "profile": R.PROFILE,
        "project_id": ctx.project_uuid,
        "entity_id": "network",
        "retain": False,
    }
    assert not (path / grid_limits.SIDECAR_NAME).exists()
    assert calculations.scoped_source(ctx, scope)["limits_sha256"] is None
    record = assurance_records.capture_scoped(assurance_records.actor_id(), scope)
    assert assurance_records.evidence(
        assurance_records.actor_id(), record["evidence_id"]
    )
    grid_limits.set_limit(path, "fault_level", source="code", note="TSO letter")
    assert calculations.scoped_source(ctx, scope)["limits_sha256"] is not None
    with pytest.raises(HTTPException):
        assurance_records.evidence(assurance_records.actor_id(), record["evidence_id"])


def test_a_limits_edit_during_the_read_is_refused_by_name(hub, checked, monkeypatch):
    from harness import calculations
    from services.adequacy import grid_limits

    ctx, path = hub
    read = G.grid_readiness_for
    edits = iter(range(1000))

    def edited_mid_read(project, **kw):
        card = read(project, **kw)
        grid_limits.set_limit(
            path, "fault_level", source="code", note=f"edit {next(edits)}"
        )
        return card

    monkeypatch.setattr(G, "grid_readiness_for", edited_mid_read)
    with pytest.raises(ValueError, match="limits_changed_during_read"):
        calculations.scoped_source(
            ctx, {"version": 1, "profile": R.PROFILE, "entity_id": "network"}
        )
    frames = ask(checked, ctx, {})
    reasons = {
        s["reason"]
        for s in approval(frames)["receipt"]["result_slots"]
        if s["disposition"] != "answered"
    }
    assert reasons == {"limits_changed_during_read"}


@pytest.mark.parametrize("step", [20.0, 10.0])
def test_the_flicker_row_is_not_scalar_since_its_verdict_reads_pst_and_plt(
    tmp_path, step
):
    from tests.test_grid_readiness import _flicker_site

    row = _rows(G.grid_readiness(tmp_path, _flicker_site(step=step), PROFILE))[
        "flicker"
    ]
    assert row["project_value"] is not None
    assert R.disposition(row)[0] == "not_scalar"


EXCLUDED = [
    {
        "id": "ramp_rate",
        "requirement": "Connection ramp rate",
        "reason": "off-grid: the tie is open",
    },
    {
        "id": "energization_peak:2030",
        "requirement": "Energization peak 2030",
        "reason": "off-grid: the tie is open",
    },
]


def test_checked_source_names_excluded_rows_and_why():
    raw = {**raw_for([]), "excluded": EXCLUDED}
    lines = R.notes(raw, str)
    assert (
        "Connection ramp rate is left out because off-grid: the tie is open." in lines
    )
    assert (
        "Energization peak 2030 is left out because off-grid: the tie is open." in lines
    )
    assert any("not applicable" in x for x in lines)
    assert not any("left out as not applicable" in x for x in R.notes(raw_for([]), str))


def test_report_chapter_names_excluded_rows_and_why():
    from services.reports import chapters as C

    src = {"profile": {"id": PROFILE}, "rows": [], "summary": {}, "excluded": EXCLUDED}
    payload = C.grid_readiness_payload(src)
    text = "\n".join(C.grid_readiness_disclosures(payload))
    assert (
        "Connection ramp rate (off-grid: the tie is open)" in text
        and "Energization peak 2030" in text
    )
    plain = C.grid_readiness_payload({**src, "excluded": []})
    assert "excluded" not in plain
    assert "left out" not in "\n".join(C.grid_readiness_disclosures(plain))


def test_a_live_tool_answer_with_unsaved_edits_is_no_checker_mismatch(hub, checked):
    """GK A 31 C1 (DC walkthrough 04): campus_grid_readiness reads the loaded
    network, unsaved edits included; the checked answer recomputes from the
    saved file. The live answer never reaches that checker (a checked turn
    refuses the tool), so an unsaved edit that changes a row is no mismatch."""
    from harness import assurance, calculations
    from services import chat_tools, dirty_state, project_registry

    ctx, _ = hub
    assert "campus_grid_readiness" not in assurance.CHECKED_TOOLS
    dirty_state.mark_dirty(ctx)  # the loaded network is not the saved DC template
    with chat_tools._acting() as (db, user):
        project = project_registry.resolve_project(db, user, ctx.project_uuid)
    saved = {r["id"]: r for r in G.grid_readiness_for(project, source="saved")["rows"]}
    live = chat_tools.campus_grid_readiness(ctx.project_uuid)
    assert live["network"] == "live"
    assert any(
        (r.get("project_value"), r["verdict"])
        != (
            saved.get(r["id"], {}).get("project_value"),
            saved.get(r["id"], {}).get("verdict"),
        )
        for r in live["rows"]
    )
    scope = {"version": 1, "profile": R.PROFILE, "entity_id": "network"}
    raw = calculations.scoped_source(ctx, scope)
    facts, _ = calculations.scoped_calculate(raw, scope)
    frames = ask(checked, ctx, {f["metric"]: f["value"] for f in facts})
    assert approval(frames)["verdict"] != "limited"
    assert "couldn't verify" not in public_text(frames)


# ── AA-10 R2: hand rows straddling each rule's boundary (GK B (72) R2 conditions) ──


def _row(rid, value, limit, rule, verdict):
    return {
        "id": rid,
        "requirement": rid,
        "limit": limit,
        "unit": "",
        "project_value": value,
        "verdict": verdict,
        "assumed": False,
        "rule": rule,
    }


def test_hand_rows_give_hand_counts_with_boundaries_on_the_documented_side():
    """Each row states its stored verdict, which _judge must reproduce. Thresholds
    are the registered rule constants, never restated here."""
    ramp_tol = G.RULE_RAMP["tolerance"]
    rows = [
        # SCR, ">=" with zero tolerance: at the limit is met, so pass (the "=" side).
        _row("scr", 3.0, 3.0, G.RULE_SCR, "pass"),
        # SCR below the limit: otherwise = warn.
        _row("scr", 2.5, 3.0, G.RULE_SCR, "warn"),
        # Ramp, "<=" plus its tolerance: limit + tolerance is still met, so pass.
        _row("ramp_rate", 10.0 + ramp_tol, 10.0, G.RULE_RAMP, "pass"),
        # Ramp just past the tolerance band: otherwise = fail.
        _row("ramp_rate", 10.0 + 4 * ramp_tol, 10.0, G.RULE_RAMP, "fail"),
        # Voltage unbalance, "<=": well over, otherwise = warn.
        _row("voltage_unbalance", 3.0, 2.0, G.RULE_UNBALANCE, "warn"),
        # Stored "pass" that the rule re-judges as fail: withheld, counted not_checked.
        _row("ramp_rate", 12.0, 10.0, G.RULE_RAMP, "pass"),
        # No value: not checked.
        _row("reactive_range", None, 0.95, G.RULE_REACTIVE, "unknown"),
    ]
    # pass: rows 1, 3; warn: rows 2, 5; fail: row 4; not checked: rows 6, 7.
    assert counts(rows) == {
        "checked_pass": 2,
        "checked_warn": 2,
        "checked_fail": 1,
        "not_checked": 2,
    }


def test_a_verdict_flipped_at_the_boundary_moves_one_count():
    at = [_row("scr", 3.0, 3.0, G.RULE_SCR, "pass")]
    below = [
        _row("scr", 3.0 - 1e-12, 3.0, G.RULE_SCR, "warn")
    ]  # zero tolerance: any shortfall warns
    assert counts(at) == {
        "checked_pass": 1,
        "checked_warn": 0,
        "checked_fail": 0,
        "not_checked": 0,
    }
    assert counts(below) == {
        "checked_pass": 0,
        "checked_warn": 1,
        "checked_fail": 0,
        "not_checked": 0,
    }


def test_every_verdict_reads_in_the_panels_words(monkeypatch):
    """UX 41 (#2401): the card says Pass, Warn, Fail and Unknown as the Grid readiness panel does."""
    assert R.VERDICT_WORDS == {
        "pass": "Pass",
        "warn": "Warn",
        "fail": "Fail",
        "unknown": "Unknown",
    }
    monkeypatch.setattr(
        R, "disposition", lambda row, registered=None: ("checked", row["verdict"])
    )
    row = {
        "id": "scr",
        "requirement": "Short-circuit ratio",
        "unit": "",
        "rule": {"comparator": ">="},
        "project_value": 5.0,
        "limit": 3.0,
    }
    for key, word in R.VERDICT_WORDS.items():
        raw = {**raw_for([]), "rows": [{**row, "verdict": key}]}
        notes = R.notes(raw, str)
        assert f"The verdict is {word}." in "\n".join(notes), key
        assert f"The verdict is {key}." not in "\n".join(notes), key
