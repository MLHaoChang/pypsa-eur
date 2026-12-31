# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-07: the reliability diagram counts a branch at what it can carry in every hour, and
leaves out what is switched off or open. The hours are checked against every state of the
supply, added up here without the engine's own k-of-n."""

import itertools
import math

import pandas as pd
import pytest
from project_templates import eh_templates as T

from services.adequacy import fmea_sweep_runner as F
from services.adequacy import ram_exchange as X
from services.adequacy import rbd

GENSETS = ("genset_1", "genset_2", "genset_3", "genset_4")
IMPORT = "grid_import"


def site(cooling=False):
    """The data centre; without ``cooling`` only the servers are critical. The site
    transformer is out 0.5 % of the year, as when the finding's hours were worked out
    (48.28 as shipped; 48.25 now); the template has published data for it since."""
    n = T.build_eh_datacenter()
    # No library step-up transformer, so the enumeration needs no extra part.
    n.buses.at["dc_mv", "v_nom"] = 0.9
    n.links.at["site_transformer", "outage_rate_value"] = 0.005
    if not cooling:
        n.loads["eh_critical"] = False
    return n


def hours(m) -> float:
    return (1 - rbd.availability(m.root)) * 8760


def names(m) -> set:
    return {c.name for c in rbd.components(m.root)}


def notes(m) -> dict:
    return {r["name"]: r["note"] for r in m.not_credited}


def by_every_state(import_there=True, gensets=GENSETS) -> float:
    """Hours a year in which the import and the gensets behind one gas line do not reach
    the load, over every state of them. The parts in series are those of a site that
    never had the assets left out."""
    q = {c.name: c.q for c in rbd.components(rbd.template_rbd(site()).root)}
    gas = next(x for x in q if x.startswith("Gas supply line"))
    bare = site()
    bare.remove("Generator", [g for g in GENSETS if g not in gensets])
    if not import_there:
        bare.remove("Link", IMPORT)
    m = rbd.template_rbd(bare)
    rest = math.prod(rbd.availability(b) for b in m.root.children[1:])
    parts = ["grid_supply", IMPORT, gas, *gensets]
    up = 0.0
    for state in itertools.product((0, 1), repeat=len(parts)):
        s = dict(zip(parts, state))
        mw = 39.8 * import_there * s["grid_supply"] * s[IMPORT]
        mw += sum(10.0 * s[g] * s[gas] for g in gensets)
        if mw >= m.assumptions["source_demand_mw"] - 1e-6:
            up += math.prod(1 - q[x] if s[x] else q[x] for x in parts)
    return (1 - up * rest) * 8760


def off(n, comp, *which):
    getattr(n, comp).loc[list(which), "active"] = False


def limit(n, low, name=IMPORT, attr="p_max_pu", comp="links", first=1.0):
    """``low`` in every hour but the first ten."""
    pu = [first] * 10 + [low] * (len(n.snapshots) - 10)
    getattr(n, f"{comp}_t")[attr][name] = pu


# ── the hours ─────────────────────────────────────────────────────────────


def open_import(n):
    n.links.loc[IMPORT, "p_max_pu"] = 0.0


@pytest.mark.parametrize(
    ("change", "import_there", "gensets", "expected"),
    [
        (lambda n: None, True, GENSETS, 48.28),
        (lambda n: off(n, "links", IMPORT), False, GENSETS, 1045.8),
        (open_import, False, GENSETS, 1045.8),
        (lambda n: limit(n, 0.0), False, GENSETS, 1045.8),
        # About 1.8 h less than the finding: without a genset nothing can fail to trip.
        (lambda n: off(n, "generators", *GENSETS), True, (), 61.95),
    ],
    ids=["shipped", "import-off", "import-open", "some-hours-0", "gensets-off"],
)
def test_the_hours_agree_with_every_state(change, import_there, gensets, expected):
    want = by_every_state(import_there, gensets)
    assert want == pytest.approx(expected, abs=0.06)
    n = site()
    change(n)
    assert hours(rbd.template_rbd(n, period="ALL")) == pytest.approx(want, rel=1e-9)


