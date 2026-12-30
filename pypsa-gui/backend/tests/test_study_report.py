"""
The study write-up.

`AdequacyReport` deliberately keeps the COPT screening and the sequential MC
as siblings — folding them in would grow the one shape every consumer parses
(spec §4). That is right for the wire and wrong for a client deliverable,
where the point is to put the screening, the proxy, the sampler and the
firm-capacity convention side by side.

So the fusion's whole job is to stop the fusion laundering anything, and these
tests are about the guards rather than the assembly: every section labelled,
the disclosures that must be carried, and the negative space stated.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pypsa
import pytest

from services import chat_tools as T
from services.adequacy import campaign as C
from services.adequacy import study_report as R


@pytest.fixture(autouse=True)
def _clean_campaign():
    C.reset()
    yield
    C.reset()


def _network() -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=48, freq="h"))
    n.add("Bus", "B1")
    n.add("Load", "L1", bus="B1", p_set=100.0)
    n.add("Generator", "gas", bus="B1", carrier="gas", p_nom=200.0)
    return n


def _empty_read(section: str) -> dict:
    return {"status": "no_data", "kind": section, "message": "never run"}


def _read_with(**payloads):
    def read(section: str):
        return payloads.get(section, _empty_read(section))
    return read


# ── Labelling ──────────────────────────────────────────────────────────────


def test_every_section_appears_present_or_not():
    report = R.build_study_report(_network(), _empty_read)
    assert [s["id"] for s in report["sections"]] == list(R.SECTION_ORDER)


def test_a_section_carries_the_provenance_its_engine_states():
    """Read, never asserted: the engine owns its own label."""
    read = _read_with(copt={"engine": "copt", "fidelity": "analytic_convolution",
                            "metrics": {"lole_hours": 4.0}})
    section = next(s for s in R.build_study_report(_network(), read)["sections"]
                   if s["id"] == "copt")
    assert section["engine"] == "copt"
    assert section["fidelity"] == "analytic_convolution"
    assert section["stated_by_engine"] is True


def test_provenance_is_read_out_of_a_nested_result_block():
    """The MC's own labels live under `result`, where the study record puts them."""
    read = _read_with(mc={"status": "done",
                          "result": {"engine": "mc", "fidelity": "sequential_mc",
                                     "metrics": {}}})
    section = next(s for s in R.build_study_report(_network(), read)["sections"]
                   if s["id"] == "mc")
    assert (section["engine"], section["fidelity"]) == ("mc", "sequential_mc")


def test_a_section_without_a_stated_engine_is_labelled_and_marked_assumed():
    """
    The frontier payload states no engine. Leaving it blank would put an
    unlabelled number beside labelled ones, which is the failure this exists
    to prevent — but it must be visible that the label is ours.
    """
    read = _read_with(frontier={"status": "done", "points": [{"eps": 1.0}]})
    section = next(s for s in R.build_study_report(_network(), read)["sections"]
                   if s["id"] == "frontier")
    assert section["engine"] and section["fidelity"]
    assert section["stated_by_engine"] is False


def test_every_section_carries_a_fidelity_caveat():
    for section in R.build_study_report(_network(), _empty_read)["sections"]:
        assert section["caveat"], f"{section['id']} has no caveat"


# ── Required disclosures ───────────────────────────────────────────────────


def test_the_engine_naming_rule_is_always_required():
    report = R.build_study_report(_network(), _empty_read)
    assert any("Name the engine" in d for d in report["required_disclosures"])


def test_a_reserve_margin_forces_the_not_a_reliability_target_sentence():
    read = _read_with(reserve_margin={"margin": 0.15, "by_period": []})
    report = R.build_study_report(_network(), read)
    assert any("NOT a met reliability target" in d
               for d in report["required_disclosures"])


def test_a_copt_result_forces_the_screening_sentence():
    read = _read_with(copt={"engine": "copt", "fidelity": "analytic_convolution"})
    report = R.build_study_report(_network(), read)
    assert any("screening estimate" in d
               for d in report["required_disclosures"])


