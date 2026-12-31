# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The goal page of an integrated design: its rows, its sentence and the change it stores. The page of the frontend is
tested on what this gives today (``frontend/src/pages/hubDesign/__fixtures__/integratedGoal.json``); to write it again:

    python -m tests.test_integrated_design_goal_page
"""

import dataclasses
import itertools
import json
import threading
import uuid
from pathlib import Path

import pytest

import project_templates.eh_templates as T
from routers import integrated_design as route
from services import network_lengths
from services.integrated_design import contracts as C
from services.integrated_design import goal as G
from services.integrated_design import goal_page as P
from services.integrated_design import run
from services.integrated_design import words as W
from tests import test_integrated_design_words as X
from tests import test_site_facts as F
from tests import test_study_chain_routes as chain
from tests import test_viewer_role_gate as gate

from tests.test_reliability_goal import CONFIG_URL, _put

baseline, helpers_state = gate.baseline, gate.helpers_state
world, as_user = gate.world, gate.as_user
key_of, ctx_of = chain.key_of, chain.ctx_of
EXAMPLES = Path(__file__).resolve().parents[2] / "frontend/src/pages/hubDesign/__fixtures__/integratedGoal.json"  # fmt: skip

ASSUMED = C.Source(C.ASSUMED, "template value")
H2 = C.Product("h2", "Hydrogen", "t", 9000.0, "t/yr", True, ASSUMED)
P99 = C.Target("share_delivered", C.PRODUCT, C.AT_LEAST, 0.99, "share", ASSUMED, product="h2", share_of="contract")  # fmt: skip
P97 = C.Target("share_delivered", C.EXPORT, C.AT_LEAST, 0.97, "share", ASSUMED, share_of="no_failures")  # fmt: skip
EVERY = G.Offer(frozenset(G.SUBJECTS), (H2,), (P99,))
LOAD = G.Offer(frozenset({C.ALL_LOAD, C.WHOLE_SITE}))
#: A site with a goal proposed on its critical load.
CARE = G.Offer(LOAD.subjects | {C.CRITICAL_LOAD}, (), (C.Target("lole", C.CRITICAL_LOAD, C.AT_MOST, 3.0, "h/yr", ASSUMED),))  # fmt: skip
#: A site type with 3 h/yr of its own.
WEAK = {"site_archetype": "weak_flexible"}
HOURS, CRITICAL = "lole/all_load//any", "lole/critical_load//any"
BELOW = "hours_below_contract/product/h2/any"
MISSING = "not_delivered/product/h2/any"
ENERGY, SHARE, CO2 = "eens/all_load//any", "share_delivered/product/h2/any", "co2/site//any"  # fmt: skip


def page(config=None, offer=EVERY, periods=(), minimise=None, make_up=None, **rows):
    """``rows`` by the names above in small letters, each a dict of ``RowEdit``."""
    edits = {globals()[k.upper()]: P.RowEdit(**v) for k, v in rows.items()}
    return P.view(config or {}, None, offer, periods, P.Edits(minimise, edits, {k: P.RowEdit(value=x) if isinstance(x, str) else x for k, x in (make_up or {}).items()}))  # fmt: skip


def row(v, id_):
    return next(r for g in v["groups"] for r in g["rows"] if r["id"] == id_)


def after(config, v):
    """The settings once the page's change is stored."""
    return {**config, **v["patch"]}


# ── every site type ──────────────────────────────────────────────────────────


def of_template(name, monkeypatch):
    """The result of a shipped template's example, with the offer its goal comes from."""
    r = X.example(name, monkeypatch)
    loads = {t.subject for t in r.goal.targets} - {C.EXPORT}
    subjects = {t.subject for t in r.goal.targets} | {C.WHOLE_SITE} | ({C.ALL_LOAD} if loads else set())  # fmt: skip
    offer = G.Offer(frozenset(subjects), r.goal.products, r.goal.targets)
    return r, offer, tuple(p.name for p in r.site.periods)


@pytest.mark.parametrize("template", sorted(T.BUILDERS))
def test_every_shipped_template_has_its_goal_proposed_in_the_words_of_the_result(
    template, monkeypatch
):
    r, offer, periods = of_template(template, monkeypatch)
    v = P.view({}, None, offer, periods)
    assert v["sentence"] == W.goal_sentence(r)
    assert (v["changed"], v["patch"], v["problem"], v["notes"]) == (False, None, None, [])  # fmt: skip
    ticked = [x for g in v["groups"] for x in g["rows"] if x["on"]]
    assert len(ticked) == len(r.goal.targets)
    assert all(x["can_confirm"] for x in ticked)

    # Kept as they are, the proposals are stored and read back as the same goal, still assumed.
    kept = P.Edits(rows={x["id"]: P.RowEdit(confirmed=True) for x in ticked})
    w = P.view({}, None, offer, periods, kept)
    assert w["changed"] and w["sentence"] == v["sentence"]
    read = G.read(after({}, w), None, offer).goal
    assert {t.scope: t.limit for t in read.targets} == {t.scope: t.limit for t in r.goal.targets}  # fmt: skip
    assert {t.source.kind for t in read.targets} == {C.ASSUMED}


def test_a_site_is_asked_only_for_what_it_can_be_judged_on():
    export = G.Offer(frozenset({C.EXPORT, C.WHOLE_SITE}), (), (P97,))
    assert [g["title"] for g in page(offer=export)["groups"]] == ["Export to the grid", "Sustainability"]  # fmt: skip
    assert [g["title"] for g in page(offer=LOAD)["groups"]] == ["All load", "Sustainability"]  # fmt: skip
    v = page()
    assert [g["title"] for g in v["groups"]] == [
        "All load", "Critical load", "Heat load", "Hydrogen", "Export to the grid", "Sustainability",
    ]  # fmt: skip
    assert [g["part"] for g in v["groups"]] == ["reliability"] * 5 + ["sustainability"]
    references = [g["reference"] for g in v["groups"]]
    assert references[3] == "Contract: 9,000 t a year."
    assert "as it is today" in references[4] and not any(references[:3])
    assert [g["make_up"] is not None for g in v["groups"]] == [False] * 3 + [True] + [False] * 2  # fmt: skip
    assert v["not_yet"] == [P.INTERRUPTIONS]
    assert page(offer=G.Offer(frozenset({C.WHOLE_SITE})))["not_yet"] == []


# ── what the user changes ────────────────────────────────────────────────────