def test_an_import_at_half_in_some_hours_reads_as_one_of_half_the_size():
    n, half = site(), site()
    limit(n, 0.5)
    half.links.loc[IMPORT, "p_nom"] *= 0.5
    got = hours(rbd.template_rbd(n, period="ALL"))
    assert got == pytest.approx(hours(rbd.template_rbd(half, period="ALL")), rel=1e-12)
    assert got > hours(rbd.template_rbd(site(), period="ALL"))


def test_with_the_cooling_neither_supply_is_enough_alone():
    for change in (
        lambda n: off(n, "links", IMPORT),
        lambda n: off(n, "generators", *GENSETS),
        lambda n: limit(n, 0.0),
    ):
        n = site(cooling=True)
        change(n)
        assert hours(rbd.template_rbd(n, period="ALL")) == pytest.approx(8760)


def test_a_feeder_counts_at_its_lowest_hour():
    n = site()
    m = rbd.template_rbd(n, period="ALL")
    (full,) = m.root.children[1].children
    limit(n, 0.75, full.name)
    m = rbd.template_rbd(n, period="ALL")
    (feeder,) = m.root.children[1].children
    assert feeder.capacity_mw == pytest.approx(0.75 * full.capacity_mw)
    assert (
        feeder.note
        == f"limited to {0.75 * full.capacity_mw:g} MW in some hours: counted at that"
    )


@pytest.mark.parametrize("comp", ["lines", "transformers"])
def test_a_line_or_transformer_counts_at_its_lowest_s_max_pu(comp):
    n = site()
    (old,) = n.links.index[n.links.bus1 == "it_bus"]
    n.remove("Link", old)
    cls = {"lines": "Line", "transformers": "Transformer"}[comp]
    n.add(cls, "feeder", bus0="dc_mv", bus1="it_bus", s_nom=100.0, x=0.1, s_max_pu=0.7)
    getattr(n, comp).loc["feeder", ["outage_rate_value", "mttr_hours"]] = (0.01, 10.0)
    m = rbd.template_rbd(n, period="ALL")
    (feeder,) = m.root.children[1].children
    assert (feeder.capacity_mw, feeder.note) == (
        pytest.approx(70.0),
        "limited to 70 MW: counted at that",
    )
    limit(n, 0.0, "feeder", "s_max_pu", comp)
    with pytest.raises(rbd.NoDiagram, match="no rated branch feeds"):
        rbd.template_rbd(n, period="ALL")


# ── what is left out, and why ─────────────────────────────────────────────


def test_each_asset_left_out_says_why():
    n = site()
    n.add("Generator", "spare", bus="dc_mv", p_nom=5.0, active=False)
    n.storage_units.loc["ups_battery", "active"] = False
    n.add("Link", "second_feeder", bus0="dc_mv", bus1="it_bus", p_nom=9.0, active=False)
    n.links.loc[IMPORT, "p_max_pu"] = 0.0
    m = rbd.template_rbd(n, period="ALL")
    got = notes(m)
    assert got["spare"] == got["ups_battery"] == got["second_feeder"] == "switched off"
    assert got[IMPORT] == "open: its availability is 0 in every hour"
    assert got["grid_supply"] == "its connection “grid_import” is left out"
    assert not {"spare", "second_feeder", IMPORT, "grid_supply"} & names(m)
    limit(n, 0.0)
    m = rbd.template_rbd(n, period="ALL")
    assert (
        notes(m)[IMPORT]
        == "its availability is 0 in some hours, so it doesn't count here"
    )
    off(n, "links", IMPORT)
    assert notes(rbd.template_rbd(n, period="ALL"))[IMPORT] == "switched off"


