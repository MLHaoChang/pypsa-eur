"""The study basis (DC chain 40): one record of the system boundary and the
study criteria that every chain stage reads its limits from.

`services.study_chain.basis` holds the schema, the defaults and the reader
(`limits_for`); `services.study_chain` stores it in `metadata.json["study_chain"]`
and pins the criteria a stage judged in its record. Issue:
`.scratch/dc-template-study-chain/issues/40-study-basis-record-boundary-and-criteria.md`.
"""

from __future__ import annotations

import copy
import json
import math
import pathlib
import re
import shutil
import threading
import time

import pytest

from project_templates.eh_templates import TEMPLATE_META
from services import project_meta, study_chain
from services.study_chain import NetworkProbe
from services.study_chain import basis as B
from services.study_chain import record as R

TEMPLATES = pathlib.Path(__file__).resolve().parents[1] / "project_templates"
NET = NetworkProbe("net-a", None)


def _template_files(tid):
    d = TEMPLATES / tid
    marker = (
        json.loads((d / "eh_template.json").read_text())
        if (d / "eh_template.json").exists()
        else TEMPLATE_META[tid]
    )
    config = (
        json.loads((d / "solver_config.json").read_text())
        if (d / "solver_config.json").exists()
        else {}
    )
    return marker, config


@pytest.fixture
def proj(tmp_path):
    """A project made from the data-centre template's own files."""
    for name in ("eh_template.json", "solver_config.json"):
        shutil.copy(TEMPLATES / "eh_datacenter" / name, tmp_path / name)
    (tmp_path / "metadata.json").write_text(
        json.dumps({"name": "p", "parent_project": None})
    )
    return tmp_path


@pytest.fixture
def basis():
    return B.default_basis(*_template_files("eh_datacenter"))


def _with(basis, cid, **fields):
    out = copy.deepcopy(basis)
    out["criteria"][cid].update(fields)
    return out


def _without(basis, cid, field):
    out = copy.deepcopy(basis)
    del out["criteria"][cid][field]
    return out


# The solver-settings field that holds each SETTINGS_CRITERIA value (DC 40b),
# with the setting's own form of a criterion value.
SETTING_OF = {
    "availability": lambda v: {"target_lole_h": v},
    "co2": lambda v: {"co2_limit_t_per_yr": v},
    "cfe": lambda v: {"min_cfe_share": v / 100.0},
    "cost_basis": lambda v: {"finance": {"currency": "EUR", "currency_year": v}},
}


def _set_setting(proj, cid, value):
    """Set criterion ``cid`` where it lives: the project's solver settings."""
    path = proj / "solver_config.json"
    config = json.loads(path.read_text())
    config.update(SETTING_OF[cid](value))
    path.write_text(json.dumps(config))


# ── validation ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "field, words",
    [
        ("unit", "thd has no unit"),
        ("source", "thd has no source"),
        ("pass_rule", "thd has no pass rule"),
    ],
)
def test_a_criterion_missing_a_unit_source_or_pass_rule_is_refused_with_a_reason(
    basis, field, words
):
    with pytest.raises(B.BasisError, match=words):
        B.validate(_without(basis, "thd", field))


@pytest.mark.parametrize(
    "cid, fields, words",
    [
        ("thd", {"value": math.nan}, "thd: the value must be a finite number"),
        ("thd", {"value": math.inf}, "thd: the value must be a finite number"),
        (
            "voltage_band",
            {"value": [1.1, 0.9]},
            "voltage_band: the band's low end is above its high end",
        ),
        (
            "voltage_band",
            {"value": [0.9, math.inf]},
            "voltage_band: both band ends must be finite",
        ),
        ("poc_ramp", {"value": -1.0}, "poc_ramp: the value is outside 0 to inf"),
        (
            "frequency_band",
            {"value": [-1.0, 51.0]},
            "frequency_band: the band is outside",
        ),
        (
            "cfe",
            {"value": 101.0, "pass_rule": ">="},
            "cfe: the value is outside 0 to 100",
        ),
        (
            "frequency_band",
            {"value": 50.0},
            "frequency_band: the 'within' rule needs a band",
        ),
        ("thd", {"value": [1.0, 2.0]}, "thd: a band needs the 'within' rule, not '<='"),
        ("thd", {"pass_rule": "within"}, "thd: the pass rule must be one of <="),
        ("thd", {"unit": "pu"}, "thd: the unit must be %"),
        ("thd", {"source": "code", "cite": " "}, "thd: a grid-code criterion cites"),
        (
            "thd",
            {"source": "user_choice", "note": None},
            "thd: a user choice says where",
        ),
        ("thd", {"source": "assumed"}, "thd: the source must be one of"),
        ("thd", {"value": True}, "thd: the value must be a finite number"),
    ],
)
def test_each_bad_criterion_is_refused_naming_the_criterion_and_field(
    basis, cid, fields, words
):
    with pytest.raises(
        B.BasisError, match=words.replace("(", r"\(").replace("[", r"\[")
    ):
        B.validate(_with(basis, cid, **fields))


def test_an_unknown_or_missing_criterion_id_is_refused(basis):
    unknown = copy.deepcopy(basis)
    unknown["criteria"]["client_secret_limit"] = basis["criteria"]["thd"]
    with pytest.raises(B.BasisError, match="unknown id") as exc:
        B.validate(unknown)
    assert "client_secret_limit" not in str(exc.value)  # never echoes a stored key
    missing = copy.deepcopy(basis)
    del missing["criteria"]["pst"]
    with pytest.raises(B.BasisError, match="the criteria miss pst"):
        B.validate(missing)


def test_the_boundary_is_validated(basis):
    for bad in (
        {**basis["boundary"], "grid_role": "offshore"},
        {**basis["boundary"], "assets_in": "everything"},
        {**basis["boundary"], "poc": {"bus": 3}},
    ):
        with pytest.raises(B.BasisError):
            B.validate({**basis, "boundary": bad})


def test_a_value_is_never_echoed_in_a_refusal(basis):
    with pytest.raises(B.BasisError) as exc:
        B.validate(_with(basis, "thd", value=-123.456))
    assert "123.456" not in str(exc.value)


# ── defaults ─────────────────────────────────────────────────────────────────


