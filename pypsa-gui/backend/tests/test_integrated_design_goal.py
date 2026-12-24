# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""The stored goal of an integrated design: its form, how it is read, and that it moves nothing else."""

import dataclasses
import json
from pathlib import Path

import pytest

from routers.projects import _dropped_goal, _solver_config_from_dict
from services import reliability_goal
from services.integrated_design import contracts as C
from services.integrated_design import goal as G
from services.integrated_design import inputs
from services.solver_service import SolverConfig
from tests.test_reliability_goal import CONFIG_URL, _network, _put

TEMPLATES = Path(G.__file__).resolve().parents[2] / "project_templates"
ASSUMED = C.Source(C.ASSUMED, "template value")
H2 = C.Product("h2", "Hydrogen", "t", 9000.0, "t/yr", True, ASSUMED)
SHARE = {"index": "share_delivered", "subject": "product", "product": "h2", "share_of": "contract", "limit": 0.99}  # fmt: skip
HOURS = {"index": "lole", "subject": "all_load"}
CO2 = {"index": "co2", "subject": "site"}
HOSPITAL = {"index": "lole", "subject": "critical_load", "limit": 1.0}
P99 = C.Target("share_delivered", C.PRODUCT, C.AT_LEAST, 0.99, "share", ASSUMED, product="h2", share_of="contract")  # fmt: skip
EVERY = G.Offer(frozenset(G.SUBJECTS), (H2,), (P99,))
LOAD_ONLY = G.Offer(frozenset({C.ALL_LOAD, C.WHOLE_SITE}))


MISSED = {"index": "not_delivered", "subject": "product", "product": "h2", "limit": 5.0}  # fmt: skip


def goal(*targets, **more):
    return {"targets": list(targets), **more}


def read(stored=None, offer=EVERY, template=None, **settings):
    return everything(stored, offer, template, **settings).goal


def everything(stored=None, offer=EVERY, template=None, **settings):
    return G.read({G.FIELD: stored, **settings}, template, offer)


def limits(g: C.Goal) -> list:
    return [(t.index, t.subject, t.limit, t.unit) for t in g.targets]


# ── the form ─────────────────────────────────────────────────────────────────


def test_a_goal_is_stored_as_it_was_given_with_what_is_minimised():
    full = {**SHARE, "duration": "long", "make_up_days": 7.0, "source": {"kind": "library", "text": "a contract"}}  # fmt: skip
    assert G.validate(goal(HOURS, full)) == {"minimise": "capex", "targets": [HOURS, full]}  # fmt: skip
    assert G.validate({"minimise": "lifetime_cost"}) == {"minimise": "lifetime_cost"}  # fmt: skip
    assert G.validate(goal({**HOURS, "product": None})) == G.validate(goal(HOURS))