def test_an_asset_off_elsewhere_is_not_listed():
    n = site()
    n.add("Bus", "far", v_nom=20.0)
    n.add("Generator", "far_unit", bus="far", p_nom=5.0, active=False)
    n.add("Link", "far_link", bus0="grid", bus1="far", p_nom=5.0, active=False)
    assert not {"far_unit", "far_link"} & set(notes(rbd.template_rbd(n, period="ALL")))


def test_a_limited_import_says_how_much_counts():
    n = site()
    limit(n, 0.5)
    m = rbd.template_rbd(n, period="ALL")
    (link,) = [c for c in rbd.components(m.root) if c.name == IMPORT]
    assert link.note == "limited to 19.9 MW in some hours: counted at that"
    assert link.capacity_mw == pytest.approx(19.9)


def test_a_branch_without_outage_data_only_says_that():
    n = site()
    limit(n, 0.5)
    n.links.loc[IMPORT, ["outage_rate_value", "mttr_hours"]] = float("nan")
    n.links.loc[IMPORT, "carrier"] = "no_such_carrier"
    m = rbd.template_rbd(n, period="ALL")
    (link,) = [c for c in rbd.components(m.root) if c.name == IMPORT]
    assert link.note == "assumed failed: no outage data (fails closed)"


def test_nothing_left_to_supply_the_site_names_what_to_check():
    n = site()
    off(n, "generators", *GENSETS)
    limit(n, 0.0)
    with pytest.raises(rbd.NoDiagram) as exc:
        rbd.template_rbd(n, period="ALL")
    assert exc.value.plain == (
        "Nothing supplies “dc_mv”, the bus that feeds the critical bus. "
        "Left out: “genset_1”, “genset_2”, “genset_3”, “genset_4” and “grid_import”. "
        "Check whether they are switched on, and their availability."
    )


# ── the catalogue the group and window editors name members from ──────────


def test_the_catalogue_keeps_what_is_off_or_open():
    n = site()
    off(n, "generators", "genset_1")
    n.links.loc[IMPORT, "p_max_pu"] = 0.0
    assert {"genset_1", IMPORT, "grid_supply"} <= names(rbd.template_rbd(n))


# ── the failure table ─────────────────────────────────────────────────────


def table(n, groups=()):
    return F.build_fmeca_payload(n, None, sweep_record=None, groups=groups)


@pytest.mark.parametrize(
    "change",
    [lambda n: off(n, "links", IMPORT), lambda n: limit(n, 0.0)],
    ids=["off", "limited"],
)
def test_the_failure_table_reads_the_same_diagram(change):
    n = site()
    before = table(n)
    assert IMPORT in {r["name"] for r in before["rows"]}
    change(n)
    after = table(n)
    assert {IMPORT, "grid_supply"}.isdisjoint(r["name"] for r in after["rows"])
    assert (1 - after["system_availability"]) * 8760 == pytest.approx(
        by_every_state(False), rel=1e-9
    )
    assert IMPORT in {r["name"] for r in after["not_credited"]}


def test_a_group_on_a_unit_that_is_off_shrinks_and_never_stops_the_table():
    from services.adequacy.common_cause import CommonCauseGroup

    group = CommonCauseGroup("engines", "gas_supply", GENSETS[:2], 0.1)
    n = site()
    off(n, "generators", "genset_1")
    alone = table(n)
    assert table(n, (group,))["system_availability"] == alone["system_availability"]


def test_a_staged_site_leaves_a_switched_off_import_out_of_every_period():
    n = T.build_eh_datacenter_staged()
    off(n, "links", IMPORT)
    got = table(n)
    for stage in got["stages"]:
        assert IMPORT not in {r["name"] for r in stage["rows"]}, stage["stage"]
        assert {"name": IMPORT, "note": "switched off"}.items() <= {
            **next(r for r in stage["not_credited"] if r["name"] == IMPORT)
        }.items()
    assert IMPORT not in {r["name"] for r in got["rows"]}