def test_an_unconverged_mc_must_be_reported_as_an_interval():
    """
    An unconverged mean quoted as a point value is the most quotable wrong
    number a reliability study can produce.
    """
    read = _read_with(mc={"result": {
        "engine": "mc", "fidelity": "sequential_mc",
        "metrics": {"converged": False, "n_samples": 200,
                    "lole_ci": [1.0, 9.0]}}})
    report = R.build_study_report(_network(), read)
    assert any("did not converge" in d.lower()
               for d in report["required_disclosures"])
    assert any("never as a point value" in d
               for d in report["required_disclosures"])


def test_a_converged_mc_still_carries_its_interval():
    read = _read_with(mc={"result": {
        "engine": "mc", "fidelity": "sequential_mc",
        "metrics": {"converged": True, "n_samples": 2000,
                    "lole_ci": [3.1, 3.4]}}})
    report = R.build_study_report(_network(), read)
    assert any("interval" in d for d in report["required_disclosures"])


# ── Time basis: read, never asserted (review finding 1) ────────────────────


def test_an_annual_loop_is_not_told_its_hours_are_per_horizon():
    """
    The loops state a `basis`, derived at run time; on a modelled year it is
    `hours_per_year`. Hardcoding "horizon-basis, not h/yr" made a MANDATORY
    disclosure FALSE on exactly the annual networks a client study uses.
    """
    read = _read_with(margin_loop={"status": "done", "iterations": [],
                                   "basis": "hours_per_year"})
    disclosures = R.build_study_report(_network(), read)["required_disclosures"]
    assert any("hours per YEAR" in d for d in disclosures)
    assert not any("per HORIZON" in d for d in disclosures)


def test_a_multi_year_loop_is_told_to_convert():
    read = _read_with(coupling_loop={"status": "done", "iterations": [],
                                     "basis": "hours_per_horizon"})
    disclosures = R.build_study_report(_network(), read)["required_disclosures"]
    assert any("per HORIZON" in d and "convert" in d for d in disclosures)


def test_a_loop_with_no_stated_basis_refuses_to_pick_one():
    """
    Silence is not an annual basis — that is the direction that gets a number
    compared to a standard it has no relation to.
    """
    read = _read_with(margin_loop={"status": "done", "iterations": []})
    disclosures = R.build_study_report(_network(), read)["required_disclosures"]
    assert any("states no `basis`" in d for d in disclosures)


def test_the_basis_is_read_out_of_a_nested_result_block():
    read = _read_with(coupling_loop={"status": "done",
                                     "result": {"basis": "hours_per_year"}})
    disclosures = R.build_study_report(_network(), read)["required_disclosures"]
    assert any("hours per YEAR" in d for d in disclosures)


# ── The engines' own warnings (review finding 2) ───────────────────────────


def test_an_engine_standing_warning_becomes_a_required_disclosure():
    """
    MC_WARNING_V1 and each loop's warning ride on the payload precisely so a
    consumer surfaces them. The one module whose job is forcing caveats into
    the prose must not drop the caveats the engines insist travel.
    """
    read = _read_with(mc={"result": {
        "engine": "mc", "fidelity": "sequential_mc", "metrics": {},
        "warning": "one weather realisation; no inter-annual variability"}})
    disclosures = R.build_study_report(_network(), read)["required_disclosures"]
    assert any("one weather realisation" in d for d in disclosures)
    assert any("the engine's own standing warning" in d for d in disclosures)


def test_a_top_level_warning_is_surfaced_too():
    read = _read_with(frontier={"status": "done", "points": [],
                                "warning": "a margin is a standing standard"})
    disclosures = R.build_study_report(_network(), read)["required_disclosures"]
    assert any("a margin is a standing standard" in d for d in disclosures)


def test_a_section_without_a_warning_adds_nothing():
    read = _read_with(frontier={"status": "done", "points": []})
    disclosures = R.build_study_report(_network(), read)["required_disclosures"]
    assert not any("standing warning" in d for d in disclosures)


# ── Mixed provenance (review note) ─────────────────────────────────────────


def test_a_loop_section_says_its_provenance_is_mixed():
    """
    The verdict is MC-judged; every cost figure in the iterates is lp_proxy.
    One tag cannot hold both in a document whose first disclosure is that they
    are not interchangeable.
    """
    read = _read_with(margin_loop={"status": "done", "iterations": []})
    section = next(s for s in R.build_study_report(_network(), read)["sections"]
                   if s["id"] == "margin_loop")
    assert "MIXED" in section["provenance_note"]
    assert "lp_proxy" in section["provenance_note"]