@pytest.mark.parametrize(
    ("raw", "why"),
    [
        ([], "must be an object"),
        ({"goal": 1}, "a field nobody knows"),
        ({"minimise": "co2"}, "what is minimised"),
        ({"minimise": ["capex"]}, "what is minimised"),
        ({"targets": "lole"}, "must be a list"),
        (goal(*[HOSPITAL] * 51), "at most 50"),
        (goal("lole"), "a target must be an object"),
        (goal({**HOSPITAL, "price": 1}), "a field nobody knows"),
        (goal({**HOSPITAL, "index": "saidi"}), "an index the app knows"),
        (goal({**HOSPITAL, "index": ["lole"]}), "an index the app knows"),
        (goal({**HOSPITAL, "subject": "pump"}), "a subject the app knows"),
        (goal({**HOSPITAL, "subject": {}}), "a subject the app knows"),
        (goal({**SHARE, "product": 3}), "product must be a text"),
        (goal({**SHARE, "product": "x" * 201}), "product must be a text"),
        (goal({**SHARE, "product": "\ud800"}), "product must be a text"),
        (goal({**SHARE, "product": " "}), "product must be a text"),
        (goal({**HOSPITAL, "source": {"kind": "user", "text": "\udfff"}}), "a target's source"),
        (goal({**HOSPITAL, "subject": "product", "product": "h2"}), "no meaning for product"),
        (goal({"index": "outage_frequency", "subject": "all_load", "limit": 1}), "no simulation can judge"),
        (goal({**HOURS, "limit": 3.0}), "target_lole_h"),
        (goal({**CO2, "limit": 3.0}), "co2_limit_t_per_yr"),
        (goal({"index": "lole", "subject": "heat"}), "needs a limit"),
        (goal({**HOSPITAL, "limit": -1}), "at least 0"),
        (goal({**HOSPITAL, "limit": float("nan")}), "finite number"),
        (goal({**HOSPITAL, "limit": True}), "finite number"),
        (goal({**HOSPITAL, "limit": "3"}), "finite number"),
        (goal({**SHARE, "limit": 99}), "at most 1"),
        (goal({**SHARE, "share_of": "budget"}), "a share of"),
        (goal({**SHARE, "share_of": "no_failures", "limit": 99}), "0.99 is 99 %"),
        (goal({**HOSPITAL, "limit": 8761}), "a year has 8,760 h"),
        (goal({**HOSPITAL, "unit": "h/yr"}), "is in h/yr, so it says no unit"),
        (goal(MISSED), "needs the unit of its limit"),
        (goal({**MISSED, "unit": 3}), "unit must be a text"),
        (goal({**SHARE, "make_up_days": -1}), "make-up period"),
        (goal({**HOSPITAL, "make_up_days": 1}), "only a product"),
        (goal({**HOSPITAL, "make_up_confirmed": True}), "only a product"),
        (goal({**SHARE, "make_up_confirmed": "yes"}), "make_up_confirmed"),
        (goal({**SHARE, "make_up_source": {"kind": "user", "text": "x"}}), "needs the days"),
        (goal({**SHARE, "make_up_days": 1, "make_up_source": "me"}), "a target's source"),
        (goal({**HOSPITAL, "off": 1}), "off is true or false"),
        (goal({**HOSPITAL, "confirmed": "yes"}), "confirmed is true or false"),
        (goal({**HOSPITAL, "chosen": "yes"}), "chosen is true or false"),
        (goal({**SHARE, "chosen": True}), "only a target on the critical load"),
        (goal({**HOSPITAL, "duration": "weekly"}), "duration"),
        (goal({**HOSPITAL, "source": ["kind", "text"]}), "a target's source"),
        (goal({**HOSPITAL, "source": {"kind": "user", "text": "x", "by": "me"}}), "a target's source"),
        (goal({**HOSPITAL, "source": {"kind": "user", "text": 3}}), "a target's source"),
        (goal({**HOSPITAL, "source": {"kind": "guess", "text": "x"}}), "a target's source"),
        (goal({**HOSPITAL, "source": {"kind": "user", "text": " "}}), "a target's source"),
        (goal({**HOSPITAL, "source": {"kind": "user", "text": "x" * 201}}), "a target's source"),
        (goal(HOSPITAL, {**HOSPITAL, "limit": 2.0}), "in the goal once"),
    ],
)  # fmt: skip
def test_a_wrong_goal_is_refused_with_the_reason(raw, why):
    with pytest.raises(G.GoalError, match=why):
        G.validate(raw)
    assert not G.valid(raw)


def test_the_largest_goal_is_accepted():
    said = {"kind": "user", "text": "x" * 200}
    every = {**SHARE, "duration": "long", "source": said, "make_up_days": 7.0, "make_up_source": said, "make_up_confirmed": True, "confirmed": True, "off": True}  # fmt: skip
    assert set(every) == G._KEYS - {"chosen"} - {"unit"}
    many = [{**SHARE, "product": f"p{i}"} for i in range(49)]
    assert G.validate(goal(every, *many))["targets"] == [every, *many]


def test_what_says_nothing_is_not_stored():
    more = {
        **HOSPITAL,
        "off": False,
        "confirmed": False,
        "make_up_confirmed": False,
        "chosen": False,
        "duration": "any",
    }
    assert G.validate(goal(more)) == G.validate(goal(HOSPITAL))


# ── how it is read ───────────────────────────────────────────────────────────


def test_several_targets_become_one_goal_each_with_its_own_source():
    own = {**SHARE, "limit": 0.95, "make_up_days": 7.0}
    got = read(goal(HOURS, HOSPITAL, own, CO2), target_lole_h=2.0, co2_limit_t_per_yr=0)
    assert limits(got) == [
        ("lole", "all_load", 2.0, "h/yr"),
        ("lole", "critical_load", 1.0, "h/yr"),
        ("share_delivered", "product", 0.95, "share"),
        ("co2", "site", 0, "t/yr"),
    ]
    assert got.minimise == C.CAPEX and got.products == (H2,)
    product = got.targets[2]
    assert (product.make_up.days, product.rule, product.share_of) == (7.0, ">=", "contract")  # fmt: skip
    assert {t.source for t in got.targets} == {G.BY_USER} == {product.make_up.source}