@pytest.mark.parametrize("lifetime, listed", [(25.0, True), (0.5, False)])
def test_a_switched_off_import_without_a_build_year_is_named_while_it_would_be_there(
    lifetime, listed
):
    n = T.build_eh_datacenter_staged()
    off(n, "links", IMPORT)
    n.links.loc[IMPORT, ["build_year", "lifetime"]] = [0, lifetime]
    last = table(n)["stages"][-1]
    named = {r["name"] for r in last["not_credited"]}
    assert (IMPORT in named) is listed


def test_a_period_reads_its_own_hours():
    n = T.build_eh_datacenter_staged()
    pu = n.links_t.p_max_pu
    pu[IMPORT] = 1.0
    pu.loc[2030, IMPORT] = 0.5
    full = {p: m for p, m in rbd.period_rbds(T.build_eh_datacenter_staged()).items()}
    got = rbd.period_rbds(n)

    def mw(m):
        return next(c.capacity_mw for c in rbd.components(m.root) if c.name == IMPORT)

    assert mw(got[2027]) == mw(full[2027])
    assert mw(got[2030]) < mw(full[2030])
    assert mw(got[2035]) == mw(full[2035])


# ── the firm floor keeps the size that can be lost ────────────────────────


def exchange(n, target=0.9):
    return X.constraints_out_by_period(n, rbd.period_rbds(n), target, "r1")


@pytest.mark.parametrize("low", [0.0, 0.5])
def test_the_cover_keeps_an_import_that_is_there_in_some_hours(low):
    n = site()
    limit(n, low)
    ex = exchange(n)
    assert ex["floor"]["k"] == 1
    assert ex["floor"]["cover_mw"] == pytest.approx(39.8)
    assert ex["floor"] == exchange(site())["floor"]
    assert ex["derates"] == exchange(site())["derates"]
    # The availability itself is the lowest hour's.
    assert ex["check"]["availability"] < exchange(site())["check"]["availability"]


def import_mw(model):
    (link,) = [c for c in rbd.components(model.root) if c.name == IMPORT]
    return link.capacity_mw


def schedule(n, first, rest=None):
    """Energized MW: ``first`` for half the hours, ``rest`` after."""
    half = len(n.snapshots) // 2
    mw = [first] * half + [first if rest is None else rest] * (len(n.snapshots) - half)
    n.links_t["eh_energization_mw"] = pd.DataFrame({IMPORT: mw}, index=n.snapshots)


NO_VALUE = float("nan")


@pytest.mark.parametrize(
    ("mw", "cover"),
    [
        ((10.0, 40.0), 39.8),
        ((0.0, 40.0), 39.8),
        ((10.0, 20.0), 19.9),
        ((10.0, 10.0), 10.0),
        # An hour without a value is not capped.
        ((10.0, NO_VALUE), 39.8),
        ((NO_VALUE, NO_VALUE), 39.8),
        # More than the import's own size holds nothing.
        ((10.0, 90.0), 39.8),
    ],
)
def test_a_schedule_and_a_limit_give_the_same_cover(mw, cover):
    limited, scheduled = site(), site()
    for n in (limited, scheduled):
        n.links.loc[IMPORT, "p_nom"] = 40.0
    half = len(limited.snapshots) // 2
    share = [1.0 if x != x else min(x / 40.0, 1.0) for x in mw]
    limited.links_t.p_max_pu[IMPORT] = [share[0]] * half + [share[1]] * half
    schedule(scheduled, *mw)
    got = exchange(scheduled)
    assert got["floor"]["cover_mw"] == pytest.approx(cover)
    assert got["floor"]["cover_mw"] == exchange(limited)["floor"]["cover_mw"]
    assert got["derates"] == pytest.approx(exchange(limited)["derates"])
    assert got["check"]["availability"] == pytest.approx(
        exchange(limited)["check"]["availability"]
    )