def test_a_single_provenance_section_carries_no_such_note():
    read = _read_with(copt={"engine": "copt", "fidelity": "analytic_convolution"})
    section = next(s for s in R.build_study_report(_network(), read)["sections"]
                   if s["id"] == "copt")
    assert "provenance_note" not in section


def test_disclosures_are_not_claimed_for_absent_sections():
    """A caveat about a number nobody produced is noise."""
    report = R.build_study_report(_network(), _empty_read)
    assert not any("reserve margin" in d.lower()
                   for d in report["required_disclosures"])


# ── The negative space ─────────────────────────────────────────────────────


def test_what_was_never_run_is_stated():
    """
    A report that omits "no Monte Carlo was run" reads as if LOLE was
    measured.
    """
    report = R.build_study_report(_network(), _empty_read)
    assert len(report["not_established"]) == len(R.SECTION_ORDER)
    assert any("probabilistic LOLE" in line
               for line in report["not_established"])


def test_an_established_section_leaves_the_negative_space():
    read = _read_with(copt={"engine": "copt", "fidelity": "analytic_convolution"})
    report = R.build_study_report(_network(), read)
    assert not any(line.startswith("a zero-solve screening")
                   for line in report["not_established"])
    assert report["counts"]["sections_established"] == 1
    assert report["counts"]["sections_missing"] == len(R.SECTION_ORDER) - 1


# ── Evidence gaps ──────────────────────────────────────────────────────────


def test_a_frozen_demand_profile_is_an_evidence_gap():
    """
    A reliability study resting on one pasted value is a different document,
    and the reader is told before the numbers.
    """
    n = _network()
    n.loads_t.p_set["L1"] = pd.Series(np.full(48, 100.0), index=n.snapshots)
    gaps = R.build_study_report(n, _empty_read)["evidence_gaps"]
    assert any(g["code"] == "timeseries_frozen" for g in gaps)


def test_an_unservable_island_is_an_evidence_gap():
    n = _network()
    n.add("Bus", "orphan")
    n.add("Load", "stranded", bus="orphan", p_set=50.0)
    gaps = R.build_study_report(n, _empty_read)["evidence_gaps"]
    assert any(g["code"] == "island_no_supply" for g in gaps)


def test_an_unsourced_failure_rate_is_an_evidence_gap():
    health = {"counts": {"unsourced": 3, "drifted": 0}}
    gaps = R.build_study_report(_network(), _empty_read, health=health)["evidence_gaps"]
    gap = next(g for g in gaps if g["code"] == "outage_rate_unsourced")
    assert gap["subject"] == "3 assets"
    assert "every reliability number here rests on them" in gap["detail"]


def test_an_unsourced_value_no_engine_reads_carries_no_number():
    from services.adequacy.asset_health import provenance_report

    n = _network()
    n.generators["outage_rate_basis"] = "FOR"  # no outage rate beside it
    health = provenance_report(n, [])
    count = health["counts"]["unsourced"]
    assert count == len(n.generators)

    def said():
        gaps = R.build_study_report(n, _empty_read, health=health)["evidence_gaps"]
        return {g["code"]: g["subject"] for g in gaps if g["kind"] == "provenance"}

    assert said() == {"outage_data_not_used": f"{count} asset{'s' * (count > 1)}"}
    health["unsourced"][0]["used"] = True
    health["counts"]["unsourced"] = count = count + 1
    health["unsourced"].append({**health["unsourced"][0], "used": False})
    assert said() == {"outage_rate_unsourced": "1 asset",
                      "outage_data_not_used": f"{count - 1} asset{'s' * (count > 2)}"}


def test_drifted_provenance_is_an_evidence_gap():
    health = {"counts": {"unsourced": 0, "drifted": 2}}
    gaps = R.build_study_report(_network(), _empty_read, health=health)["evidence_gaps"]
    assert any(g["code"] == "outage_rate_drifted" for g in gaps)