def test_the_template_study_builds_a_default_basis_without_user_input(proj):
    state = study_chain.study_basis(proj)
    assert state["problem"] is None and state["default"] is True
    b = state["basis"]
    assert b["boundary"] == {
        "poc": {"bus": "grid", "link": "grid_import"},
        "assets_in": ["every component in the project network"],
        "assets_out": ["the public network beyond the point of connection"],
        "grid_role": "both",
    }
    c = b["criteria"]
    assert (c["availability"]["value"], c["availability"]["metric"]) == (3.0, "LOLE")
    assert c["poc_ramp"]["value"] == 4.0  # the template's connection_ramp row
    assert c["frequency_band"]["value"] == [49.0, 51.0]
    assert c["frequency_band"]["source"] == "code"
    assert c["voltage_band"]["value"] == [0.9, 1.1]
    assert (c["thd"]["value"], c["pst"]["value"]) == (3.0, 0.8)
    assert (c["cost_basis"]["value"], c["cost_basis"]["unit"]) == (
        2025,
        "EUR money year",
    )
    assert c["co2"]["pass_rule"] == c["cfe"]["pass_rule"] == "reported"


@pytest.mark.parametrize("tid", sorted(TEMPLATE_META))
def test_every_default_criterion_cites_a_code_or_is_a_user_choice(tid):
    b = B.default_basis(*_template_files(tid))
    assert set(b["criteria"]) == set(B.CRITERIA)
    for cid, c in b["criteria"].items():
        if c["source"] == "code":
            assert c["cite"].strip(), cid
        else:
            assert c["source"] == "user_choice" and c["note"].strip(), cid
        assert c["unit"].strip() and c["pass_rule"] in B.PASS_RULES, cid


def test_a_profile_limit_tagged_assumed_becomes_a_user_choice_and_code_cites_its_clause():
    from gridspine.templates.grid_codes import load_grid_code

    generic = B.study_limits(load_grid_code("generic_assumed"))
    assert {generic[c]["source"] for c in ("thd", "pst", "voltage_band")} == {
        "user_choice"
    }
    assert (
        generic["thd"]["note"]
        == load_grid_code("generic_assumed")["thd_limit_pct"]["clause"]
    )
    eu = load_grid_code("eu_rfg_dcc_ce")
    freq = B.study_limits(eu)["frequency_band"]
    row = next(r for r in eu["dynamic_requirements"] if r["id"] == "frequency_ranges")
    assert (
        freq["source"] == "code"
        and row["clause"] in freq["cite"]
        and eu["title"] in freq["cite"]
    )
    assert B.study_limits(eu, poc_kv=380.0)["voltage_band"]["value"] == [0.90, 1.05]


def test_extracted_limits_stay_user_choices_until_confirmed():
    profile = {
        "title": "t",
        "thd_limit_pct": {"value": 2.5, "clause": "p. 4", "source": "extracted"},
    }
    thd = B.study_limits(profile)["thd"]
    assert thd["source"] == "user_choice" and "not yet confirmed" in thd["note"]


def test_solver_settings_set_co2_cfe_and_the_cost_basis():
    marker, config = _template_files("eh_datacenter")
    config = {**config, "co2_limit_t_per_yr": 1000.0, "min_cfe_share": 0.9}
    c = B.default_basis(marker, config)["criteria"]
    assert (c["co2"]["value"], c["co2"]["pass_rule"]) == (1000.0, "<=")
    assert (c["cfe"]["value"], c["cfe"]["pass_rule"]) == (90.0, ">=")


def test_the_cfe_notes_are_full_sentences():
    """Reports issue 19: both CFE basis notes end with a full stop."""
    assert (
        B._cfe({"min_cfe_share": 0.9})["note"]
        == "the project's carbon-free energy target, set in Goal."
    )
    assert B._cfe({})["note"] == (
        "no carbon-free energy target set in Goal: the share is reported, not judged."
    )
    assert B._cfe({"min_cfe_share": 0})["note"].endswith(".")


def test_a_project_without_a_template_still_has_a_complete_basis(tmp_path):
    (tmp_path / "metadata.json").write_text(json.dumps({"name": "p"}))
    state = study_chain.study_basis(tmp_path)
    assert state["problem"] is None and set(state["basis"]["criteria"]) == set(
        B.CRITERIA
    )
    assert (
        state["basis"]["criteria"]["poc_ramp"]["value"] == 30.0
    )  # the generic profile's ramp
    assert state["basis"]["boundary"]["poc"] is None


# ── the reader ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("stage", R.STAGES)
def test_limits_for_returns_exactly_the_stage_criteria(basis, stage):
    assert list(B.limits_for(stage, basis)) == list(B.STAGE_CRITERIA[stage])
    assert set(B.STAGE_CRITERIA) == set(R.STAGES)
    assert set(B.STAGE_CRITERIA["report"]) == set(B.CRITERIA)


READERS = ("planning", "ram", "load", "report")
OVERRIDES = {
    "availability": 0.5,
    "poc_ramp": 2.5,
    "thd": 1.5,
    "pst": 0.6,
    "unbalance": 1.0,
    "frequency_band": [49.5, 50.5],
    "voltage_band": [0.95, 1.05],
    "co2": 7.0,
    "cfe": 7.0,
    "cost_basis": 2030,
}


@pytest.mark.parametrize("stage", READERS)
def test_planning_adequacy_smoothing_and_the_report_read_each_override_from_the_record(
    proj, stage
):
    """The walk: each criterion a reader judges is overridden in the stored
    basis, and the reader returns the stored value, not the default."""
    assert set(OVERRIDES) == set(B.CRITERIA)
    default = study_chain.study_basis(proj)["basis"]
    for cid in B.STAGE_CRITERIA[stage]:
        value = OVERRIDES[cid]
        if cid in B.SETTINGS_CRITERIA:
            # The settings hold these (DC 40b): set where they live; the
            # basis is stored so the walk reads a stored basis, not the default.
            _set_setting(proj, cid, value)
            study_chain.store_basis(proj, study_chain.study_basis(proj)["basis"])
        else:
            study_chain.override_criterion(proj, cid, value, "set for the reader walk")
        stored = study_chain.study_basis(proj)
        assert stored["default"] is False
        limits = B.limits_for(stage, stored["basis"])
        assert limits[cid]["value"] == value != default["criteria"][cid]["value"], cid


# ── storage ──────────────────────────────────────────────────────────────────


def test_override_keeps_unit_and_rule_and_validates(proj):
    out = study_chain.override_criterion(proj, "thd", 2.0, "the operator's allocation")
    assert out["criteria"]["thd"] == {
        "value": 2.0,
        "unit": "%",
        "pass_rule": "<=",
        "source": "user_choice",
        "note": "the operator's allocation",
    }
    with pytest.raises(B.BasisError, match="thd: a band needs"):
        study_chain.override_criterion(proj, "thd", [1.0, 2.0], "x")
    with pytest.raises(B.BasisError, match="thd: the value is outside"):
        study_chain.override_criterion(proj, "thd", -1.0, "x")
    with pytest.raises(B.BasisError, match="unknown criterion id"):
        study_chain.override_criterion(proj, "client_limit", 1.0, "x")
    with pytest.raises(B.BasisError, match="an override says why"):
        study_chain.override_criterion(proj, "thd", 1.0, "")
    assert study_chain.study_basis(proj)["basis"]["criteria"]["thd"]["value"] == 2.0