def test_the_cover_reads_schedule_and_limit_hour_by_hour():
    """The limit is low while the schedule is high: 15 MW is the most in any hour."""
    n = site()
    n.links.loc[IMPORT, "p_nom"] = 40.0
    half = len(n.snapshots) // 2
    n.links_t.p_max_pu[IMPORT] = [1.0] * half + [0.375] * half
    schedule(n, 12.0, 40.0)
    m = rbd.template_rbd(n, period="ALL")

    assert import_mw(m) == pytest.approx(12.0 * 0.995)
    assert import_mw(m.rated) == pytest.approx(15.0 * 0.995)


def test_a_period_without_a_schedule_value_is_not_capped_in_it():
    n = T.build_eh_datacenter_staged()
    year = n.snapshots.get_level_values(0)
    n.links_t["eh_energization_mw"] = pd.DataFrame(
        {IMPORT: [5.0 if y == 2030 else NO_VALUE for y in year]}, index=n.snapshots
    )
    got = {p: import_mw(m) for p, m in rbd.period_rbds(n).items()}
    assert got[2030] == pytest.approx(5.0 * n.links.at[IMPORT, "efficiency"])
    n.links_t["eh_energization_mw"] = n.links_t["eh_energization_mw"].iloc[:, :0]
    free = {p: import_mw(m) for p, m in rbd.period_rbds(n).items()}
    assert (got[2027], got[2035]) == (free[2027], free[2035])


def test_a_steady_schedule_needs_no_second_diagram():
    n = site()
    schedule(n, 20.0)
    assert rbd.template_rbd(n, period="ALL").rated is None


def test_an_import_open_in_every_hour_leaves_the_cover():
    n = site()
    n.links.loc[IMPORT, "p_max_pu"] = 0.0
    ex = exchange(n, 0.95)
    assert ex["floor"]["cover_mw"] == pytest.approx(10.0)
    assert "grid_supply" not in ex["derates"]


def test_an_import_at_half_in_every_hour_covers_half():
    n = site()
    n.links.loc[IMPORT, "p_max_pu"] = 0.5
    ex = exchange(n)
    assert max(u["capacity_mw"] for u in ex["floor"]["units"]) == pytest.approx(19.9)


def test_without_a_limit_there_is_one_diagram():
    assert rbd.template_rbd(site(), period="ALL").rated is None


# ── other routes and shapes ───────────────────────────────────────────────


def test_the_sampled_states_agree():
    """Second route: the simulation's own sampled up and down states, without the import."""
    from services.adequacy import mc

    n = site()
    off(n, "links", IMPORT)
    m = rbd.template_rbd(n, period="ALL")
    parts = {c.name: c for c in rbd.components(m.root)}
    gas = next(x for x in parts if x.startswith("Gas supply line"))
    up = mc.sample_unit_states([parts[x] for x in (gas, *GENSETS)], 8760, 400, 1)
    enough = (
        10.0 * (up[1:] & up[0]).sum(axis=0) >= m.assumptions["source_demand_mw"]
    ).mean()
    rest = math.prod(rbd.availability(b) for b in m.root.children[1:])
    assert (1 - enough * rest) * 8760 == pytest.approx(hours(m), rel=0.03)


def test_a_unit_behind_a_limited_step_up():
    def build(low):
        n = site()
        n.add("Bus", "unit_bus", v_nom=0.4)
        n.add(
            "Generator",
            "unit",
            bus="unit_bus",
            carrier="gas",
            p_nom=8.0,
            outage_rate_value=0.02,
            mttr_hours=20.0,
        )
        n.add(
            "Transformer",
            "step_up",
            bus0="unit_bus",
            bus1="dc_mv",
            s_nom=10.0,
            x=0.1,
            outage_rate_value=0.01,
            mttr_hours=20.0,
        )
        limit(n, low, "step_up", "s_max_pu", "transformers")
        return n

    m = rbd.template_rbd(build(0.6), period="ALL")
    (branch,) = [c for c in rbd.components(m.root) if c.name == "step_up"]
    assert (branch.capacity_mw, branch.note) == (
        pytest.approx(6.0),
        "limited to 6 MW in some hours: counted at that",
    )
    closed = rbd.template_rbd(build(0.0), period="ALL")
    assert "unit" not in names(closed)
    assert notes(closed)["unit"] == "its connection “step_up” is left out"
    assert notes(closed)["step_up"].startswith("its availability is 0 in some hours")
    gone = build(1.0)
    off(gone, "transformers", "step_up")
    got = notes(rbd.template_rbd(gone, period="ALL"))
    assert (got["step_up"], got["unit"]) == (
        "switched off",
        "its connection “step_up” is left out",
    )
    gone = build(1.0)
    off(gone, "generators", "unit")
    assert notes(rbd.template_rbd(gone, period="ALL"))["unit"] == "switched off"
    for low in (0.6, 0.0):
        sizes = {
            u["name"]: u["capacity_mw"] for u in exchange(build(low))["floor"]["units"]
        }
        assert sizes["unit"] == pytest.approx(8.0)