def test_an_assumed_value_is_edited_confirmed_or_left():
    v = page(WEAK, LOAD)
    r = row(v, HOURS)
    assert (r["value"], r["unit"], r["word"], r["on"]) == ("3", "h a year", "at most", True)  # fmt: skip
    assert r["source"] == {"text": "site type default", "typed": False, "confirmed": False, "site_type": True}  # fmt: skip

    typed = page(WEAK, LOAD, hours=dict(value="5"))
    r = row(typed, HOURS)
    assert (r["value"], r["source"]["typed"], r["can_confirm"]) == ("5", True, False)
    assert typed["patch"]["target_lole_h"] == 5.0
    assert "at most 5 h a year" in typed["sentence"]

    kept = page(WEAK, LOAD, hours=dict(confirmed=True))
    r = row(kept, HOURS)
    assert (r["source"]["confirmed"], r["can_confirm"]) == (True, False)
    assert "target_lole_h" not in kept["patch"]  # the value stays the site type's own
    again = page(after(WEAK, kept), LOAD)
    assert row(again, HOURS)["source"]["confirmed"] and not again["changed"]
    back = page(after(WEAK, kept), LOAD, hours=dict(confirmed=False))
    assert row(back, HOURS)["can_confirm"] and back["changed"]


def test_the_same_value_typed_again_is_no_change():
    for edit in (dict(value="3"), dict(value=" 3 "), dict(value="3.0"), dict(on=True), dict(confirmed=False)):  # fmt: skip
        v = page(WEAK, LOAD, hours=edit)
        assert (v["changed"], v["patch"]) == (False, None), edit
    assert not page({"target_lole_h": 5.0}, LOAD, hours=dict(confirmed=True))["changed"]


def test_a_share_is_typed_in_percent():
    v = page(share=dict(value="98.6"))
    (entry,) = v["patch"]["design_goal"]["targets"]
    assert entry["limit"] == 0.986 and "source" not in entry
    assert row(page(after({}, v)), SHARE)["value"] == "98.6"
    assert "at least 98.6 % of the contract for “Hydrogen”" in v["sentence"]


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("", "has no value yet"),
        ("  ", "has no value yet"),
        ("-1", "needs a number of 0 or more"),
        ("three", "needs a number of 0 or more"),
        ("nan", "needs a number of 0 or more"),
        ("inf", "needs a number of 0 or more"),
        ("1e16", "is too large"),
        ("100.1", "cannot be more than 100 %"),
    ],
)
def test_a_wrong_value_is_named_and_nothing_can_be_stored(text, why):
    v = page(WEAK, share=dict(value=text))
    assert v["problem"] == {"id": SHARE, "text": f"“Hydrogen delivered” {why}."}
    todo = "" if text.strip() else " Type one, or untick it."
    assert (row(v, SHARE)["problem"], row(v, SHARE)["value"]) == (
        f"This {why}.{todo}",
        text.strip(),
    )
    assert v["changed"] and v["patch"] is None
    # The sentence keeps the rest of the goal.
    assert "at most 3 h a year" in v["sentence"]
    assert v["sentence"].endswith("Not counted yet: “Hydrogen” delivered.")
    # Unticked it is in nobody's way, and the wrong number is not kept.
    off = page(WEAK, share=dict(value=text, on=False))
    assert off["problem"] is None and [x["index"] for x in off["patch"]["design_goal"]["targets"]] == ["lole"]  # fmt: skip


def test_no_year_has_more_hours_than_a_year():
    assert page(WEAK, LOAD, hours=dict(value="8760"))["problem"] is None
    v = page(WEAK, LOAD, hours=dict(value="8761"))
    assert v["problem"]["text"] == "“Expected shortfall” cannot be more than the 8,760 h of a year."  # fmt: skip
    assert page({}, LOAD, energy=dict(on=True, value="9000"))["problem"] is None  # fmt: skip


def test_the_edges_of_a_value_are_allowed():
    assert page(WEAK, LOAD, hours=dict(value="0"))["problem"] is None
    assert page(share=dict(value="100"))["problem"] is None


def test_a_wrong_value_is_kept_in_a_field_that_was_empty():
    v = page({}, LOAD, energy=dict(on=True, value="soon"))
    assert (row(v, ENERGY)["value"], row(v, ENERGY)["problem"]) == ("soon", "This needs a number of 0 or more.")  # fmt: skip


def test_a_limit_is_said_as_it_was_typed():
    assert "at least 99.99999 % of" in page(share=dict(value="99.99999"))["sentence"]
    assert "at most 1,234.56789 h" in page({}, LOAD, hours=dict(on=True, value="1234.56789"))["sentence"]  # fmt: skip


def test_a_share_of_failure_free_export_can_be_above_100_percent():
    offer = G.Offer(frozenset({C.EXPORT}), (), (P97,))
    id_ = "share_delivered/export//any"
    v = P.view({}, None, offer, (), P.Edits(rows={id_: P.RowEdit(value="101")}))
    assert v["problem"] is None and "101 %" in v["sentence"]
    v = P.view({}, None, offer, (), P.Edits(rows={id_: P.RowEdit(value="200")}))
    assert v["problem"] is None
    v = P.view({}, None, offer, (), P.Edits(rows={id_: P.RowEdit(value="201")}))
    assert v["problem"]["text"] == "“Export delivered” cannot be more than 200 %."


def test_a_limit_with_a_setting_is_stored_there_and_cleared_there():
    v = page({}, LOAD, co2=dict(on=True, value="4000"))
    assert v["patch"] == {
        "design_goal": {"minimise": "capex", "targets": [{"index": "co2", "subject": "site"}]},
        "co2_limit_t_per_yr": 4000.0,
    }  # fmt: skip
    config = after({}, v)
    assert row(page(config, LOAD), CO2)["on"]
    gone = page(config, LOAD, co2=dict(on=False, value=""))
    assert gone["patch"]["co2_limit_t_per_yr"] is None
    assert gone["patch"]["design_goal"]["targets"] == []
    assert gone["notes"] == ["Saving removes the CO₂ limit from the project."]
    # A value of the goal alone, or one still ticked, is not said to go from the project.
    mwh = {"design_goal": {"targets": [{"index": "eens", "subject": "all_load", "limit": 5.0}]}}  # fmt: skip
    assert page(mwh, LOAD, energy=dict(on=False, value=""))["notes"] == []
    assert page({"co2_limit_t_per_yr": 100.0}, co2=dict(value=""))["notes"] == []
    # The site type's own value was never in the project.
    assert page(WEAK, LOAD, hours=dict(on=False, value=""))["notes"] == []