def test_a_code_criterion_overridden_drops_its_citation(proj):
    out = study_chain.override_criterion(
        proj, "frequency_band", [49.5, 50.5], "site choice"
    )
    assert out["criteria"]["frequency_band"]["source"] == "user_choice"
    assert "cite" not in out["criteria"]["frequency_band"]


def test_store_basis_refuses_an_invalid_basis_and_writes_nothing(proj, basis):
    with pytest.raises(B.BasisError):
        study_chain.store_basis(proj, _with(basis, "thd", value=math.nan))
    assert project_meta.read_key(proj, study_chain.META_KEY) is None


def test_a_bad_stored_basis_is_reported_never_read_as_the_default(proj, basis):
    """A direct write of the meta key goes through the same check on read."""
    bad = _with(basis, "pst", value=-1.0)
    project_meta.update_key(
        proj,
        study_chain.META_KEY,
        lambda _: {"schema_version": 1, "records": {}, "basis": bad},
    )
    state = study_chain.study_basis(proj)
    assert state["basis"] is None and state["default"] is False
    assert "pst" in state["problem"] and "invalid" in state["problem"]
    chain = study_chain.chain_state(proj, NET)
    assert chain["basis"]["basis"] is None and any(
        "pst" in p for p in chain["problems"]
    )
    with pytest.raises(study_chain.StudyChainStoreError, match="pst"):
        study_chain.override_criterion(proj, "thd", 2.0, "x")
    with pytest.raises(study_chain.StudyChainStoreError, match="nothing recorded"):
        study_chain.record_stage(
            proj, "ram", network_fingerprint="net-a", criteria=["availability"]
        )
    study_chain.store_basis(proj, basis)  # a whole valid basis repairs it
    assert study_chain.study_basis(proj)["basis"] == basis


def test_only_an_absent_basis_reads_as_the_default(proj, basis):
    assert study_chain.study_basis(proj)["default"] is True
    study_chain.record_stage(proj, "inputs")
    assert (
        study_chain.study_basis(proj)["default"] is True
    )  # records alone: still default
    study_chain.store_basis(proj, basis)
    assert study_chain.study_basis(proj)["default"] is False
    assert (
        study_chain.stored_records(proj)["inputs"]["stage"] == "inputs"
    )  # records kept


def test_an_unreadable_solver_config_is_a_problem(proj):
    (proj / "solver_config.json").write_text("{not json")
    state = study_chain.study_basis(proj)
    assert state["basis"] is None and "solver settings" in state["problem"]


# ── pins and fingerprints ────────────────────────────────────────────────────

#: A record as master stored it before the basis existed, and its fingerprint
#: there (commit 05138c3c): a record that judged no criterion keeps it.
OLD = {
    "stage": "ram",
    "status": "done",
    "reason": None,
    "ran_at": "2026-12-03T00:00:00+00:00",
    "inputs": {"ledger": {"k": "a"}, "network": "net", "upstream": {"inputs": "b"}},
    "artefacts": [{"kind": "run", "id": "r1"}],
    "assumptions": [],
    "constraints_out": [],
}
OLD_FP = "03b405f86d05a60b9762bc07d960da95fa0c308b1d872a5681cc592e85862f85"


def test_a_record_without_criteria_keeps_its_fingerprint():
    assert R.record_fingerprint(OLD) == OLD_FP
    assert "basis" not in R.validate(OLD)["inputs"]


def test_the_criterion_fingerprint_covers_value_unit_metric_and_rule_only(basis):
    thd = basis["criteria"]["thd"]
    fp = B.criterion_fingerprint(thd)
    assert B.FINGERPRINT_FIELDS == ("value", "unit", "metric", "pass_rule")
    for field, value in (
        ("cite", "another code"),
        ("note", "another note"),
        ("source", "code"),
    ):
        assert B.criterion_fingerprint({**thd, field: value}) == fp, field
    for field, value in (
        ("value", 2.9),
        ("unit", "pu"),
        ("metric", "THD95"),
        ("pass_rule", ">="),
    ):
        assert B.criterion_fingerprint({**thd, field: value}) != fp, field
    assert B.criterion_fingerprint(None) != fp


def _run_chain(proj):
    for stage in R.STAGES:
        kw = {"network_fingerprint": "net-a"} if stage in R.READS_NETWORK else {}
        study_chain.record_stage(proj, stage, criteria=B.STAGE_CRITERIA[stage], **kw)


def _states(proj):
    return {s["stage"]: s for s in study_chain.chain_state(proj, NET)["stages"]}


def test_each_stage_reports_the_criteria_it_judged(proj):
    _run_chain(proj)
    states = _states(proj)
    for stage in R.STAGES:
        assert (
            states[stage]["status"] == "done" and states[stage]["freshness"] == "fresh"
        )
        assert states[stage]["criteria_judged"] == sorted(B.STAGE_CRITERIA[stage])


def test_a_changed_criterion_changes_the_record_fingerprint_and_stales_its_readers(
    proj,
):
    _run_chain(proj)
    before = {
        s: R.record_fingerprint(r) for s, r in study_chain.stored_records(proj).items()
    }
    _set_setting(proj, "availability", 1.0)
    states = _states(proj)
    assert states["ram"]["status"] == "out_of_date"
    assert states["ram"]["stale_because"] == ["basis:availability"]
    assert "basis:availability" in states["planning"]["stale_because"]
    assert states["load"]["status"] == "done"  # load judged no availability
    assert states["inputs"]["status"] == "done"
    study_chain.record_stage(
        proj, "ram", network_fingerprint="net-a", criteria=["availability"]
    )
    after = R.record_fingerprint(study_chain.stored_records(proj)["ram"])
    assert after != before["ram"]


def test_a_criterion_no_stage_judged_stales_nothing(proj):
    for stage in R.STAGES:
        kw = {"network_fingerprint": "net-a"} if stage in R.READS_NETWORK else {}
        judged = tuple(c for c in B.STAGE_CRITERIA[stage] if c != "pst")
        study_chain.record_stage(proj, stage, criteria=judged, **kw)
    study_chain.override_criterion(proj, "pst", 0.5, "x")
    assert {s["status"] for s in _states(proj).values()} == {"done"}