def test_a_second_way_in_that_is_open_in_some_hours_still_refuses():
    """In the hours it is closed the site is fed from two buses, which the floor
    cannot be read from."""
    n = site()
    n.add(
        "Link",
        "other_way",
        bus0="grid",
        bus1="it_bus",
        p_nom=50.0,
        outage_rate_value=0.01,
        mttr_hours=10.0,
    )
    limit(n, 0.0, "other_way")
    with pytest.raises(rbd.NoDiagram, match="supports one source bus"):
        rbd.template_rbd(n, period="ALL")
    n.links_t.p_max_pu["other_way"] = 0.0
    assert notes(rbd.template_rbd(n, period="ALL"))["other_way"].startswith("open:")


# ── what the review found ─────────────────────────────────────────────────


@pytest.mark.parametrize("closed", ["off", "open"])
@pytest.mark.parametrize("to", ["it_bus", "dc_mv"])
def test_a_second_way_in_that_is_closed_does_not_stop_the_failure_table(to, closed):
    n = site()
    n.add(
        "Link",
        "second",
        bus0="grid",
        bus1=to,
        p_nom=50.0,
        eh_role="grid_import",
        outage_rate_value=0.01,
        mttr_hours=10.0,
    )
    n.links.loc["second", "active" if closed == "off" else "p_max_pu"] = 0
    n.links["active"] = n.links.active.astype(bool)
    got = table(n)
    assert (1 - got["system_availability"]) * 8760 == pytest.approx(
        by_every_state(), rel=1e-9
    )
    assert "second" not in {r["name"] for r in got["rows"]}
    # Its supply is counted behind the way that is there, and listed nowhere else.
    assert "grid_supply" not in {r["name"] for r in got["not_credited"]}


@pytest.mark.parametrize(
    ("pu", "energized", "mw"),
    [
        (0.5, 20.0, 20.0),
        (0.4, 20.0, 16.0),
        (0.5, 0.0, 0.0),
        (1.0, 20.0, 20.0),
        (1.0, 60.0, 40.0),
    ],
)
def test_a_schedule_and_a_limit_are_not_multiplied(pu, energized, mw):
    """The solve lets min(rating x limit, energized MW) through."""
    n = site()
    n.links.loc[IMPORT, ["p_nom", "p_max_pu"]] = (40.0, pu)
    n.links_t["eh_energization_mw"] = pd.DataFrame(
        {IMPORT: energized}, index=n.snapshots
    )
    m = rbd.template_rbd(n, period="ALL")
    if not mw:
        assert IMPORT not in names(m)
        assert rbd.has_limited_branch(n) is False
        return
    (link,) = [c for c in rbd.components(m.root) if c.name == IMPORT]
    assert link.capacity_mw == pytest.approx(mw * n.links.at[IMPORT, "efficiency"])
    assert bool(link.note) is (mw == 16.0)
    assert rbd.has_limited_branch(n) is (mw == 16.0)


