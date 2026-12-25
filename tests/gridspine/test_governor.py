"""
The drafted DEGOV1 on its genset, alone on an island (engine check E3-05).

Oracles: the published values, typed here from Table I (page 7) of arXiv
2204.13894; the characteristic polynomial written out by hand for a loop
without the delay; the time simulation, which must agree with the eigenvalues
on which governors are stable and settle where the droop says.
"""

import json
import math

import numpy as np
import pytest

from gridspine.handoff import campus_bundle as CB
from gridspine.ingest.campus import build_campus
from gridspine.static import governor as G
from tests.gridspine.test_campus_bundle import _values, read
from tests.gridspine.test_island_flow import rows, spec
from tests.gridspine.test_island_schema import genset

#: The values this tool drafted before E3-05, K = 1 / 4 % on 12.5 MVA.
BEFORE = {
    "m": 1,
    "t1": 0.2,
    "t2": 0.1,
    "t3": 0.5,
    "t4": 1.0,
    "t5": 0.1,
    "t6": 0.2,
    "k": 20.0,
    "td": 0.024,
    "te": 0.1,
    "tmin": 0.0,
    "tmax": 0.8,
    "droop": 0.05,
}


def drafted(droop=0.04):
    return G.drafted(10.0, 12.5, droop)


def with_inertia(h, **block):
    g = {**genset(), **block}
    g["H_s"] = {**g["H_s"], "value": h}
    return spec(gen_island=g)


def bundle(tmp_path, s):
    camp = build_campus(s)
    return camp, CB.export_campus_bundle(tmp_path, camp, rows(), "h18")


def test_the_values_are_the_published_ones():
    assert G.MEASURED == {
        "t1": 0.058,
        "t2": 0.021,
        "t3": 0.49,
        "t4": 0.056,
        "t5": 0.0058,
        "t6": 0.017,
        "k": 27.2,
    }
    assert drafted() == {
        **G.MEASURED,
        "m": 1,
        "td": 0.024,
        "te": 0.1,
        "tmin": 0.0,
        "tmax": 0.8,
        "droop": 0.05,
    }
    assert drafted(0.0)["droop"] == 0.0


def test_the_eigenvalues_are_those_of_the_loop_written_out_by_hand():
    gov, h, p0 = {**drafted(), "td": 0.0}, 1.5, 0.8
    s = np.polynomial.Polynomial([0.0, 1.0])
    closed = (1 + 0.058 * s + 0.058 * 0.021 * s**2) * (1 + 0.0058 * s) * (
        1 + 0.017 * s
    ) * s * (3.0 * s - p0) + 27.2 * (1 + 0.49 * s) * (1 + 0.056 * s)
    assert G.check(gov, h, p0).growth == pytest.approx(
        closed.roots().real.max(), rel=1e-6
    )


def test_what_was_drafted_before_was_unstable_at_the_templates_inertia():
    c = G.check(BEFORE, 1.5, 0.8)
    assert not c.ok and c.growth > 1.0 and c.growth_slow > 1.0
    assert math.isnan(G.load_step(BEFORE, 1.5, 0.0, 0.4, 50.0)[1])


@pytest.mark.parametrize("h", [0.6, 0.7359, 1.0, 1.5, 3.0, 5.0])
def test_the_drafted_governor_holds_a_genset_alone(h):
    ok, worst = G.fits(drafted(), h)
    assert (
        ok
        and worst.growth < 0.0
        and worst.growth_slow < 0.0
        and worst.margin_deg >= G.MIN_MARGIN_DEG == 30.0
    )
    lowest, final = G.load_step(drafted(), h, 0.0, 0.4, 50.0, t_end=40.0)
    assert (
        final == pytest.approx(-1.0, abs=0.02) and -3.0 < lowest < final
    )  # half load on a 4 % droop


@pytest.mark.parametrize(
    "h, why", [(0.3, "unstable"), (0.4, "delay"), (0.5, "margin"), (12.0, "margin")]
)
def test_a_genset_it_does_not_hold_is_refused(h, why):
    ok, worst = G.fits(drafted(), h)
    assert not ok
    assert {
        "unstable": worst.growth > 0.0,
        "delay": worst.growth < 0.0 < worst.growth_slow,
        "margin": worst.growth_slow < 0.0 and worst.margin_deg < G.MIN_MARGIN_DEG,
    }[why]