def test_an_unchanged_value_on_a_code_criterion_is_refused(proj):
    """Re-sending a cited code's value (a tuple band too) with a note is
    refused: only a new value overrides a code, so a cite never turns into a
    user choice. Nothing is stored and nothing goes out of date."""
    _run_chain(proj)
    before = study_chain.study_basis(proj)["basis"]["criteria"]["frequency_band"]
    meta = (proj / "metadata.json").read_bytes()
    with pytest.raises(
        B.BasisError, match="frequency_band: the value is the cited code's"
    ):
        study_chain.override_criterion(
            proj, "frequency_band", tuple(before["value"]), "same again"
        )
    assert (proj / "metadata.json").read_bytes() == meta
    assert {s["status"] for s in _states(proj).values()} == {"done"}


def test_a_note_only_change_is_stored_and_stales_nothing(proj):
    """A new note on a user choice's unchanged value is stored; the note is
    outside the fingerprint, so every done stage stays current (C9)."""
    _run_chain(proj)
    old = study_chain.study_basis(proj)["basis"]["criteria"]["thd"]
    assert old["source"] == "user_choice"
    study_chain.override_criterion(proj, "thd", old["value"], "the operator's letter")
    after = study_chain.study_basis(proj)["basis"]["criteria"]["thd"]
    assert after == {**old, "note": "the operator's letter"}
    assert {s["status"] for s in _states(proj).values()} == {"done"}


def test_an_unchanged_value_and_note_is_no_change(basis):
    old = basis["criteria"]["thd"]
    assert B.override(basis, "thd", old["value"], old["note"]) == B.validate(basis)


@pytest.mark.parametrize("cid", sorted(B.SETTINGS_CRITERIA))
def test_a_criterion_the_settings_hold_is_refused_with_where_it_is_set(basis, cid):
    home = "the finance settings" if cid == "cost_basis" else "the goal"
    with pytest.raises(B.BasisError, match=f"criterion {cid} is set in {home}"):
        B.override(basis, cid, 1.0, "n")


def test_default_basis_builds_the_settings_criteria_through_one_builder(monkeypatch):
    """C1: default_basis takes the four from settings_criteria."""
    marker, config = _template_files("eh_datacenter")
    live = B.settings_criteria(marker, config)
    marked = {**live, "co2": {**live["co2"], "note": "from the one builder"}}
    monkeypatch.setattr(B, "settings_criteria", lambda t, c: marked)
    assert (
        B.default_basis(marker, config)["criteria"]["co2"]["note"]
        == "from the one builder"
    )


def test_with_settings_replaces_only_the_settings_criteria(basis):
    live = {cid: basis["criteria"][cid] for cid in B.SETTINGS_CRITERIA}
    live["co2"] = {**live["co2"], "value": 5.0, "pass_rule": "<="}
    stale = _with(basis, "co2", value=9.0, pass_rule="<=")
    stale = _with(stale, "thd", value=2.0, source="user_choice", note="mine")
    out = B.with_settings(stale, live)
    assert out["criteria"]["co2"]["value"] == 5.0
    assert out["criteria"]["thd"]["value"] == 2.0
    assert out["boundary"] == basis["boundary"]


def test_the_pin_reads_the_stored_basis_at_write_time(proj, basis):
    _set_setting(proj, "availability", 0.25)
    study_chain.store_basis(proj, study_chain.study_basis(proj)["basis"])
    rec = study_chain.record_stage(
        proj, "ram", network_fingerprint="net-a", criteria=["availability"]
    )
    stored = study_chain.study_basis(proj)["basis"]["criteria"]["availability"]
    assert rec["inputs"]["basis"] == {"availability": B.criterion_fingerprint(stored)}
    assert rec["inputs"]["basis"]["availability"] != B.criterion_fingerprint(
        basis["criteria"]["availability"]
    )


def test_a_pinned_criterion_with_no_readable_basis_reads_unknown(basis):
    rec = R.build_record(
        "inputs", status="done", ledger=[], records={}, basis=basis, criteria=["thd"]
    )
    row = R.evaluate({"inputs": rec}, [], basis=None)[0]
    assert (row["status"], row["freshness"]) == ("done", "unknown")
    row = R.evaluate({"inputs": rec}, [], basis=basis)[0]
    assert (row["status"], row["freshness"]) == ("done", "fresh")


def test_build_record_refuses_criteria_without_a_basis_or_with_an_unknown_id(basis):
    with pytest.raises(R.StageRecordError, match="needs the study basis"):
        R.build_record("inputs", status="done", ledger=[], records={}, criteria=["thd"])
    with pytest.raises(R.StageRecordError, match="unknown criterion id"):
        R.build_record(
            "inputs",
            status="done",
            ledger=[],
            records={},
            basis=basis,
            criteria=["nope"],
        )
    bad = {**R.validate(R.build_record("inputs", status="done", ledger=[], records={}))}
    bad["inputs"] = {**bad["inputs"], "basis": {"nope": "fp"}}
    with pytest.raises(R.StageRecordError, match="not a study-basis criterion"):
        R.validate(bad)


# ── edges (each pins a branch the mutant run found untested) ────────────────


def test_default_basis_takes_no_template_and_no_settings():
    b = B.default_basis(None, None)
    assert (
        b["boundary"]["poc"] is None and b["boundary"]["grid_role"] == "grid_connected"
    )
    assert b["criteria"]["poc_ramp"]["value"] == 30.0


@pytest.mark.parametrize(
    "rows, poc",
    [
        (
            [
                {
                    "item": "connection_ramp",
                    "entity": "tie",
                    "value": 1.0,
                    "unit": "MW/min",
                }
            ],
            {"bus": None, "link": "tie"},
        ),
        ([{"item": "fault_level", "entity": "hv"}], {"bus": "hv", "link": None}),
    ],
)
def test_the_poc_names_whichever_of_bus_and_link_the_template_has(rows, poc):
    assert B.default_basis({"ledger": rows})["boundary"]["poc"] == poc


def test_a_ramp_row_without_a_number_or_in_another_unit_is_refused_by_name():
    """DC 40c R1 (GK A (59) 4): a row that is there but cannot be read is named, never read as absent; only a
    template with no row falls back to the PQ profile."""
    generic = B.default_basis(None)["criteria"]["poc_ramp"]
    for row, words in (
        (
            {"item": "connection_ramp", "value": "fast", "unit": "MW/min"},
            "reads fast, not a number above 0 MW/min",
        ),
        (
            {"item": "connection_ramp", "value": 4.0, "unit": "MW/s"},
            "is in MW/s, not MW/min",
        ),
    ):
        with pytest.raises(
            B.BasisError, match=f"^the template's connection ramp row {words}$"
        ):
            B.default_basis({"ledger": ["junk", row]})
    assert B.default_basis({"ledger": ["junk"]})["criteria"]["poc_ramp"] == generic
    row = {"item": "connection_ramp", "value": 4.0, "unit": "MW/min"}
    ramp = B.default_basis({"ledger": [row]})["criteria"]["poc_ramp"]
    assert ramp["note"] == "the template's connection ramp row"