def test_the_default_make_up_period_is_marked_assumed():
    assert read(goal(SHARE)).targets[0].make_up == C.MakeUp()
    said = {"kind": "library", "text": "a contract"}
    stated = read(goal({**SHARE, "source": said})).targets[0]
    assert stated.source == C.Source("library", "a contract")


@pytest.mark.parametrize(
    ("raw", "unit"),
    [
        (
            {
                "index": "not_delivered",
                "subject": "product",
                "product": "h2",
                "unit": "t/yr",
            },
            "t/yr",
        ),
        ({"index": "not_delivered", "subject": "export", "unit": "MWh/yr"}, "MWh/yr"),
        ({"index": "eens", "subject": "heat"}, "MWh/yr"),
    ],
)
def test_a_yearly_amount_has_the_unit_of_its_subject(raw, unit):
    assert read(goal({**raw, "limit": 5.0})).targets[0].unit == unit


def test_a_limit_in_another_unit_than_the_contract_has_now_is_refused():
    with pytest.raises(G.GoalError, match="set in kg/yr and is counted in t/yr now"):
        read(goal({**MISSED, "unit": "kg/yr"}))


def test_the_largest_values_that_mean_something_are_accepted():
    twice = {**SHARE, "share_of": "no_failures", "limit": 2.0}
    assert G.validate(goal(twice, {**HOSPITAL, "limit": 8760}))["targets"][0] == twice


def test_two_limits_of_different_durations_stand_side_by_side():
    long = {**HOSPITAL, "duration": "long"}
    assert [t.duration for t in read(goal(HOSPITAL, long)).targets] == ["any", "long"]


def test_a_stored_list_is_the_whole_goal():
    """A limit set elsewhere that is not in the list is not wanted, and no proposal is added."""
    assert limits(read(goal(HOSPITAL), target_lole_h=2.0, co2_limit_t_per_yr=5.0)) == [
        ("lole", "critical_load", 1.0, "h/yr")
    ]
    assert read(goal()).targets == ()


@pytest.mark.parametrize(
    ("stored", "why"),
    [
        (HOSPITAL, "this site has no critical load"),
        (SHARE, "this site has no product"),
        ({"index": "share_delivered", "subject": "export", "share_of": "no_failures", "limit": 0.97}, "this site has no export to the grid"),
    ],
)  # fmt: skip
def test_a_target_without_meaning_for_the_site_is_refused(stored, why):
    with pytest.raises(G.GoalError, match=why):
        read(goal(stored), LOAD_ONLY)


def test_a_product_the_site_does_not_make_is_refused_by_name():
    with pytest.raises(G.GoalError, match="no product “nh3”"):
        read(goal({**SHARE, "product": "nh3"}))


def test_a_limit_that_counts_but_has_no_value_is_refused():
    with pytest.raises(G.GoalError, match="CO2 limit is part of the goal but has no value"):  # fmt: skip
        read(goal(CO2))
    with pytest.raises(G.GoalError, match="allowed shortfall is part of the goal"):
        read(goal(HOURS))


def test_the_make_up_days_have_a_source_of_their_own():
    said = {"kind": "assumed", "text": "template value"}
    t = read(goal({**SHARE, "source": said, "make_up_days": 7.0})).targets[0]
    assert (t.source, t.make_up.source) == (ASSUMED, G.BY_USER)
    t = read(goal({**SHARE, "make_up_days": 7.0, "make_up_source": said})).targets[0]
    assert (t.source, t.make_up.source) == (G.BY_USER, ASSUMED)


def test_a_confirmed_value_stays_assumed_and_says_so():
    said = {"kind": "assumed", "text": "template value"}
    hospital = {**HOSPITAL, "source": said, "confirmed": True}
    got = read(goal({**HOURS, "confirmed": True}, hospital), site_archetype="off_grid")
    assert [t.source for t in got.targets] == [
        C.Source("assumed", "site type default, confirmed"),
        C.Source("assumed", "template value, confirmed"),
    ]
    own = read(goal({**HOURS, "confirmed": True}), target_lole_h=2.0)
    assert own.targets[0].source == G.BY_USER


@pytest.mark.parametrize(("field", "name"), [("co2_limit_t_per_yr", "CO2 limit"), ("target_lole_h", "allowed shortfall")])  # fmt: skip
def test_a_setting_too_large_for_a_goal_is_named_and_blocks_only_where_it_counts(field, name):  # fmt: skip
    entry = CO2 if name == "CO2 limit" else HOURS
    with pytest.raises(G.GoalError, match=f"the {name}: .* finite number"):
        read(goal(entry), **{field: 1e16})
    assert everything(goal(HOSPITAL), **{field: 1e16}).left_out == (
        (name, "it is not in the goal"),
    )