def test_a_limit_that_is_unticked_keeps_its_value_and_is_named():
    config = {"co2_limit_t_per_yr": 4000.0}
    v = page(config, LOAD, co2=dict(on=False))
    assert row(v, CO2)["off_note"] == "Your value: 4,000 t a year."
    assert "co2_limit_t_per_yr" not in v["patch"]
    assert v["notes"] == [
        "The CO₂ limit of 4,000 t a year is not part of the goal, but it still limits the cost optimisation. "
        "To remove it, tick it, empty its field and untick it again."
    ]
    # And that is how.
    assert page(config, LOAD, co2=dict(on=False, value=""))["patch"]["co2_limit_t_per_yr"] is None  # fmt: skip
    assert page(after(config, v), LOAD)["notes"] == v["notes"]


def test_an_unticked_proposal_is_offered_again_and_an_own_value_is_kept():
    v = page(share=dict(on=False))
    assert v["patch"]["design_goal"]["targets"] == []
    assert (
        row(v, SHARE)["off_note"] == "Proposed: 99 % of the contract. Template value."
    )
    again = page(after({}, v))
    assert (row(again, SHARE)["on"], row(again, SHARE)["value"]) == (False, "99")
    own = page(energy=dict(on=False, value="12.5"))
    (_, entry) = own["patch"]["design_goal"]["targets"][::-1]
    assert (entry["limit"], entry["off"]) == (12.5, True)
    assert row(page(after({}, own)), ENERGY)["off_note"] == "Your value: 12.5 MWh a year."  # fmt: skip
    assert row(v, ENERGY)["off_note"] == P.NO_PROPOSAL


def test_the_days_to_make_up_a_delivery():
    v = page()
    m = next(g["make_up"] for g in v["groups"] if g["make_up"])
    assert (m["value"], m["source"]["typed"], m["problem"]) == ("30", False, "")
    v = page(make_up={"h2": "7"})
    (entry,) = v["patch"]["design_goal"]["targets"]
    assert entry["make_up_days"] == 7.0 and "make_up_source" not in entry
    assert "made up within 7 days" in v["sentence"]
    m = next(g["make_up"] for g in page(after({}, v))["groups"] if g["make_up"])
    assert (m["value"], m["source"]["typed"]) == ("7", True)
    assert not page(make_up={"h2": "30"})["changed"]
    m = next(g["make_up"] for g in page(make_up={"h2": "soon"})["groups"] if g["make_up"])  # fmt: skip
    assert (m["value"], m["problem"]) == ("soon", "This needs a number of 0 or more.")
    bad = page(make_up={"h2": "soon"})
    assert bad["problem"] == {"id": "h2", "text": f"“{P.MAKE_UP}” needs a number of 0 or more."}  # fmt: skip
    assert bad["changed"] and bad["patch"] is None and "within 30 days" in bad["sentence"]  # fmt: skip


def days_of(v):
    return next((g["make_up"] for g in v["groups"] if g["make_up"]), None)


def test_the_days_shown_are_the_days_that_count():
    """One field for a product, whichever of its targets is ticked."""
    edits = {SHARE: P.RowEdit(on=False), BELOW: P.RowEdit(on=True, value="10")}
    v = P.view({}, None, EVERY, (), P.Edits(None, edits, {"h2": P.RowEdit(value="7")}))
    assert "within 7 days" in v["sentence"]
    now = after({}, v)
    assert days_of(page(now))["value"] == "7"
    # A target that is ticked anew takes the days of the others.
    both = page(now, share=dict(on=True))
    assert "within 7 days" in both["sentence"] and days_of(both)["value"] == "7"
    # Without a target that counts there is nothing to make up, and nothing wrong with it.
    none = page(share=dict(on=False), make_up={"h2": "soon"})
    assert days_of(none) is None and none["problem"] is None


def test_the_days_of_a_proposal_are_not_those_of_a_stored_target():
    weekly = dataclasses.replace(P99, make_up=C.MakeUp(7.0, ASSUMED))
    offer = dataclasses.replace(EVERY, proposed=(weekly,))
    v = page(offer=offer)
    assert days_of(v)["value"] == "7" and "within 7 days" in v["sentence"]
    kept = page(offer=offer, share=dict(value="98"))
    assert "within 7 days" in kept["sentence"]
    stored = {"design_goal": {"targets": [{"index": "share_delivered", "subject": "product", "product": "h2", "share_of": "contract", "limit": 0.99}]}}  # fmt: skip
    v = page(stored, offer)
    assert days_of(v)["value"] == "30" and "within 30 days" in v["sentence"]
    assert "within 30 days" in page(stored, offer, energy=dict(on=True, value="5"))["sentence"]  # fmt: skip


def test_targets_that_count_keep_the_days_they_have():
    """An edit elsewhere loses nothing, though the page has one field for a product."""
    h2 = {"subject": "product", "product": "h2"}
    share = {**h2, "index": "share_delivered", "share_of": "contract", "limit": 0.99, "make_up_days": 7.0}  # fmt: skip
    below = {**h2, "index": "hours_below_contract", "limit": 10.0, "make_up_days": 14.0}  # fmt: skip
    v = page({"design_goal": {"targets": [share, below]}}, energy=dict(on=True, value="5"))  # fmt: skip
    assert "within 7 or 14 days" in v["sentence"]
    # One that is off takes the days of the others when it is ticked.
    v = page({"design_goal": {"targets": [share, {**below, "off": True}]}}, below=dict(on=True))  # fmt: skip
    assert "within 7 days" in v["sentence"]
    proposed = (dataclasses.replace(P99, make_up=C.MakeUp(7.0, ASSUMED)), C.Target("hours_below_contract", C.PRODUCT, C.AT_MOST, 10.0, "h/yr", ASSUMED, product="h2", make_up=C.MakeUp(14.0, ASSUMED)))  # fmt: skip
    assert "within 7 or 14 days" in page(offer=dataclasses.replace(EVERY, proposed=proposed))["sentence"]  # fmt: skip