@pytest.mark.parametrize("count", [1, 3])
def test_the_outage_data_gaps_read_as_sentences(count):
    rows = [{"used": True}] * count + [{"used": False}] * count
    health = {"counts": {"unsourced": 2 * count, "drifted": count}, "unsourced": rows}
    gaps = R.build_study_report(_network(), _empty_read, health=health)["evidence_gaps"]
    said = [f"{g['subject']} {g['detail']}" for g in gaps if g["kind"] == "provenance"]
    who, own = ("1 asset has", "its") if count == 1 else ("3 assets have", "their")
    assert said == [
        f"{who} an outage rate, rate basis or repair time of {own} own with no recorded "
        "source: every reliability number here rests on them",
        f"{who} a rate basis or a repair time of {own} own that {'is' if count == 1 else 'are'} not "
        f"used. To use {'it' if count == 1 else 'them'}, enter an outage rate too, and a repair time "
        "above 0 h. The studies never use the repair time of a storage.",
        f"{who} a recorded outage rate, rate basis or repair time that is not the value "
        "the study uses",
    ]


def test_a_clean_network_with_no_ledger_has_no_gaps():
    assert R.build_study_report(_network(), _empty_read)["evidence_gaps"] == []


# ── The tool ───────────────────────────────────────────────────────────────


def test_tool_is_registered_and_read_tier():
    from services import chat_service
    from services import chat_tools_schema as S

    assert callable(T.DISPATCHERS["build_study_report"])
    assert any(t["name"] == "build_study_report" for t in S.TOOLS)
    assert chat_service._safety_tier_for("build_study_report") == "read"


def test_the_tool_reports_against_the_live_network(install_network):
    """
    On an UNSOLVED network exactly one section is established: the COPT
    screening is computed on demand from the fleet and needs no solve. Every
    other section is honestly absent — which is the report doing its job, not
    a gap in it.
    """
    install_network(_network())
    report = T.build_study_report()
    established = [s["id"] for s in report["sections"] if s["status"] == "ok"]
    assert established == ["copt"]
    assert report["counts"]["sections_missing"] == len(R.SECTION_ORDER) - 1
    assert any("probabilistic LOLE" in line
               for line in report["not_established"])
    json.dumps(report, default=str)


def test_the_campaign_objective_becomes_the_report_objective(install_network):
    install_network(_network())
    T.start_campaign("hit LOLE <= 3 h/yr at least cost", 30)
    report = T.build_study_report()
    assert report["objective"] == "hit LOLE <= 3 h/yr at least cost"
    assert report["campaign"]["budget_solves"] == 30


def test_no_campaign_means_no_objective(install_network):
    install_network(_network())
    report = T.build_study_report()
    assert report["objective"] is None
    assert report["campaign"] is None


def test_the_copt_section_brings_its_own_screening_disclosure(install_network):
    """The one section available without a solve must not arrive unlabelled."""
    install_network(_network())
    report = T.build_study_report()
    assert any("screening estimate" in d
               for d in report["required_disclosures"])


def test_the_writing_note_forbids_inventing_beyond_the_payload(install_network):
    install_network(_network())
    note = T.build_study_report()["writing_note"]
    assert "evidence, not prose" in note
    assert "not_established" in note


def test_the_system_prompt_routes_write_ups_here():
    from services import chat_service

    prompt = chat_service._build_system_prompt(chat_service.ChatSession())
    assert "build_study_report" in prompt
    assert "evidence_gaps BEFORE the numbers" in prompt
    assert "not_established" in prompt


@pytest.mark.parametrize("section, payload, why", [
    ("mc", {"status": "done", "result": None, "not_decided": "Not decided: a reason."}, "Not decided: a reason."),
    ("margin_loop", {"status": "not_confident", "not_decided": "Not decided: a reason."}, "Not decided: a reason."),
    ("coupling_loop", {"status": "failed", "error": "no solver"}, "The run failed. Run it again."),
])  # fmt: skip
def test_a_run_without_an_answer_is_listed_as_not_established(section, payload, why):
    """E4-60: it ran, so it is not "never run", and its question stays open with the run's own reason."""
    report = R.build_study_report(_network(), _read_with(**{section: payload}))
    row = next(s for s in report["sections"] if s["id"] == section)
    assert row["status"] == "not_established" and row["reason"] == why
    [line] = [x for x in report["not_established"] if section in x]
    assert line.endswith(why) and "never run" not in line
    assert report["counts"]["sections_established"] == 0


def test_a_search_without_a_confident_plan_is_still_an_answer():
    read = _read_with(margin_loop={"status": "not_confident", "not_decided": None})
    rows = {s["id"]: s for s in R.build_study_report(_network(), read)["sections"]}
    assert rows["margin_loop"]["status"] == "ok"