def test_an_asset_that_is_off_in_another_period_only_is_not_listed():
    n = T.build_eh_datacenter_staged()
    for name, year, life in (
        ("later", 2035, 30),
        ("gone", 2010, 20),
        ("now", 2027, 30),
    ):
        n.add(
            "Generator",
            name,
            bus="dc_mv",
            p_nom=5.0,
            active=False,
            build_year=year,
            lifetime=life,
        )
    listed = {
        p: {"later", "gone", "now"} & set(notes(m))
        for p, m in rbd.period_rbds(n).items()
    }
    assert listed == {2027: {"gone", "now"}, 2030: {"now"}, 2035: {"later", "now"}}


def test_no_value_is_no_limit():
    blank = float("nan")
    want = hours(rbd.template_rbd(site(), period="ALL"))
    for change in (
        lambda n: n.links.loc.__setitem__((IMPORT, "p_max_pu"), blank),
        lambda n: limit(n, blank, first=blank),
    ):
        n = site()
        change(n)
        assert hours(rbd.template_rbd(n, period="ALL")) == want
        assert rbd.has_limited_branch(n) is False


def test_what_counts_as_a_limit():
    n = site()
    assert rbd.has_limited_branch(n) is False
    n.links.loc[IMPORT, "p_max_pu"] = 1.2  # more than its rating is another size too
    assert rbd.has_limited_branch(n) is True
    off(n, "links", IMPORT)
    assert rbd.has_limited_branch(n) is False
    n = site()
    n.add("Bus", "yard", v_nom=0.9)
    n.add("Line", "spur", bus0="dc_mv", bus1="yard", s_nom=5.0, x=0.1, s_max_pu=0.7)
    assert rbd.has_limited_branch(n) is False
    n.add("Generator", "yard_unit", bus="yard", p_nom=1.0)
    assert rbd.has_limited_branch(n) is True


def test_a_network_that_cannot_be_read_is_no_limit():
    n = site()
    n.links["p_max_pu"] = n.links.p_max_pu.astype(object)
    n.links.loc[IMPORT, "p_max_pu"] = "half"
    assert rbd.has_limited_branch(n) is False
    del n.links["p_max_pu"]
    assert rbd.has_limited_branch(n) is False


def test_a_group_is_checked_on_what_is_in_service_where_the_whole_table_has_no_diagram():
    from services.adequacy.common_cause import CommonCauseError, CommonCauseGroup

    n = site()
    n.add("Link", "second", bus0="grid", bus1="it_bus", p_nom=50.0, active=False)
    good = CommonCauseGroup("engines", "gas_supply", GENSETS[:2], 0.1)
    assert table(n, (good,))["system_availability"] != table(n)["system_availability"]
    bad = CommonCauseGroup("ways", "gas_supply", (GENSETS[0], "second"), 0.1)
    with pytest.raises(CommonCauseError, match="switched off"):
        table(n, (bad,))


def test_a_staged_table_without_a_whole_diagram_reads_its_periods():
    n = T.build_eh_datacenter_staged()
    n.add("Link", "second", bus0="grid", bus1="it_bus", p_nom=50.0, active=False)
    assert len(table(n)["stages"]) == 3


@pytest.mark.parametrize("ends", [("unit_bus", "dc_mv"), ("dc_mv", "unit_bus")])
def test_a_step_up_that_is_off_is_listed_whichever_way_it_was_drawn(ends):
    n = site()
    n.add("Bus", "unit_bus", v_nom=0.4)
    n.add("Generator", "unit", bus="unit_bus", carrier="gas", p_nom=8.0)
    n.add("Line", "cable", bus0=ends[0], bus1=ends[1], s_nom=10.0, x=0.1, active=False)
    # A Link carries one way: this one runs out of the source bus, so it is no way in.
    n.add("Link", "out", bus0="dc_mv", bus1="unit_bus", p_nom=1.0, active=False)
    got = notes(rbd.template_rbd(n, period="ALL"))
    assert (got["cable"], got["unit"]) == (
        "switched off",
        "its connection “cable” is left out",
    )
    assert "out" not in got