def test_a_target_the_page_would_not_offer_keeps_its_meaning():
    of_plant = dataclasses.replace(P99, share_of="no_failures")
    v = page(offer=dataclasses.replace(EVERY, proposed=(of_plant,)), energy=dict(on=True, value="5"))  # fmt: skip
    assert next(t for t in v["patch"]["design_goal"]["targets"] if t["subject"] == "product")["share_of"] == "no_failures"  # fmt: skip
    # What is stored counts, not what is proposed today, also for a target that is off.
    said = {"index": "share_delivered", "subject": "product", "product": "h2", "share_of": "contract", "limit": 0.9, "source": {"kind": "library", "text": "x"}}  # fmt: skip
    for off in ({}, {"off": True}):
        v = page({"design_goal": {"targets": [{**said, **off}]}}, dataclasses.replace(EVERY, proposed=(of_plant,)), energy=dict(on=True, value="5"))  # fmt: skip
        stored = next(t for t in v["patch"]["design_goal"]["targets"] if t["subject"] == "product")  # fmt: skip
        assert {k: stored.get(k) for k in {**said, **off}} == {**said, **off}
    missing = {"index": "not_delivered", "subject": "product", "product": "h2", "limit": 5.0, "unit": "t/yr"}  # fmt: skip
    v = page({"design_goal": {"targets": [missing]}})
    assert row(v, MISSING)["unit"] == "t a year" and v["problem"] is None
    # The contract is in another unit now: the number means something else until it is typed again.
    kilos = dataclasses.replace(EVERY, products=(dataclasses.replace(H2, contract_unit="kg/yr"),))  # fmt: skip
    config = {"design_goal": {"targets": [missing]}}
    v = page(config, kilos, energy=dict(on=True, value="5"))
    assert v["patch"] is None and row(v, MISSING)["problem"].startswith("The limit was set in t/yr and is counted in kg/yr now")  # fmt: skip
    v = page(config, kilos, missing=dict(value="5"))
    assert v["problem"] is None
    assert G.read(after(config, v), None, kilos).goal.targets[0].unit == "kg/yr"


def test_the_assumed_days_are_confirmed_and_stay_assumed():
    assert days_of(page())["can_confirm"]
    v = page(make_up={"h2": P.RowEdit(confirmed=True)})
    assert (days_of(v)["can_confirm"], days_of(v)["source"]["confirmed"]) == (False, True)  # fmt: skip
    now = after({}, v)
    assert not page(now)["changed"] and days_of(page(now))["source"]["confirmed"]
    (target,) = G.read(now, None, EVERY).goal.targets
    assert (target.make_up.days, target.make_up.source.kind) == (30.0, C.ASSUMED)
    assert target.make_up.source.text.endswith(", confirmed")
    typed = page(now, make_up={"h2": "7"})
    assert not days_of(typed)["source"]["confirmed"] and days_of(typed)["source"]["typed"]  # fmt: skip
    assert not page(after(now, typed), make_up={"h2": P.RowEdit(confirmed=True)})["changed"]  # fmt: skip


def test_a_proposal_for_a_limit_with_a_setting_stays_a_proposal():
    """It is not written to the settings as if the user had typed it, and it stops nothing else from being stored."""
    hours = C.Target("lole", C.ALL_LOAD, C.AT_MOST, 3.0, "h/yr", ASSUMED)
    offer = dataclasses.replace(LOAD, proposed=(hours,))
    v = page({}, offer, co2=dict(on=True, value="4000"))
    assert "target_lole_h" not in v["patch"] and "at most 3 h a year" in v["sentence"]
    assert row(page(after({}, v), offer), HOURS)["can_confirm"]
    assert row(page({"target_lole_h": 5.0}, offer), HOURS)["value"] == "5"


def test_what_is_minimised_is_changed_and_what_no_run_can_is_said():
    v = page(minimise=C.LIFETIME_COST)
    assert v["sentence"].startswith("Lowest lifetime cost")
    assert v["patch"]["design_goal"]["minimise"] == C.LIFETIME_COST
    capex, lifetime = page()["minimise"]["options"]
    assert (capex["not_yet"], lifetime["not_yet"][:17]) == ("", "Not yet available")
    assert page()["minimise"]["value"] == C.CAPEX and not page(minimise=C.CAPEX)["changed"]  # fmt: skip


# ── what stands beside the rows ──────────────────────────────────────────────


def test_a_limit_on_the_critical_load_that_asks_for_nothing_more_says_so():
    def said(whole, part, **kw):
        v = page({"target_lole_h": whole}, critical=dict(on=True, value=part), **kw)
        return row(v, CRITICAL)["within"]

    assert said(3.0, "3") == said(3.0, "5") and "at most" not in said(3.0, "3")
    assert "“Expected shortfall”, which already has to stay within 3 h a year" in said(3.0, "5")  # fmt: skip
    assert said(3.0, "1") == ""
    assert said(3.0, "5", hours=dict(on=False)) == ""
    assert said(3.0, "wrong") == said(3.0, "5", hours=dict(value="wrong")) == ""


def test_no_reliability_goal_is_said_and_a_co2_limit_is_none():
    assert page()["no_reliability"] == ""
    v = page(share=dict(on=False), co2=dict(on=True, value="4000"))
    assert v["no_reliability"] == P.NO_RELIABILITY
    assert (
        page({}, LOAD)["sentence"] == "Lowest investment, without a reliability goal."
    )


def test_several_periods_are_named_and_one_is_not():
    v = page(periods=("2030", "2035"))
    assert v["every_period"] == "Each value has to hold in every period: 2030 and 2035. There is no average over the years."  # fmt: skip
    assert v["sentence"].endswith("This holds in each of 2030 and 2035.")
    assert page(periods=("all",))["every_period"] == page()["every_period"] == ""


def test_limits_that_live_elsewhere_are_shown_with_their_place():
    none = {x["name"]: x["value"] for x in page()["elsewhere"]}
    assert none == {
        "Carbon-free energy target": "not set", "Minimum renewable share": "not set", "CO₂ price": "not set",
        "Budget": "not set", "Grid connection": "",
    }  # fmt: skip
    config = dict(min_cfe_share=0.9, min_renewable_fraction=0.5, co2_price=80.0, capex_budget_per_period={"2030": 5e6, "2035": 7e6})  # fmt: skip
    rows = page(config)["elsewhere"]
    assert [x["value"] for x in rows] == ["at least 90 %", "at least 50 %", "€ 80 a tonne", "2030: € 5 m · 2035: € 7 m", ""]  # fmt: skip
    assert [x["place"]["name"] for x in rows] == ["Scenarios & optimisation"] + ["Solver settings"] * 3 + ["Connection & grid"]  # fmt: skip
    unset = page({"co2_price": None, "co2_price_per_period": None, "capex_budget_per_period": None})  # fmt: skip
    assert [x["value"] for x in unset["elsewhere"]][2:4] == ["not set", "not set"]
    staged = page({"co2_price": 80.0, "co2_price_per_period": {"2030": 90.0}})
    assert staged["elsewhere"][2]["value"] == "set for each period"


# ── a stored goal the page cannot show as it is ──────────────────────────────


def test_a_target_whose_product_is_gone_can_be_unticked():
    config = after({}, page(share=dict(confirmed=True)))
    v = page(config, LOAD)
    assert row(v, SHARE)["name"] == "h2 delivered"
    assert v["problem"]["text"] == "“h2 delivered” does not fit this site."
    assert row(v, SHARE)["problem"].startswith("This site has no product")
    assert v["patch"] is None
    fixed = page(config, LOAD, share=dict(on=False))
    assert fixed["problem"] is None
    G.read(after(config, fixed), None, LOAD)