def test_the_cost_basis_reads_the_finance_settings():
    c = B.default_basis(None, {"finance": {"currency": "USD", "currency_year": 2024}})
    assert (
        c["criteria"]["cost_basis"]["value"],
        c["criteria"]["cost_basis"]["unit"],
    ) == (2024, "USD money year")


def test_edge_values_validate(basis):
    for cid, value in (
        ("thd", 0.0),
        ("thd", 100.0),
        ("frequency_band", [50.0, 50.0]),
        ("voltage_band", [0.0, 1.1]),
    ):
        assert (
            B.validate(_with(basis, cid, value=value))["criteria"][cid]["value"]
            == value
        )
    text = _with(basis, "cost_basis", value="EUR of 2025")
    assert B.validate(text)["criteria"]["cost_basis"]["value"] == "EUR of 2025"
    with pytest.raises(B.BasisError, match="needs a band"):
        B.validate(_with(basis, "voltage_band", value=[0.9, 1.0, 1.1]))


def test_the_boundary_is_canonical_and_its_names_are_text(basis):
    extra = {**basis["boundary"], "poc": {"bus": "grid", "link": None, "x": 1}}
    assert B.validate({**basis, "boundary": extra})["boundary"]["poc"] == {
        "bus": "grid",
        "link": None,
    }
    with pytest.raises(B.BasisError, match="assets_in must be a list of names"):
        B.validate({**basis, "boundary": {**basis["boundary"], "assets_in": ["a", ""]}})


def test_profile_limits_without_a_number_are_left_out_and_a_missing_clause_is_empty():
    profile = {
        "title": "t",
        "thd_limit_pct": {"value": "x", "source": "assumed"},
        "pst_limit": {"value": 0.8, "source": "assumed"},
    }
    out = B.study_limits(profile)
    assert "thd" not in out and out["pst"]["note"] == ""


def test_an_unreadable_marker_or_store_is_a_basis_problem(proj):
    (proj / "solver_config.json").write_text("[]")
    assert "not an object" in study_chain.study_basis(proj)["problem"]
    (proj / "solver_config.json").unlink()
    (proj / "eh_template.json").write_text("{not json")
    state = study_chain.study_basis(proj)
    assert state["basis"] is None and "template marker" in state["problem"]
    (proj / "eh_template.json").unlink()
    project_meta.update_key(
        proj, study_chain.META_KEY, lambda _: {"schema_version": 99}
    )
    state = study_chain.study_basis(proj)
    assert state["basis"] is None and "schema version" in state["problem"]
    with pytest.raises(study_chain.StudyChainStoreError, match="not overwritten"):
        study_chain.override_criterion(proj, "thd", 2.0, "x")


def test_storing_the_basis_keeps_records_and_attempts(proj, basis):
    study_chain.record_stage(proj, "inputs")
    study_chain.mark_attempt(proj, "load", "running")
    study_chain.store_basis(proj, basis)
    stored = project_meta.read_key(proj, study_chain.META_KEY)
    assert set(stored["records"]) == {"inputs"} and set(stored["attempts"]) == {"load"}


def test_chain_state_names_the_basis_problem_beside_the_marker_problem(proj, basis):
    (proj / "solver_config.json").write_text("{not json")
    assert any(
        "solver settings" in p for p in study_chain.chain_state(proj, NET)["problems"]
    )
    (proj / "solver_config.json").unlink()
    project_meta.update_key(
        proj,
        study_chain.META_KEY,
        lambda _: {
            "schema_version": 1,
            "records": {},
            "basis": _with(basis, "pst", value=-1.0),
        },
    )
    (proj / "eh_template.json").write_text("{not json")
    problems = study_chain.chain_state(proj, NET)["problems"]
    assert any("template marker" in p for p in problems)
    assert any("pst" in p for p in problems)


@pytest.mark.parametrize(
    "config, co2, cfe",
    [
        ({"co2_limit_t_per_yr": 0.0, "min_cfe_share": 0.0}, None, None),
        ({"co2_limit_t_per_yr": None, "min_cfe_share": None}, None, None),
        ({"co2_limit_t_per_yr": 5.0, "min_cfe_share": 1.0}, 5.0, 100.0),
    ],
)
def test_co2_and_cfe_targets_none_or_zero_is_off(config, co2, cfe):
    c = B.default_basis(None, config)["criteria"]
    assert (c["co2"]["value"], c["cfe"]["value"]) == (co2, cfe)


@pytest.mark.parametrize(
    "config, field",
    [
        ({"co2_limit_t_per_yr": "500"}, "co2_limit_t_per_yr"),
        ({"co2_limit_t_per_yr": math.inf}, "co2_limit_t_per_yr"),
        ({"co2_limit_t_per_yr": -1.0}, "co2_limit_t_per_yr"),
        ({"min_cfe_share": 1.5}, "min_cfe_share"),
        ({"min_cfe_share": "0.9"}, "min_cfe_share"),
        ({"finance": []}, "finance"),
        ({"finance": {"currency": 3}}, "finance.currency"),
        ({"finance": {"currency_year": 2025.5}}, "finance.currency_year"),
        ({"finance": {"currency_year": "2025"}}, "finance.currency_year"),
    ],
)
def test_a_setting_that_cannot_be_read_is_named_never_read_as_not_set(config, field):
    with pytest.raises(
        B.BasisError, match=f"settings' {re.escape(field)} cannot be read"
    ):
        B.default_basis(None, config)


def test_an_unreadable_setting_is_the_projects_basis_problem(proj):
    config = json.loads((proj / "solver_config.json").read_text())
    (proj / "solver_config.json").write_text(json.dumps({**config, "min_cfe_share": 2}))
    state = study_chain.study_basis(proj)
    assert state["basis"] is None and "min_cfe_share cannot be read" in state["problem"]