@pytest.mark.parametrize(
    "h, words",
    [
        (0.1, "unstable"),
        (0.3, "unstable"),
        (0.4, "unstable at 2 times the engine's delay"),
        (0.5, "not stable enough (phase margin "),
    ],
)
def test_the_refusal_gives_the_reason_that_counts(h, words):
    """An unstable loop can lie far from -1, so its margin would read as a good one."""
    _ok, worst = G.fits(drafted(), h)
    assert G.refusal(worst).startswith(words)
    assert ("margin" in G.refusal(worst)) == (h == 0.5)
    if h == 0.1:
        assert worst.margin_deg > G.MIN_MARGIN_DEG and worst.growth > 0.0


def test_the_step_settles_on_the_droop_and_an_isochronous_one_returns_to_nominal():
    # 5 % of 50 Hz on 12.5 MVA x 0.1 pu of load.
    assert G.load_step(drafted(), 1.5, 0.0, 0.1, 50.0)[1] == pytest.approx(
        -0.25, abs=1e-3
    )
    assert G.load_step(drafted(0.0), 1.5, 0.0, 0.1, 50.0)[1] == pytest.approx(
        0.0, abs=1e-3
    )


@pytest.mark.parametrize("td", [0.024, 0.1])
def test_the_delay_in_the_eigenvalues_is_the_delay(td):
    top, bottom = G._pade(td)
    s = 1j * np.linspace(0.5, 30.0, 50)
    np.testing.assert_allclose(
        np.polyval(top, s) / np.polyval(bottom, s), np.exp(-s * td), atol=2e-3
    )


@pytest.mark.parametrize("h, k", [(0.6, 27.2), (1.5, 27.2 * 0.8), (12.0, 27.2 * 0.8)])
def test_the_worse_of_the_two_readings_of_the_gain_counts(h, k):
    """At low inertia the higher gain is the worse one, at high inertia the lower one."""
    _ok, worst = G.fits(drafted(), h)
    assert worst.margin_deg == G.check({**drafted(), "k": k}, h, 0.8).margin_deg


def test_the_two_nadirs_are_those_of_the_gensets_own_data():
    """10 MW, 12.5 MVA, 4 % droop, T_g 0.5 s, 0.2 pu/s and a step of 50 %, as the island block of ``genset()`` says."""
    from gridspine.static import frequency as F

    (s,) = G.screen(build_campus(with_inertia(0.6)))
    unit = F.Unit(
        "a", "genset", 0.0, 10.0, 12.5, 0.0, 10.0,
        r=0.04, h=0.6, t_g=0.5, isochronous=False, step_mw=5.0, ramp_mw_per_s=2.0,
    )  # fmt: skip
    assert s.step_mw == 5.0
    assert s.check_nadir_hz == float(F.simulate([unit], F.step(5.0), f0=50.0).df.min())
    assert s.nadir_hz == G.load_step(drafted(), 0.6, 0.0, 0.4, 50.0)[0]


def test_twice_the_delay_must_hold_even_with_a_wide_margin():
    slow = {**drafted(), "td": 0.1, "k": 141.0, "t1": 0.0174, "t2": 0.0063}
    c = G.check(slow, 4.4, 0.8)
    assert c.growth < 0.0 < c.growth_slow and c.margin_deg > G.MIN_MARGIN_DEG
    assert not c.ok


def test_the_fuel_gives_a_torque_and_the_load_takes_a_power():
    """With the governor held, 2 H dv/dt = p0 - load / v, solved apart from the module."""
    from scipy.integrate import solve_ivp

    held = {**drafted(), "k": 0.0, "te": 0.0}
    own = solve_ivp(lambda _t, v: (0.5 - 0.6 / v) / 2.6, (0.0, 1.0), [1.0], rtol=1e-9)
    want = (own.y[0, -1] - 1.0) * 50.0
    lowest, final = G.load_step(held, 1.3, 0.5, 0.1, 50.0, t_end=1.0)
    assert lowest == pytest.approx(want, rel=2e-3) and math.isnan(final)


def test_a_frequency_that_runs_away_stops_the_calculation():
    held = {**drafted(), "k": 0.0}
    lowest, final = G.load_step(held, 1.0, 0.5, 0.3, 50.0)
    assert -25.5 < lowest <= -25.0 and math.isnan(final)


def test_a_step_beyond_the_fuel_limit_does_not_settle():
    assert math.isnan(G.load_step(drafted(), 1.5, 0.0, 0.9, 50.0)[1])


