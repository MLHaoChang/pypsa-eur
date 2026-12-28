# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""E4-07: the reliability diagram counts a branch at what it can carry in every hour, and
leaves out what is switched off or open. The hours are checked against every state of the
supply, added up here without the engine's own k-of-n."""

import itertools
import math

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
    (48.28 as shipped); the template has published data for it since."""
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
    assert got["grid_supply"] == "its connection grid_import is left out"
    assert not {"spare", "second_feeder", IMPORT, "grid_supply"} & names(m)
    limit(n, 0.0)
    m = rbd.template_rbd(n, period="ALL")
    assert notes(m)[IMPORT] == "its availability is 0 in some hours: no firm credit"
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


def test_a_limit_beside_missing_outage_data_keeps_both_notes():
    n = site()
    limit(n, 0.5)
    n.links.loc[IMPORT, ["outage_rate_value", "mttr_hours"]] = float("nan")
    n.links.loc[IMPORT, "carrier"] = "no_such_carrier"
    (link,) = [
        c
        for c in rbd.components(rbd.template_rbd(n, period="ALL").root)
        if c.name == IMPORT
    ]
    assert link.note.startswith("assumed failed")
    assert link.note.endswith("limited to 19.9 MW in some hours: counted at that")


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
    assert notes(closed)["unit"] == (
        "its step-up branch step_up is left out (its availability is 0 in some hours: "
        "no firm credit): not in this diagram (conservative)"
    )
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