@pytest.mark.parametrize("index", ["lole", "eens"])
def test_a_stricter_proposal_that_does_not_count_is_named(index):
    unit = C.INDICES[index].unit
    care = C.Target(index, C.CRITICAL_LOAD, C.AT_MOST, 1.0, unit, ASSUMED)
    offer = G.Offer(LOAD_ONLY.subjects | {C.CRITICAL_LOAD}, (), (care,))
    own = {"index": index, "subject": C.ALL_LOAD}
    if index == "lole":
        for stored in (None, goal(own, {**HOSPITAL, "source": {"kind": "assumed", "text": "x"}})):  # fmt: skip
            got = everything(stored, offer, target_lole_h=3.0)
            assert [t.subject for t in got.goal.targets] == [C.ALL_LOAD]
            assert got.left_out == (("expected shortfall of the critical load", G.STRICTER),)  # fmt: skip
        assert everything(None, offer, target_lole_h=0.5).left_out == ()
    else:
        proposed = {"index": index, "subject": C.CRITICAL_LOAD, "limit": 1.0, "source": {"kind": "assumed", "text": "x"}}  # fmt: skip
        ((name, why),) = everything(goal({**own, "limit": 3.0}, proposed), offer).left_out  # fmt: skip
        assert name.endswith(" of the critical load") and why == G.STRICTER


def test_every_index_on_both_loads_has_a_name_for_the_critical_one():
    both = {C.ALL_LOAD, C.CRITICAL_LOAD}
    assert set(G._OF_CRITICAL) == {i for i, k in C.INDICES.items() if both <= set(k.subjects)}  # fmt: skip


def test_a_target_that_is_off_keeps_its_value_and_does_not_count():
    off = {**SHARE, "product": "nh3", "off": True}
    assert G.validate(goal(off))["targets"] == [off]
    got = read(goal(HOSPITAL, off, {**CO2, "off": True}))
    assert limits(got) == [("lole", "critical_load", 1.0, "h/yr")]


def test_a_limit_the_user_set_that_does_not_count_is_named():
    both = dict(target_lole_h=2.0, co2_limit_t_per_yr=0)
    assert everything(goal(HOURS, CO2), **both).left_out == ()
    hours, co2 = "allowed shortfall", "CO2 limit"
    absent, off = "it is not in the goal", "it is switched off in the goal"
    assert everything(goal(CO2), **both).left_out == ((hours, absent),)
    assert everything(goal(), **both).left_out == ((hours, absent), (co2, absent))
    switched = goal(HOURS, {**CO2, "off": True})
    assert everything(switched, **both).left_out == ((co2, off),)
    assert everything(None, **both).left_out == ()
    no_load = G.Offer(frozenset({C.EXPORT, C.WHOLE_SITE}))
    assert everything(None, no_load, **both).left_out == ((hours, "this site has no load"),)  # fmt: skip
    # The switch of another target says nothing of this one.
    other = goal(HOURS, {**HOSPITAL, "off": True})
    assert everything(other, **both).left_out == ((co2, absent),)
    # A default nobody typed is no limit of the user.
    assert everything(goal(), site_archetype="off_grid").left_out == ()


# ── without a stored goal ────────────────────────────────────────────────────


def test_without_a_stored_goal_the_settings_hold_and_the_proposals_stand_beside_them():
    got = read(target_lole_h=2.0)
    assert limits(got) == [("lole", "all_load", 2.0, "h/yr"), ("share_delivered", "product", 0.99, "share")]  # fmt: skip
    assert [t.source.kind for t in got.targets] == ["user", "assumed"]
    assert limits(read(co2_limit_t_per_yr=0))[0] == ("co2", "site", 0, "t/yr")
    both = read(offer=LOAD_ONLY, co2_limit_t_per_yr=0, site_archetype="off_grid")
    assert [t.index for t in both.targets] == ["lole", "co2"]


def test_a_proposal_never_takes_the_place_of_a_limit_the_project_has():
    three = C.Target("lole", C.ALL_LOAD, C.AT_MOST, 3.0, "h/yr", ASSUMED)
    offer = dataclasses.replace(EVERY, proposed=(three,))
    assert limits(read(offer=offer, target_lole_h=8.0)) == [("lole", "all_load", 8.0, "h/yr")]  # fmt: skip
    assert limits(read(offer=offer)) == [("lole", "all_load", 3.0, "h/yr")]


def test_a_proposal_for_a_product_the_site_does_not_make_is_refused():
    with pytest.raises(G.GoalError, match="h2 is not a product"):
        read(offer=dataclasses.replace(EVERY, products=()))