def test_availability_reads_the_projects_reliability_goal():
    """Stored goal, then the template's pack override, then the pack's own
    target, through reliability_goal.effective_goal (one reader)."""
    t = {
        "recommended_archetype": "weak_flexible",
        "pack_overrides": {"target_lole_h": 1.5},
    }
    c = B.default_basis(t, {"target_lole_h": 0.5})["criteria"]["availability"]
    assert (c["value"], c["note"]) == (
        0.5,
        "the project's reliability goal (solver settings)",
    )
    c = B.default_basis(t, {})["criteria"]["availability"]
    assert (c["value"], c["note"]) == (1.5, "the project's reliability goal (template)")
    c = B.default_basis({"recommended_archetype": "off_grid"})["criteria"][
        "availability"
    ]
    assert (c["value"], c["note"]) == (
        3.0,
        "assumed: the off_grid pack's own LOLE target",
    )
    c = B.default_basis(None)["criteria"]["availability"]
    assert (c["value"], c["pass_rule"]) == (None, "reported")
    assert "strong_grid" in c["note"]


def test_the_grid_role_follows_the_stored_site_type():
    t = {"recommended_archetype": "weak_flexible"}
    assert B.default_basis(t)["boundary"]["grid_role"] == "both"
    assert (
        B.default_basis(t, {"site_archetype": "off_grid"})["boundary"]["grid_role"]
        == "island"
    )


def test_a_reported_value_keeps_to_its_range(basis):
    for cid in ("co2", "availability"):
        with pytest.raises(B.BasisError, match=f"{cid}: the value is outside"):
            B.validate(_with(basis, cid, value=-3.0, pass_rule="reported"))
    with pytest.raises(B.BasisError, match="pst: the value is outside"):
        B.override(basis, "pst", -3.0, "n")


def test_a_profile_without_the_frequency_band_is_a_named_refusal(monkeypatch):
    real = B._load_profile
    monkeypatch.setattr(
        B,
        "_load_profile",
        lambda name: (
            {**real(name), "dynamic_requirements": []}
            if name == B.FREQUENCY_PROFILE
            else real(name)
        ),
    )
    with pytest.raises(
        B.BasisError, match="no longer states its continuous frequency band"
    ):
        B.default_basis(None)


def test_a_build_without_gridspine_names_the_problem(proj, monkeypatch):
    """The gridspine package is optional at runtime (test_packaging_requirements): the
    default basis is then a named problem, never a 500."""
    import sys

    monkeypatch.setitem(sys.modules, "gridspine.templates", None)
    state = study_chain.study_basis(proj)
    assert state["basis"] is None and "need the grid study engine" in state["problem"]


def test_a_stored_setting_that_disagrees_reads_live_and_stales_its_judge(proj):
    """C2: a basis stored before DC 40b (as master wrote it) holds a CO2 cap
    the solver settings no longer have. The live setting is read, never the
    stored copy, and a stage that judged CO2 against the copy is out of date
    because of basis:co2."""
    _set_setting(proj, "co2", 5000.0)
    study_chain.store_basis(proj, study_chain.study_basis(proj)["basis"])
    _run_chain(proj)
    config = json.loads((proj / "solver_config.json").read_text())
    del config["co2_limit_t_per_yr"]
    (proj / "solver_config.json").write_text(json.dumps(config))
    meta = json.loads((proj / "metadata.json").read_text())
    assert meta["study_chain"]["basis"]["criteria"]["co2"]["value"] == 5000.0
    got = study_chain.study_basis(proj)
    assert got["problem"] is None and got["default"] is False
    assert got["basis"]["criteria"]["co2"]["value"] is None
    assert got["basis"]["criteria"]["co2"]["pass_rule"] == "reported"
    states = _states(proj)
    for stage in R.STAGES:
        judged = "co2" in B.STAGE_CRITERIA[stage]
        assert ("basis:co2" in (states[stage].get("stale_because") or [])) == judged, (
            stage
        )


def test_overridden_lists_each_criterion_that_differs_from_the_default(proj):
    """S2b's per-row source: only the criteria changed from the template
    default are listed; a stored copy of the default lists none, and the
    settings' criteria never show (they are read live)."""
    assert study_chain.study_basis(proj)["overridden"] == []
    study_chain.store_basis(proj, study_chain.study_basis(proj)["basis"])
    assert study_chain.study_basis(proj)["overridden"] == []
    study_chain.override_criterion(proj, "thd", 2.0, "the DSO's allocation")
    _set_setting(proj, "co2", 5000.0)
    got = study_chain.study_basis(proj)
    assert got["overridden"] == ["thd"]
    assert study_chain.chain_state(proj, NET)["basis"]["overridden"] == ["thd"]


# ── DC 40b: the stored copy of a setting (C2), unbuildable settings (C3),
#    interleaved writes (C4) ───────────────────────────────────────────────────

MASTER_FIXTURE = (
    pathlib.Path(__file__).resolve().parent
    / "fixtures"
    / "study_chain_40b_master"
    / "metadata.json"
)


@pytest.fixture
def master_proj(proj):
    """``proj`` with metadata.json as master wrote it before DC 40b: a stored
    basis whose CO2 holds a 5000 t/yr cap judged "<=" (a stored copy of a
    setting that disagrees with Goal; master's own override would have kept
    the "reported" rule, so the fixture's note overstates how it got there),
    and every stage done against it. The fixture bytes are never edited (MASTER-FIXTURE-IMMUTABLE-1)."""
    shutil.copy(MASTER_FIXTURE, proj / "metadata.json")
    return proj


def test_a_master_stored_co2_that_disagrees_reads_live_and_stales_its_judges(
    master_proj,
):
    stored = json.loads(MASTER_FIXTURE.read_text())["study_chain"]["basis"]
    assert stored["criteria"]["co2"]["value"] == 5000.0
    got = study_chain.study_basis(master_proj)
    assert got["problem"] is None and got["default"] is False
    assert got["basis"]["criteria"]["co2"]["value"] is None  # no cap in Goal
    states = _states(master_proj)
    for stage in R.STAGES:
        judged = "co2" in B.STAGE_CRITERIA[stage]
        because = states[stage].get("stale_because") or []
        assert ("basis:co2" in because) == judged, stage
        assert [c for c in because if c.startswith("basis:")] == (
            ["basis:co2"] if judged else []
        ), stage


def test_a_master_stored_co2_that_matches_leaves_every_stage_current(master_proj):
    _set_setting(master_proj, "co2", 5000.0)
    states = _states(master_proj)
    for stage in R.STAGES:
        assert states[stage]["status"] == "done", stage
        assert states[stage]["freshness"] == "fresh", stage