def test_a_feeder_that_is_off_is_listed_whichever_way_it_was_drawn():
    n = site()
    n.add("Line", "one", bus0="dc_mv", bus1="it_bus", s_nom=9.0, x=0.1, active=False)
    n.add("Line", "two", bus0="it_bus", bus1="dc_mv", s_nom=9.0, x=0.1, active=False)
    n.add("Link", "away", bus0="it_bus", bus1="dc_mv", p_nom=9.0, active=False)
    got = notes(rbd.template_rbd(n, period="ALL"))
    assert got["one"] == got["two"] == "switched off"
    assert "away" not in got


def test_a_step_up_without_a_size_has_no_rating_open_or_not():
    n = site()
    n.add("Bus", "unit_bus", v_nom=0.4)
    n.add("Generator", "unit", bus="unit_bus", carrier="gas", p_nom=8.0)
    n.add(
        "Line", "cable", bus0="unit_bus", bus1="dc_mv", s_nom=0.0, x=0.1, s_max_pu=0.0
    )
    got = notes(rbd.template_rbd(n, period="ALL"))
    assert got["unit"].startswith("its step-up branch “cable” has no rating")
    assert "cable" not in got


def test_a_staged_table_without_a_whole_diagram_refuses_what_it_cannot_check():
    """A saved group has nothing to be checked against, so the table names why."""
    from services.adequacy.common_cause import CommonCauseGroup
    from services.adequacy.ram_inputs import Window

    n = T.build_eh_datacenter_staged()
    n.add("Link", "second", bus0="grid", bus1="it_bus", p_nom=50.0, active=False)
    group = CommonCauseGroup("engines", "gas_supply", GENSETS[:2], 0.1)
    with pytest.raises(F.FmecaRefusal, match="one source bus"):
        table(n, (group,))
    window = Window(GENSETS[0], 100, 124)
    with pytest.raises(F.FmecaRefusal, match="one source bus"):
        F.build_fmeca_payload(n, None, sweep_record=None, windows=(window,))
    # No period has a diagram either: the whole table's reason stands.
    n.links.loc["second", "active"] = True
    with pytest.raises(F.FmecaRefusal, match="one source bus"):
        table(n)


def test_a_branch_from_the_critical_bus_to_itself_is_no_feeder():
    n = site()
    want = hours(rbd.template_rbd(n, period="ALL"))
    n.add("Line", "loop", bus0="it_bus", bus1="it_bus", s_nom=100.0, x=0.1)
    assert hours(rbd.template_rbd(n, period="ALL")) == want


def test_the_failure_table_refuses_a_site_with_nothing_in_service():
    n = site()
    off(n, "generators", *GENSETS)
    off(n, "links", IMPORT)
    with pytest.raises(F.FmecaRefusal) as exc:
        table(n)
    assert "Left out: “genset_1”" in exc.value.plain


def test_a_limit_shows_four_digits_as_the_capacity_column_does():
    n = site()
    n.links.loc[IMPORT, "p_nom"] = n.links.loc[IMPORT, "p_nom_opt"] = 33.3333 / 0.995
    limit(n, 0.5)
    m = rbd.template_rbd(n, period="ALL")
    (link,) = [c for c in rbd.components(m.root) if c.name == IMPORT]
    assert link.note == "limited to 16.67 MW in some hours: counted at that"


def test_a_project_without_a_stored_study_says_that_it_is_limited(
    monkeypatch, tmp_path
):
    """The Guided flow asks this probe, which compares no fingerprint, on every solved project."""
    import threading
    from types import SimpleNamespace

    from services import study_chain

    n = site()
    ctx = SimpleNamespace(
        network=n,
        write_epoch=SimpleNamespace(value=0),
        mutation_lock=threading.RLock(),
    )
    monkeypatch.setattr(study_chain, "_resident", lambda *a: ctx)
    assert study_chain.stored_probe(tmp_path, "p", "k").limited is False
    n.links.loc[IMPORT, "p_max_pu"] = 0.5
    assert study_chain.stored_probe(tmp_path, "p", "k").limited is True