def test_every_field_of_a_stored_target_survives_a_change_elsewhere():
    kept = {"index": "outage_hours", "subject": "critical_load", "duration": "long", "limit": 2.0, "source": {"kind": "library", "text": "a contract"}}  # fmt: skip
    share = {"index": "share_delivered", "subject": "product", "product": "h2", "share_of": "contract", "limit": 0.95,
             "make_up_days": 7.0, "make_up_source": {"kind": "library", "text": "a contract"}, "make_up_confirmed": True, "confirmed": True}  # fmt: skip
    config = {"design_goal": {"minimise": "capex", "targets": [share, kept]}}
    v = page(config, minimise=C.LIFETIME_COST)
    assert v["patch"]["design_goal"] == {"minimise": C.LIFETIME_COST, "targets": [share, kept]}  # fmt: skip
    assert row(v, "outage_hours/critical_load//long")["name"].endswith("(long interruptions only)")  # fmt: skip


def test_a_damaged_goal_is_said_and_saving_replaces_it():
    v = page({**WEAK, "design_goal": {"x": 1}}, LOAD)
    assert v["notes"] == [P.DAMAGED] and v["changed"]
    assert [x["index"] for x in v["patch"]["design_goal"]["targets"]] == ["lole"]


def test_a_name_from_the_project_is_cut_and_cleaned():
    odd = dataclasses.replace(H2, label="H\ud800\x002 " + "x" * 300)
    v = page(offer=dataclasses.replace(EVERY, products=(odd,)))
    json.dumps(v, ensure_ascii=False).encode()
    title = next(g["title"] for g in v["groups"] if g["id"] == "product/h2")
    assert title.startswith("H2 xx") and len(title) <= W.MOST_NAME


# ── a proposal beside the user's own value ───────────────────────────────────


def ticked(v):
    return row(v, HOURS)["on"], row(v, CRITICAL)["on"]


def test_a_proposal_stricter_than_the_users_own_value_is_not_ticked():
    assert ticked(page(WEAK, CARE)) == (True, True)
    own = {**WEAK, "target_lole_h": 10.0}
    v = page(own, CARE)
    # The row says why it is off; no note says it again.
    assert ticked(v) == (True, False) and not v["changed"] and not v["notes"]
    assert row(v, CRITICAL)["off_note"].endswith(" It is stricter than your own value for all load, so the app does not tick it.")  # fmt: skip
    assert [t.subject for t in G.read(own, None, CARE).goal.targets] == [C.ALL_LOAD]
    for no_looser in (3.0, 2.0):
        assert ticked(page({"target_lole_h": no_looser}, CARE)) == (True, True)
        assert len(G.read({"target_lole_h": no_looser}, None, CARE).goal.targets) == 2


def test_typing_a_looser_value_takes_the_apps_tick_away_and_not_the_users():
    typed = page(WEAK, CARE, hours=dict(value="10"))
    assert ticked(typed) == (True, False)
    saved = after(WEAK, typed)
    assert ticked(page(saved, CARE)) == (True, False)
    for own in (dict(on=True), dict(confirmed=True), dict(value="4")):
        v = page(WEAK, CARE, hours=dict(value="10"), critical=own)
        assert ticked(v) == (True, True)
        # What was saved so stays when something else changes.
        assert ticked(page(after(WEAK, v), CARE, minimise=C.LIFETIME_COST)) == (True, True)  # fmt: skip
    assert ticked(page(WEAK, CARE, hours=dict(value="10", on=False))) == (False, True)


def test_a_looser_value_from_anywhere_takes_the_apps_tick_too():
    saved = after(WEAK, page(WEAK, CARE, minimise=C.LIFETIME_COST, energy=dict(on=True, value="5")))  # fmt: skip
    assert ticked(page(saved, CARE)) == (True, True)
    assert ticked(page(saved, CARE, hours=dict(value="10"))) == (True, False)
    elsewhere = {**saved, "target_lole_h": 10.0}
    v = page(elsewhere, CARE)
    assert ticked(v) == (True, False) and not v["changed"]
    assert ("lole", C.CRITICAL_LOAD) not in {(t.index, t.subject) for t in G.read(elsewhere, None, CARE).goal.targets}  # fmt: skip


def test_a_tick_the_user_set_stays_whatever_the_value_for_all_load_does():
    config = after(WEAK, page(WEAK, CARE, hours=dict(value="10"), critical=dict(on=True)))  # fmt: skip
    for hours in (dict(value="2"), dict(value="10"), dict(on=False), dict(on=True)):
        config = after(config, page(config, CARE, hours=hours))
        assert ticked(page(config, CARE)) == (hours.get("on", True), True)
    # Unticked, it is a proposal again.
    config = after(config, page(config, CARE, critical=dict(on=False)))
    assert "chosen" not in json.dumps(config)
    assert ticked(page(config, CARE)) == (True, False)


def test_a_value_the_user_confirmed_is_their_own():
    template = {"pack_overrides": {"target_lole_h": 10.0}}
    assert ticked(P.view({}, template, CARE)) == (True, True)
    v = P.view({}, template, CARE, (), P.Edits(rows={HOURS: P.RowEdit(confirmed=True)}))
    assert ticked(v) == (True, False)
    assert len(G.read(v["patch"], template, CARE).goal.targets) == 1


def test_the_page_and_the_goal_agree_on_what_counts():
    """Every mix of who set which value, with the critical load's row as the app, or the user, left it."""
    entry = {"index": "lole", "subject": C.CRITICAL_LOAD, "limit": 3.0, "source": {"kind": "assumed", "text": "x"}}  # fmt: skip
    marks = ({}, {"off": True}, {"confirmed": True}, {"chosen": True}, {"source": None})
    whole = {"index": "lole", "subject": C.ALL_LOAD}
    lists = [None, *([w, {**entry, **m}] for m in marks for w in (whole, {**whole, "off": True}, {**whole, "confirmed": True}))]  # fmt: skip
    for own, templated, targets in itertools.product((None, 2.0, 10.0), (4.0, 10.0), lists):  # fmt: skip
        config = {"target_lole_h": own, "design_goal": targets and {"targets": targets}}
        template = {"pack_overrides": {"target_lole_h": templated}}
        v = P.view(config, template, CARE)
        counted = {(t.index, t.subject) for t in G.read(config, template, CARE).goal.targets}  # fmt: skip
        assert ticked(v) == (("lole", C.ALL_LOAD) in counted, ("lole", C.CRITICAL_LOAD) in counted)  # fmt: skip
        assert not v["changed"]