def test_unbuildable_settings_on_a_stored_basis_are_a_named_problem_not_a_500(
    master_proj,
):
    """C3: a setting that is there but cannot be read (a CFE share above 1)
    makes the basis None with the problem named; the chain still reads, and a
    stage that judged a criterion reads freshness unknown."""
    config = json.loads((master_proj / "solver_config.json").read_text())
    config["min_cfe_share"] = 2
    (master_proj / "solver_config.json").write_text(json.dumps(config))
    got = study_chain.study_basis(master_proj)
    assert got["basis"] is None and "min_cfe_share" in got["problem"]
    state = study_chain.chain_state(master_proj, NET)
    assert state["basis"]["basis"] is None
    assert any("min_cfe_share" in p for p in state["problems"])
    for row in state["stages"]:
        if B.STAGE_CRITERIA[row["stage"]]:
            assert row["freshness"] == "unknown", row["stage"]
    before = (master_proj / "metadata.json").read_bytes()
    with pytest.raises(study_chain.StudyChainStoreError, match="min_cfe_share"):
        study_chain.override_criterion(master_proj, "thd", 2.0, "x")
    with pytest.raises(study_chain.StudyChainStoreError, match="min_cfe_share"):
        study_chain.set_boundary(master_proj, got_boundary(), "why")
    assert (master_proj / "metadata.json").read_bytes() == before


def got_boundary():
    return {
        "poc": None,
        "assets_in": ["everything"],
        "assets_out": [],
        "grid_role": "both",
    }


def test_a_boundary_then_a_criterion_write_both_survive(proj):
    """C4: both writes read-modify-write the stored basis under the metadata
    lock (project_meta.update_key), so neither loses the other."""
    study_chain.set_boundary(proj, got_boundary(), "the site's single-line diagram")
    study_chain.override_criterion(proj, "thd", 2.0, "the DSO's allocation")
    got = study_chain.study_basis(proj)["basis"]
    assert got["boundary"]["assets_in"] == ["everything"]
    assert got["criteria"]["thd"]["value"] == 2.0
    study_chain.set_boundary(proj, {**got_boundary(), "grid_role": "island"}, "x")
    got = study_chain.study_basis(proj)["basis"]
    assert got["criteria"]["thd"]["value"] == 2.0
    assert got["boundary"]["grid_role"] == "island"


def test_both_writes_take_the_metadata_lock(proj, monkeypatch):
    """C4: each write is one ``project_meta.update_key`` call (the lock)."""
    calls = []
    real = study_chain.project_meta.update_key

    def spy(project_dir, key, fn):
        calls.append(key)
        return real(project_dir, key, fn)

    monkeypatch.setattr(study_chain.project_meta, "update_key", spy)
    study_chain.set_boundary(proj, got_boundary(), "the site's single-line diagram")
    study_chain.override_criterion(proj, "thd", 2.0, "x")
    assert calls == [study_chain.META_KEY, study_chain.META_KEY]


def test_a_goal_the_basis_schema_refuses_is_a_named_problem_not_a_500(master_proj):
    """D3: ``validate_settings`` in ``_live_settings``. The goal takes any
    LOLE >= 0 (``reliability_goal.valid_lole``); the availability criterion
    stops at 8760 h/yr. The live read names it; a write is a 409-kind refusal
    (StudyChainStoreError), not a 422 on the user's own input."""
    _set_setting(master_proj, "availability", 9000.0)
    got = study_chain.study_basis(master_proj)
    assert got["basis"] is None
    assert "criterion availability: the value is outside 0 to 8760" in got["problem"]
    assert "cannot read its settings" in got["problem"]
    before = (master_proj / "metadata.json").read_bytes()
    with pytest.raises(study_chain.StudyChainStoreError, match="availability"):
        study_chain.override_criterion(master_proj, "thd", 2.0, "x")
    assert (master_proj / "metadata.json").read_bytes() == before


def _interleave(proj, change_inside, write):
    """Hold ``project_meta.locked`` (as a whole-file save does), change the
    stored basis inside it, while a thread runs ``write``; the write must wait
    for the lock and then read the basis as changed. Returns the stored basis."""
    started, done = threading.Event(), threading.Event()

    def writer():
        started.set()
        write()
        done.set()

    with project_meta.locked(proj):
        meta = project_meta.read_meta(proj)
        t = threading.Thread(target=writer, daemon=True)
        t.start()
        assert started.wait(5)
        time.sleep(0.3)
        assert not done.is_set(), "the basis write did not wait for the lock"
        chain = meta[study_chain.META_KEY]
        chain[study_chain.BASIS_KEY] = change_inside(chain[study_chain.BASIS_KEY])
        (proj / "metadata.json").write_text(json.dumps(meta))
    t.join(10)
    assert done.is_set()
    return project_meta.read_meta(proj)[study_chain.META_KEY][study_chain.BASIS_KEY]


def test_a_boundary_write_reads_the_basis_under_the_lock(proj, basis):
    """D1: a THD change made while the lock is held survives the boundary
    write that waited for it."""
    study_chain.store_basis(proj, basis)
    got = _interleave(
        proj,
        lambda b: B.override(b, "thd", 2.0, "changed under the lock"),
        lambda: study_chain.set_boundary(proj, got_boundary(), "the site's diagram"),
    )
    assert got["criteria"]["thd"]["value"] == 2.0
    assert got["boundary"]["assets_in"] == ["everything"]


def test_an_override_reads_the_basis_under_the_lock(proj, basis):
    """D1, the reverse: a boundary change made while the lock is held
    survives the override that waited for it."""
    study_chain.store_basis(proj, basis)
    got = _interleave(
        proj,
        lambda b: B.with_boundary(b, got_boundary(), "changed under the lock"),
        lambda: study_chain.override_criterion(proj, "thd", 2.0, "x"),
    )
    assert got["boundary"]["assets_in"] == ["everything"]
    assert got["boundary"]["note"] == "changed under the lock"
    assert got["criteria"]["thd"]["value"] == 2.0


# ── S2b: back to the default, what an override departs from, the boundary's why


def test_reset_puts_a_criterion_back_to_the_template_default(proj):
    default = study_chain.study_basis(proj)["basis"]
    study_chain.override_criterion(proj, "frequency_band", [49.5, 50.5], "site")
    got = study_chain.study_basis(proj)
    assert got["overridden"] == ["frequency_band"]
    assert got["defaults"] == {"frequency_band": default["criteria"]["frequency_band"]}
    assert got["defaults"]["frequency_band"]["source"] == B.CODE
    study_chain.reset_criterion(proj, "frequency_band")
    got = study_chain.study_basis(proj)
    assert got["overridden"] == [] and got["defaults"] == {}
    assert got["basis"]["criteria"] == default["criteria"]


@pytest.mark.parametrize("cid", sorted(B.SETTINGS_CRITERIA))
def test_reset_refuses_a_settings_criterion(proj, cid):
    with pytest.raises(B.BasisError, match=f"criterion {cid} is set in"):
        study_chain.reset_criterion(proj, cid)