def test_the_record_written_is_the_record_tested_and_names_its_source(tmp_path):
    _, b = bundle(tmp_path, with_inertia(1.5))
    names = (
        "m",
        "t1",
        "t2",
        "t3",
        "k",
        "t4",
        "t5",
        "t6",
        "td",
        "tmax",
        "tmin",
        "droop",
        "te",
    )
    assert dict(zip(names, _values(b, "DEGOV1"))) == pytest.approx(drafted())
    text = read(b, "README.md")
    assert (
        "measured on a 400 kVA set (arXiv 2204.13894, Table I), for this size ask the supplier (assumed)"
        in text
    )
    assert "incomplete" not in text and "incomplete" not in json.loads(
        read(b, "manifest.json")
    )


@pytest.mark.parametrize("governor", ["droop", "isochronous"])
def test_a_genset_the_governor_does_not_hold_gets_none_and_the_pack_says_so(
    tmp_path, governor
):
    s = with_inertia(0.4, governor=governor)
    if governor == "isochronous":
        del s["campus"]["units"]["GEN1"]["island"]["droop_pct"]
    camp, b = bundle(tmp_path, s)
    assert "DEGOV1" not in read(b, f"{b.path.name}.dyr") and "GENSAL" in read(
        b, f"{b.path.name}.dyr"
    )
    ((uid, why),) = [o for o in b.omitted if o[0] == "GEN1"]
    assert (
        "unstable at 2 times the engine's delay at an inertia of 0.4 s" in why
        and "Ask the supplier" in why
    )
    row = b.assignment.set_index("unit_id").loc["GEN1"]
    assert row["status"] == "missing" and why in row["note"]
    man, inner = (
        json.loads(read(b, "manifest.json")),
        json.loads(read(b, "psse_v35/manifest.json")),
    )
    assert man["incomplete"] == inner["incomplete"] and man["incomplete"][
        "no_governor"
    ] == ["GEN1"]
    for f in ("README.md", "psse_v35/README.md"):
        text = read(b, f)
        assert "This pack is incomplete. No governor is written for GEN1" in text
        assert "give no frequency result" in text


def test_a_genset_without_island_data_makes_the_pack_incomplete_too(tmp_path):
    """It has no machine record at all, which is worse than a missing governor."""
    s = with_inertia(1.5)
    del s["campus"]["units"]["GEN1"]["island"]
    _, b = bundle(tmp_path, s)
    man, inner = (
        json.loads(read(b, "manifest.json")),
        json.loads(read(b, "psse_v35/manifest.json")),
    )
    assert man["incomplete"] == inner["incomplete"]
    assert man["incomplete"]["no_dynamics"] == ["GEN1"]
    assert "no_governor" not in man["incomplete"]
    for f in ("README.md", "psse_v35/README.md"):
        assert (
            "This pack is incomplete. No dynamic model is written for GEN1: the campus file gives it no island "
            "data. A run can look plausible and still be wrong. Its island cases give no frequency result until "
            "the island data is added."
        ) in read(b, f)


def test_the_frequency_check_says_what_its_one_response_time_hides():
    assert G.frequency_notes(build_campus(with_inertia(1.5)), 47.5) == []
    (note,) = G.frequency_notes(build_campus(with_inertia(0.4)), 47.5)
    assert note.startswith("“GEN1”: ") and "it can be lower or higher" in note
    camp = build_campus(with_inertia(3.0))
    (s,) = G.screen(camp)
    assert s.fits and s.nadir_hz < s.check_nadir_hz < 0.0
    between = 50.0 + (s.nadir_hz + s.check_nadir_hz) / 2
    (note,) = G.frequency_notes(camp, between)
    assert (
        f"{50 + s.nadir_hz:.2f} Hz with the governor model for PSS/E. That is below the limit"
        in note
    )
    # A limit the project states two values for: nothing is held to it.
    assert G.frequency_notes(camp, None) == []
    # Below both or above both, the check and the model agree: nothing to say.
    assert (
        G.frequency_notes(camp, 50.0 + s.nadir_hz - 0.01)
        == []
        == G.frequency_notes(camp, 49.99)
    )


def test_only_an_engine_with_island_data_is_looked_at():
    s = with_inertia(0.4, prime_mover="gas_turbine")
    assert G.screen(build_campus(s)) == []
    s = with_inertia(0.4)
    del s["campus"]["units"]["GEN1"]["island"]
    assert G.screen(build_campus(s)) == []