def test_a_proposal_on_other_interruptions_or_another_index_stays():
    long = dataclasses.replace(CARE.proposed[0], duration="long")
    energy = C.Target("eens", C.CRITICAL_LOAD, C.AT_MOST, 1.0, "MWh/yr", ASSUMED)
    offer = dataclasses.replace(CARE, proposed=(long, energy))
    v = page({"target_lole_h": 10.0}, offer)
    assert row(v, "lole/critical_load//long")["on"]
    assert row(v, "eens/critical_load//any")["on"]
    assert len(G.read({"target_lole_h": 10.0}, None, offer).goal.targets) == 3


def test_the_contract_of_each_period_is_shown():
    def said(**by_period):
        p = dataclasses.replace(H2, contract=by_period["y2027"], contract_by_period={k[1:]: x for k, x in by_period.items()})  # fmt: skip
        v = page(offer=dataclasses.replace(EVERY, products=(p,)))
        return next(g["reference"] for g in v["groups"] if g["id"] == "product/h2")

    assert said(y2027=9000.0, y2030=12000.0) == "Contract: 9,000 t a year in 2027 and 12,000 in 2030."  # fmt: skip
    assert said(y2027=94279.5, y2030=0.123456) == "Contract: 94,280 t a year in 2027 and 0.1235 in 2030."  # fmt: skip
    assert said(y2027=876.0000000000001, y2030=876.0) == "Contract: 876 t a year."
    assert said(y2027=9000.0, y2030=9000.0) == "Contract: 9,000 t a year."


def test_products_beyond_the_most_are_counted_without_quotes():
    offer = dataclasses.replace(LOAD, left_out=(("3 more products", "a project can have at most 50"),))  # fmt: skip
    assert page(offer=offer)["notes"] == ["3 more products cannot have a goal: a project can have at most 50."]  # fmt: skip


def test_a_product_left_out_says_why():
    offer = dataclasses.replace(
        LOAD, left_out=(("H\ud8002", "it has no amount in 2030"),)
    )
    assert page(offer=offer)["notes"] == ["“H2” cannot have a goal: it has no amount in 2030."]  # fmt: skip


def test_a_co2_limit_of_zero_is_a_limit():
    v = page({"co2_limit_t_per_yr": 0.0}, LOAD)
    assert (row(v, CO2)["value"], row(v, CO2)["on"], v["notes"]) == ("0", True, [])


def test_a_planning_year_nobody_can_mean_is_not_read():
    years = {"multi_investment_periods": True}
    assert P.planning_years({**years, "investment_periods": [1, 9999]}) == (("1", "9999"), True)  # fmt: skip
    assert P.planning_years({**years, "investment_periods": [0, 2030, 10000]}) == (("2030",), False)  # fmt: skip


# ── the routes ───────────────────────────────────────────────────────────────


@pytest.fixture
def hydrogen(client, api_project, project_storage_dir, ctx_of):
    """An open project whose network delivers hydrogen, as its own file states."""
    name = api_project("hub")
    assert client.post(f"/api/projects/{name}").status_code == 200
    (project_storage_dir(name) / "eh_template.json").write_text(json.dumps(F._block()))
    ctx_of(name).network = F._hub()
    return name


def test_the_page_offers_what_the_open_network_delivers(client, hydrogen):
    v = client.get(_url(hydrogen)).json()
    share = row(v, "share_delivered/product/offtake/any")
    assert (share["value"], share["on"]) == ("99", True)
    assert next(g for g in v["groups"] if g["id"] == "product/offtake")["reference"] == "Contract: 17,520 t a year."  # fmt: skip
    typed = {"rows": {share["id"]: {"value": "98"}}}
    patch = client.post(_url(hydrogen, "check"), json=typed).json()["patch"]
    assert client.put(CONFIG_URL, json=patch).status_code == 200
    now = client.get(_url(hydrogen)).json()
    assert row(now, share["id"])["value"] == "98" and now["stored"]


def test_every_template_offers_all_the_goals_it_states_and_an_unknown_grid_is_said():
    for name in F.KINDS:
        n = F._sized(F.build_for_solve(F.T, name))
        assert G.offer_of(F._marker(name), n, {}).left_out == ()
    n = F.T.BUILDERS["eh_ipp_hybrid"]()
    n.links["eh_role"], n.buses["eh_poc"] = "", False
    notes = P.view({}, None, G.offer_of(F._marker("eh_ipp_hybrid"), n, {}))["notes"]
    assert notes[0].startswith("“Export to the grid” cannot have a goal: it is not known whether the site can export (")  # fmt: skip


def test_the_contract_grows_as_the_demand_of_the_solve_does(client, hydrogen, ctx_of):
    n = ctx_of(hydrogen).network = F._hub()
    n.set_investment_periods([2030, 2035])
    n.loads_t.p_set["offtake"] = 2.0
    grows = {"multi_investment_periods": True, "investment_periods": [2030, 2035], "load_scalers": {"2035": 2.0}}  # fmt: skip
    assert client.put(CONFIG_URL, json=grows).status_code == 200
    v = client.get(_url(hydrogen)).json()
    assert next(g for g in v["groups"] if g["id"] == "product/offtake")["reference"] == "Contract: 17,520 t a year in 2030 and 35,040 in 2035."  # fmt: skip


def test_a_run_works_for_the_goal_the_page_shows(client, hydrogen, ctx_of):
    ctx = ctx_of(hydrogen)
    ctx.network = n = F._hub()
    n.set_investment_periods([2030, 2035])
    n.loads_t.p_set["offtake"] = 2.0
    grows = {"multi_investment_periods": True, "investment_periods": [2030, 2035], "load_scalers": {"2035": 2.0}}  # fmt: skip
    assert client.put(CONFIG_URL, json=grows).status_code == 200
    v = client.get(_url(hydrogen)).json()
    goal = run.goal_of(n, ctx.solver_state["solver_config"], ctx.storage_dir)
    (product,) = goal.products
    assert product.contract_by_period == pytest.approx({"2030": 17_520, "2035": 35_040})
    told = next(g for g in v["groups"] if g["id"] == "product/offtake")["reference"]
    assert told == f"Contract: {W.contract(product)}."