def test_a_boundary_change_needs_why_and_stores_it(proj):
    with pytest.raises(B.BasisError, match="a change says why"):
        study_chain.set_boundary(proj, got_boundary(), " ")
    assert study_chain.study_basis(proj)["default"] is True
    study_chain.set_boundary(proj, got_boundary(), "the single-line diagram")
    stored = study_chain.study_basis(proj)["basis"]["boundary"]
    assert stored["note"] == "the single-line diagram"


def test_a_default_boundary_has_no_note_and_keeps_its_bytes(basis):
    assert "note" not in basis["boundary"]
    assert B.validate(basis) == basis


# ── GK B on the S2b additions ─────────────────────────────────────────────────


@pytest.mark.parametrize("cid", ["thd", "frequency_band"])
def test_a_reset_of_a_criterion_at_its_default_writes_no_bytes(proj, monkeypatch, cid):
    """A criterion never overridden (thd), or a cited code left as it is
    (frequency_band), resets as a no-op: the basis is answered as it is and
    metadata.json keeps its bytes."""
    study_chain.override_criterion(proj, "pst", 0.5, "x")  # a stored basis
    before = (proj / "metadata.json").read_bytes()
    got = study_chain.reset_criterion(proj, cid)
    assert got == study_chain.study_basis(proj)["basis"]
    assert (proj / "metadata.json").read_bytes() == before
    fresh = proj / "fresh"
    fresh.mkdir()
    for name in ("eh_template.json", "solver_config.json", "metadata.json"):
        shutil.copy(proj / name, fresh / name)
    (fresh / "metadata.json").write_text(json.dumps({"name": "p"}))
    before = (fresh / "metadata.json").read_bytes()
    study_chain.reset_criterion(fresh, cid)  # no stored basis: none is created
    assert (fresh / "metadata.json").read_bytes() == before


def test_a_reset_of_a_judged_override_stales_its_judges(proj):
    study_chain.override_criterion(proj, "frequency_band", [49.5, 50.5], "site")
    _run_chain(proj)
    study_chain.reset_criterion(proj, "frequency_band")
    states = _states(proj)
    for stage in R.STAGES:
        judged = "frequency_band" in B.STAGE_CRITERIA[stage]
        because = states[stage].get("stale_because") or []
        assert ("basis:frequency_band" in because) == judged, stage


def test_the_settings_four_are_never_overridden_or_defaulted(proj):
    for cid, value in (
        ("availability", 1.0),
        ("co2", 5000.0),
        ("cfe", 50.0),
        ("cost_basis", 2030),
    ):
        _set_setting(proj, cid, value)
    study_chain.override_criterion(proj, "thd", 2.0, "x")
    got = study_chain.study_basis(proj)
    assert got["overridden"] == ["thd"] and set(got["defaults"]) == {"thd"}
    state = study_chain.chain_state(proj, NET)["basis"]
    assert state["overridden"] == ["thd"] and set(state["defaults"]) == {"thd"}


def test_a_note_free_boundary_keeps_default_and_master_bytes(master_proj, basis):
    """The optional boundary note adds nothing to a default or a basis stored
    before 40b: both validate to themselves, byte for byte."""
    assert "note" not in basis["boundary"]
    stored = json.loads(MASTER_FIXTURE.read_text())["study_chain"]["basis"]
    assert "note" not in stored["boundary"]
    assert json.dumps(B.validate(stored)) == json.dumps(stored)
    assert json.dumps(B.validate(basis)) == json.dumps(basis)


def test_a_boundary_change_leaves_done_stages_fresh(proj):
    """The boundary sits outside every fingerprint a stage pins."""
    _run_chain(proj)
    study_chain.set_boundary(
        proj, {**got_boundary(), "grid_role": "island"}, "an island study"
    )
    states = _states(proj)
    for stage in R.STAGES:
        assert states[stage]["freshness"] == "fresh", stage


# ── C8 survivors and indirect kills ──────────────────────────────────────────


def test_settings_criteria_reads_no_settings_as_empty_settings():
    assert B.settings_criteria(None, None) == B.settings_criteria({}, {})


def test_default_basis_builds_the_settings_four_through_settings_criteria(
    monkeypatch,
):
    """C1, one builder: whatever settings_criteria builds is what the
    default holds."""
    marker, config = _template_files("eh_datacenter")
    real = B.settings_criteria(marker, config)
    marked = {
        cid: {**c, "note": f"from settings_criteria: {cid}"} for cid, c in real.items()
    }
    monkeypatch.setattr(B, "settings_criteria", lambda t, s: marked)
    got = B.default_basis(marker, config)
    for cid in B.SETTINGS_CRITERIA:
        assert got["criteria"][cid]["note"] == f"from settings_criteria: {cid}"


@pytest.mark.parametrize("write", ["boundary", "criterion"])
def test_a_write_on_a_master_stored_basis_stores_the_live_settings(master_proj, write):
    """Basis writes re-read the settings before storing: the stored CO2 copy
    that disagreed becomes the live criterion."""
    if write == "boundary":
        study_chain.set_boundary(master_proj, got_boundary(), "x")
    else:
        study_chain.override_criterion(master_proj, "thd", 2.0, "x")
    meta = json.loads((master_proj / "metadata.json").read_text())
    stored = meta["study_chain"]["basis"]["criteria"]
    live = study_chain._live_settings(master_proj)[0]
    assert stored["co2"] == live["co2"] and stored["co2"]["value"] is None
    for cid in B.SETTINGS_CRITERIA:
        assert stored[cid] == live[cid], cid


def test_override_and_reset_refuse_a_criterion_the_grid_code_holds():
    """DC-COH-D3: ``held`` (id → the code's title) refuses naming the field;
    without it, or for a criterion not held, both work as before."""
    basis = B.default_basis(None)
    held = {"pst": "Code X"}
    refusal = (
        "Pst flicker limit: set by the grid code Code X. "
        "Change the grid code in Grid connection, not the study basis."
    )
    for call in (
        lambda: B.override(basis, "pst", 0.5, "tighter", held),
        lambda: B.reset(basis, basis, "pst", held),
    ):
        with pytest.raises(B.BasisError) as exc:
            call()
        assert str(exc.value) == refusal
    assert B.override(basis, "pst", 0.5, "tighter")["criteria"]["pst"]["value"] == 0.5
    assert (
        B.override(basis, "thd", 2.0, "tighter", held)["criteria"]["thd"]["value"]
        == 2.0
    )
    assert B.reset(basis, basis, "pst") == B.validate(basis)
    assert B.reset(basis, basis, "thd", held) == B.validate(basis)