def test_only_a_choice_of_what_is_minimised_keeps_the_proposed_goal():
    got = read({"minimise": "lifetime_cost"}, site_archetype="off_grid")
    assert got.minimise == C.LIFETIME_COST
    assert limits(got) == [("lole", "all_load", 3.0, "h/yr"), ("share_delivered", "product", 0.99, "share")]  # fmt: skip


def test_a_template_value_is_assumed():
    template = {"pack_overrides": {"target_lole_h": 4.0}}
    (t,) = read(offer=LOAD_ONLY, template=template).targets
    assert (t.limit, t.source) == (4.0, ASSUMED)


def test_a_limit_on_load_does_not_reach_a_site_without_load():
    offer = G.Offer(frozenset({C.EXPORT, C.WHOLE_SITE}))
    assert read(offer=offer, target_lole_h=3.0).targets == ()


@pytest.mark.parametrize(
    ("template", "hours"),
    [
        ("eh_datacenter", 3.0),
        ("eh_datacenter_staged", 3.0),
        ("eh_microgrid", 3.0),
        ("eh_microgrid_staged", 3.0),
        ("eh_concentrator_staged", 3.0),
        # Their proposed goal is a share of a product or of the export, which the site's facts bring.
        ("eh_ipp_hybrid", None),
        ("eh_h2_hub", None),
        ("eh_h2_hub_staged", None),
        ("eh_ammonia_staged", None),
    ],
)
def test_the_hours_every_template_starts_with(template, hours):
    marker = json.loads((TEMPLATES / template / "eh_template.json").read_text("utf-8"))
    got = read(offer=LOAD_ONLY, template=marker)
    assert [t.limit for t in got.targets] == ([] if hours is None else [hours])
    assert all(t.source.kind == C.ASSUMED for t in got.targets)


# ── in the solver settings ───────────────────────────────────────────────────


def test_a_project_saved_before_the_field_opens_with_its_goal_unchanged():
    old = {k: v for k, v in dataclasses.asdict(SolverConfig(target_lole_h=2.5)).items() if k != G.FIELD}  # fmt: skip
    config = _solver_config_from_dict(old)
    assert config == SolverConfig(target_lole_h=2.5)
    assert config.design_goal is None and _dropped_goal(old) == []
    assert limits(read(offer=LOAD_ONLY, **old)) == [("lole", "all_load", 2.5, "h/yr")]


def test_a_stored_goal_survives_a_save_and_a_load_and_a_damaged_one_is_named():
    stored = G.validate(goal(HOURS, SHARE))
    raw = json.loads(json.dumps(dataclasses.asdict(SolverConfig(design_goal=stored))))
    assert _solver_config_from_dict(raw).design_goal == stored
    raw[G.FIELD] = {"targets": [{"index": "lole"}]}
    assert _solver_config_from_dict(raw).design_goal is None
    assert _dropped_goal(raw) == [{"field": G.FIELD, "value": raw[G.FIELD]}]
    # What JSON cannot carry is sent as text, or the project could not be opened.
    raw[G.FIELD] = goal({**HOSPITAL, "limit": float("nan")})
    assert _dropped_goal(raw) == [{"field": G.FIELD, "value": str(raw[G.FIELD])}]
    # Half a character: no answer could carry it, so the project could not be opened.
    raw = {G.FIELD: {"minimise": "\ud800"}}
    assert _dropped_goal(raw) == [
        {"field": G.FIELD, "value": "{'minimise': '\\ud800'}"}
    ]


def test_the_goal_moves_no_solve_and_puts_a_stored_design_out_of_date():
    plain, own = SolverConfig(), SolverConfig(design_goal=G.validate(goal(SHARE)))
    assert reliability_goal.goal_free_config(own) == reliability_goal.goal_free_config(plain)  # fmt: skip
    assert inputs.settings(own) == {G.FIELD: own.design_goal} != inputs.settings(plain)


def test_the_goal_is_set_kept_and_cleared_over_the_settings_route(client, install_network):  # fmt: skip
    install_network(_network())
    stored = _put(client, **{G.FIELD: goal(HOURS, SHARE)})[G.FIELD]
    assert stored == G.validate(goal(HOURS, SHARE))
    assert _put(client, voll=555.0)[G.FIELD] == stored
    r = client.put(CONFIG_URL, json={G.FIELD: goal({**HOURS, "limit": 3.0})})
    assert r.status_code == 422 and "target_lole_h" in r.text
    assert client.get(CONFIG_URL).json()[G.FIELD] == stored
    assert _put(client, **{G.FIELD: None})[G.FIELD] is None