def test_no_page_while_a_solve_runs_and_the_right_contract_after_it(client, hydrogen, ctx_of, monkeypatch):  # fmt: skip
    ctx = ctx_of(hydrogen)
    ctx.network = n = F._hub()
    n.set_investment_periods([2030, 2035])
    n.loads_t.p_set["offtake"] = 2.0
    typed = n.loads_t.p_set.copy()
    grows = {"multi_investment_periods": True, "investment_periods": [2030, 2035], "load_scalers": {"2035": 2.0}}  # fmt: skip
    assert client.put(CONFIG_URL, json=grows).status_code == 200
    end = threading.Event()

    def solve():
        """The solve holds the grown loads in the open network until it ends."""
        n.loads_t.p_set.loc[2035, "offtake"] = 4.0
        ctx.solver_state["thread"] = t = threading.Thread(target=end.wait, daemon=True)
        t.start()

    def ask():
        return client.get(_url(hydrogen)), client.post(_url(hydrogen, "check"), json={})

    def refused(r):
        d = r.json()["detail"]
        assert (r.status_code, d["error_kind"], d["message"]) == (409, "solver_in_flight", route.SOLVING)  # fmt: skip

    try:
        solve()
        for r in ask():
            refused(r)
        # One that ends during the read has changed what was read before.
        with monkeypatch.context() as m:
            m.setattr(G, "offer_of", lambda *_: (end.set(), ctx.solver_state["thread"].join(10)))  # fmt: skip
            refused(client.get(_url(hydrogen)))
        end.clear()
        # One that begins during the read, whether the read then fails or not.
        for fails in (False, True):
            ctx.solver_state["thread"] = None

            def begins(*_, fails=fails):
                solve()
                if fails:
                    raise KeyError("half")

            with monkeypatch.context() as m:
                m.setattr(G, "offer_of", begins)
                refused(client.get(_url(hydrogen)))
    finally:
        end.set()
        ctx.solver_state["thread"].join(10)
    n.loads_t.p_set = typed
    for r in ask():
        assert next(g for g in r.json()["groups"] if g["id"] == "product/offtake")["reference"] == "Contract: 17,520 t a year in 2030 and 35,040 in 2035."  # fmt: skip
    ctx.solver_state["thread"] = None


def test_a_network_that_cannot_be_read_gives_no_page(client, hydrogen, ctx_of, monkeypatch):  # fmt: skip
    ctx = ctx_of(hydrogen)

    # A change that runs while the facts are read: neither its half nor its error is shown.
    def changed(*_):
        ctx.write_epoch.begin()
        ctx.write_epoch.end()
        raise KeyError("half")

    with monkeypatch.context() as m:
        m.setattr(G, "offer_of", changed)
        assert client.get(_url(hydrogen)).status_code == 409
    with monkeypatch.context() as m:
        m.setattr(route.study_chain, "_resident", lambda *_: None)
        for r in (client.get(_url(hydrogen)), client.post(_url(hydrogen, "check"), json={})):  # fmt: skip
            assert (r.status_code, r.json()["detail"]) == (409, route.NOT_OPEN)


def _url(name, *more):
    return "/".join((f"/api/projects/{name}/integrated-design/goal", *more))


def test_the_page_of_an_open_project_is_changed_stored_and_read_back(client, api_project):  # fmt: skip
    name = api_project("goal")
    assert client.post(f"/api/projects/{name}").status_code == 200
    _put(client, site_archetype="weak_flexible")
    got = client.get(_url(name)).json()
    assert (row(got, HOURS)["value"], got["changed"]) == ("3", False)
    body = {
        "rows": {HOURS: {"value": "2"}, CO2: {"on": True, "value": "100"}},
        "make_up": {"h2": {"value": "7"}},
    }
    checked = client.post(_url(name, "check"), json=body)
    assert checked.status_code == 200, checked.text
    assert client.get(_url(name)).json() == got  # nothing is stored by asking
    assert client.put(CONFIG_URL, json=checked.json()["patch"]).status_code == 200
    now = client.get(_url(name)).json()
    assert now["sentence"] == checked.json()["sentence"] != got["sentence"]
    assert not now["changed"]


@pytest.mark.parametrize(
    "body",
    [
        {"minimise": "co2"},
        {"other": 1},
        {"rows": {HOURS: {"limit": 1}}},
        {"rows": {HOURS: {"value": "1" * 41}}},
        {"rows": {str(k): {} for k in range(201)}},
        {"make_up": {"h2": {"on": True}}},
        {"make_up": {str(k): {} for k in range(C.MAX_PRODUCTS + 1)}},
    ],
)
def test_a_body_nobody_can_mean_is_refused(client, api_project, body):
    assert client.post(_url(api_project("goal"), "check"), json=body).status_code == 422


ODD = (True, "3", [], {}, [1], {"a": [1]}, float("nan"), float("inf"), -1, 10**400, 1e15, "\ud800")  # fmt: skip


@pytest.mark.parametrize("odd", ODD, ids=lambda x: ascii(x)[:20])
def test_a_saved_setting_of_the_wrong_kind_is_not_set(client, api_project, project_storage_dir, monkeypatch, odd):  # fmt: skip
    """A project that is not open is read from its file, which can come from elsewhere."""
    name = api_project("goal")
    d = project_storage_dir(name)
    monkeypatch.setattr(network_lengths, "active_project_dir", lambda: None)
    (d / "eh_template.json").write_text("{}")
    usual = client.get(_url(name)).json()
    keys = ("target_lole_h", "co2_limit_t_per_yr", "min_cfe_share", "min_renewable_fraction", "co2_price",
            "co2_price_per_period", "capex_budget_per_period", "investment_periods", "site_archetype")  # fmt: skip
    for key in keys:
        for value in (odd, {"2030": odd}):
            config = {key: value, "multi_investment_periods": True}
            (d / "solver_config.json").write_text(json.dumps(config))
            for r in (client.get(_url(name)), client.post(_url(name, "check"), json={})):  # fmt: skip
                assert r.status_code == 200, (key, value)
                if key not in ("site_archetype", "co2_price_per_period", "investment_periods"):  # fmt: skip
                    assert r.json()["elsewhere"] == usual["elsewhere"], (key, value)
                    assert r.json()["groups"] == usual["groups"], (key, value)
                    empty = key in P.BY_PERIOD and value == {}
                    assert ("cannot be read" in str(r.json()["notes"])) != empty, (key, value)  # fmt: skip
    (d / "solver_config.json").write_text("{}")
    for block in ({"pack_overrides": odd}, {"pack_overrides": {"target_lole_h": odd}}, {"recommended_archetype": odd}):  # fmt: skip
        (d / "eh_template.json").write_text(json.dumps(block))
        assert client.get(_url(name)).status_code == 200, block


def test_years_that_cannot_be_read_are_said():
    config = {"multi_investment_periods": True, "investment_periods": [2030, "x", True]}
    assert P.planning_years(config) == (("2030",), False)
    assert P.planning_years(config | {"investment_periods": [2030]}) == (("2030",), True)  # fmt: skip
    assert P.planning_years(config | {"multi_investment_periods": False}) == ((), True)
    assert P.view(config, None, G.Offer(frozenset({C.WHOLE_SITE})))["notes"] == [
        "These settings of the project cannot be read and count as not set: planning years."
    ]


def test_half_a_character_is_refused(client, api_project):
    row = page()["groups"][0]["rows"][0]["id"]
    body = json.dumps({"rows": {row: {"on": True, "value": "\ud800"}, "\ud800": {}}, "make_up": {"\ud800": {"value": "\ud800"}}})  # fmt: skip
    r = client.post(_url(api_project("goal"), "check"), content=body, headers={"content-type": "application/json"})  # fmt: skip
    assert r.status_code == 422
    r = client.post(_url("goal", "check"), content='{"\\ud800": 1}', headers={"content-type": "application/json"})  # fmt: skip
    assert r.status_code == 422


def test_a_change_to_a_row_that_is_gone_is_said():
    offer = G.Offer(frozenset({C.WHOLE_SITE}))
    edits = P.Edits(None, {"gone": P.RowEdit(value="3")}, {})
    assert P.view({}, None, offer, (), edits)["notes"] == [P.GONE]
    assert P.view({}, None, offer)["notes"] == []


@pytest.mark.parametrize("name, field", [("co2", "co2_limit_t_per_yr"), ("hours", "target_lole_h")])  # fmt: skip
def test_a_wrong_number_in_a_row_that_is_off_keeps_the_limit(name, field):
    config = {field: 7.0}
    v = page(config, **{name: dict(on=False, value="-5")})
    assert after(config, v)[field] == 7.0
    assert (v["problem"], v["notes"]) == (None, page(config, **{name: dict(on=False)})["notes"])  # fmt: skip
    assert "7" in row(v, globals()[name.upper()])["off_note"]


def test_a_wrong_number_in_a_row_that_is_off_keeps_the_stored_target():
    config = after({}, page(share=dict(value="95")))
    kept = after(config, page(config, share=dict(on=False, value="-5")))
    again = row(page(kept, share=dict(on=True)), SHARE)
    assert (again["value"], again["problem"]) == ("95", "")


def test_a_limit_the_goal_leaves_out_says_what_it_still_does():
    listed = {"design_goal": {"targets": []}, "co2_limit_t_per_yr": 7.0, "target_lole_h": 5.0}  # fmt: skip
    hours, co2 = page(listed, LOAD)["notes"]
    assert co2.startswith("The CO₂ limit of 7 t a year is not part of the goal, but it still limits")  # fmt: skip
    assert hours.startswith("The allowed shortfall of 5 h a year is not part of the goal, but the project’s other")  # fmt: skip
    # Without a load there is no field to empty.
    no_load = page(listed, G.Offer(frozenset({C.WHOLE_SITE})))["notes"][0]
    assert no_load.endswith("because this site has no load.")


def test_a_goal_counts_as_stored_once_it_is_saved():
    assert [page(x)["stored"] for x in ({}, {"design_goal": {}}, {"design_goal": 3})] == [False, True, False]  # fmt: skip


def test_only_what_the_site_type_decides_says_so():
    said = {r["id"]: (r["source"] or {}).get("site_type") for g in page(WEAK)["groups"] for r in g["rows"]}  # fmt: skip
    assert (said[HOURS], said[SHARE]) == (True, False)
    assert not row(page(WEAK, hours=dict(value="5")), HOURS)["source"]["site_type"]


def test_minus_zero_is_zero():
    assert str(P._parsed("-0")[0]) == "0.0"


def test_the_largest_number_of_days_is_refused():
    v = page(make_up={"h2": "1e15"})
    assert v["problem"]["text"] == f"“{P.MAKE_UP}” is too large."


def test_a_viewer_reads_the_page_and_everyone_else_gets_the_plain_404(world, as_user, other_org_client):  # fmt: skip
    before = gate._state(world)
    viewer = as_user(world["viewer"])
    assert viewer.get(_url(world["project"])).status_code == 200
    # A check stores nothing, so a viewer may ask for it.
    assert viewer.post(_url(world["project"], "check"), json={}).status_code == 200
    editor = as_user(world["editor"])
    assert editor.post(_url(world["project"], "check"), json={}).status_code == 200
    assert gate._state(world) == before
    member = as_user(gate._member(world["session_local"], gate._org_of(world)))
    for who in (member, other_org_client):
        for ask in (lambda n: who.get(_url(n)), lambda n: who.post(_url(n, "check"), json={})):  # fmt: skip
            real, fake = ask(world["project"]), ask(uuid.uuid4())
            assert (real.status_code, real.json()) == (fake.status_code, fake.json())
            assert real.status_code == 404


# ── the page of the frontend ─────────────────────────────────────────────────


def examples(monkeypatch) -> dict:
    def template(name):
        n = F.T.BUILDERS[name]()
        periods = tuple(str(p) for p in n.investment_periods)
        marker = F._marker(name)
        return P.view({}, marker, G.offer_of(marker, n, {}), periods)

    out = {name: template(name) for name in sorted(T.BUILDERS)}
    kept = after({}, page(share=dict(confirmed=True)))
    out |= {
        "every_row": page(WEAK),
        "typed": page(WEAK, hours=dict(value="5"), make_up={"h2": "7"}),
        "confirmed": page(WEAK, LOAD, hours=dict(confirmed=True)),
        "no_value": page(WEAK, energy=dict(on=True)),
        "too_much": page(WEAK, share=dict(value="101")),
        "nothing_ticked": page(WEAK, LOAD, hours=dict(on=False)),
        "nothing_more": page(WEAK, critical=dict(on=True, value="5")),
        "product_gone": page(kept, LOAD),
        "stricter": page({**WEAK, "target_lole_h": 10.0}, CARE),
        "no_product": page(WEAK, dataclasses.replace(LOAD, left_out=(("Hydrogen", "its amount is not set yet for the years of this project. Set the yearly amount of its load for 2027, 2030 and 2035"),))),
        "left_out": page({**WEAK, "co2_limit_t_per_yr": 4000.0}, LOAD, co2=dict(on=False)),
    }  # fmt: skip
    return out


def test_the_page_is_tested_on_what_the_backend_says(monkeypatch):
    now = json.loads(json.dumps(examples(monkeypatch)))
    kept = json.loads(EXAMPLES.read_text(encoding="utf-8"))
    assert kept == now, "write the examples again (module docstring)"


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as m:
        text = json.dumps(examples(m), indent=1, ensure_ascii=False)
    EXAMPLES.write_text(text + "\n", encoding="utf-8")
