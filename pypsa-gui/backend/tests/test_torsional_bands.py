"""DC study-chain 08: the torsional bands shape the load-side smoothing and feed the sizing loop.

Synthetic loads and generic engineering only (SAGC-1). The oracles are analytic: a sine of amplitude A reads A, and
a square wave of step H (between base - H/2 and base + H/2) has its fundamental at 2H/pi.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pypsa
import pytest

from models.load_smoothing import SmoothingSettings
from services.adequacy import sizing_loop as sl
from services.adequacy import sizing_loop_runner as slr
from services.dc_hires_load import HiresWindow
from services.solver import load_smoothing as L
from services.solver import load_smoothing_store as S
from services.solver import torsional_bands as TB
from tests.test_load_smoothing_store import CUR, RAMP, _network, _spec, _store

DT = 0.01
FAST_RAMP = (
    60000.0  # MW/min: 10 MW a sample at 10 ms, so the ramp limiter never clips the step
)
BAND = {
    "machine": "G1",
    "mode_hz": 7.2,
    "f_lo_hz": 6.2,
    "f_hi_hz": 8.2,
    "clearance_hz": 1.0,
    "eps_pu": 0.01,
    "limit_mw": 1.0,
    "basis": "uif",
    "bus": "b1",
    "case": "min",
    "uif": 0.3,
    "s_machine_mva": 12.0,
    "s_plant_mva": 30.0,
    "emt": False,
    "assumed": ["eps", "clearance"],
    "note": "",
    "label": "screening",
}


def _t(seconds=120.0, dt=DT):
    return np.arange(0.0, seconds, dt)


def _square(f_hz, step_mw, base=50.0, seconds=120.0, dt=DT):
    t = _t(seconds, dt)
    return base + step_mw / 2.0 * np.where(np.sin(2 * np.pi * f_hz * t) >= 0, 1.0, -1.0)


def _window(load, dt=DT):
    return HiresWindow(
        pd.Timestamp("2028-01-01 10:00"),
        "train",
        dt,
        np.asarray(load) - 1.0,
        np.zeros(len(load)),
        1.0,
        float(np.mean(load)),
        (0.0, len(load) * dt),
    )


def _run(load, settings, bands, dt=DT, ramp=FAST_RAMP):
    return L.smooth_windows(
        [_window(load, dt)],
        settings,
        ramp_mw_per_min=ramp,
        unit_efficiency=(0.95, 0.95),
        bands=bands,
    )


# -- the measure (T3) -------------------------------------------------------------------------------------------


def test_a_pure_sine_reads_its_amplitude():
    x = 50.0 + 4.0 * np.sin(2 * np.pi * 7.0 * _t())
    assert L.band_amplitude(x, DT, 6.2, 8.2, 1.0) == pytest.approx(4.0, rel=0.01)
    assert (
        L.band_amplitude(x, DT, 1.0, 5.0, 1.0) < 0.04
    )  # nothing of it outside the band


def test_a_square_step_reads_its_analytic_fundamental():
    assert L.band_amplitude(_square(7.0, 4.0), DT, 6.2, 8.2, 1.0) == pytest.approx(
        2 * 4.0 / math.pi, rel=0.05
    )


@pytest.mark.parametrize(
    "seconds,dt,why",
    [
        (2.0, DT, None),  # 1/T = 0.5 Hz = c/2: resolved, the edge included
        (1.9, DT, "frequency resolution"),  # 1/T just above c/2
        (120.0, 1 / 16.4, "highest frequency"),  # upper edge 8.2 Hz exactly at Nyquist
        (120.0, 0.1, "highest frequency"),
    ],
)
def test_a_band_the_window_cannot_resolve_is_not_evaluated(seconds, dt, why):
    n = int(round(seconds / dt))
    got = L.resolvable(BAND, dt, n)
    assert (got is None) if why is None else (why in got)


# -- the acceptance: a step inside a torsional band fails before smoothing and passes after ----------------------


@pytest.mark.parametrize(
    "settings", [SmoothingSettings(filter="band"), SmoothingSettings(cutoff_hz=0.05)]
)
def test_a_step_inside_the_band_fails_at_the_load_and_passes_at_the_poc(settings):
    run = _run(_square(7.0, 4.0), settings, [BAND])
    (row,) = run.torsional
    assert (
        row["before_mw"] == pytest.approx(2 * 4.0 / math.pi, rel=0.05)
        and row["before_mw"] > 1.0
    )
    assert row["after_mw"] <= 1.0
    assert row["state"] == "pass_shaped"


def test_the_band_filter_unshaped_lets_the_step_through_and_fails():
    run = _run(
        _square(7.0, 4.0),
        SmoothingSettings(filter="band", torsional_shaping=False),
        [BAND],
    )
    (row,) = run.torsional
    assert row["after_mw"] > 1.0 and (row["state"], row["reason"]) == (
        "fail",
        L.NOT_SHAPED,
    )


def test_a_step_outside_every_band_is_left_alone():
    load = _square(0.5, 4.0)
    shaped = _run(load, SmoothingSettings(filter="band"), [BAND])
    plain = _run(
        load, SmoothingSettings(filter="band", torsional_shaping=False), [BAND]
    )
    assert shaped.torsional[0]["state"] == "pass"
    # the step's own frequency at the PoC is the unshaped run's (its 13th and 15th harmonics are in the band)
    a, b = (
        L.band_amplitude(r.windows[0].poc_mw, DT, 0.3, 0.7, 0.2)
        for r in (shaped, plain)
    )
    assert a == pytest.approx(b, rel=0.02)


def test_the_shaping_is_causal():
    load = _square(7.0, 4.0)
    late = load.copy()
    late[6000:] += 3.0
    s = SmoothingSettings(filter="band")
    a = L._target(load, DT, s, None, [BAND])
    b = L._target(late, DT, s, None, [BAND])
    assert np.array_equal(a[:6000], b[:6000]) and not np.array_equal(a[6000:], b[6000:])


def test_emt_no_row_and_no_share_bands():
    rows = {
        r["machine"]: r
        for r in _run(
            _square(7.0, 4.0),
            SmoothingSettings(cutoff_hz=0.05),
            [
                dict(BAND, machine="E", emt=True),
                dict(BAND, machine="R", basis="no_row", limit_mw=None),
                dict(BAND, machine="Z", basis="no_share", limit_mw=None),
            ],
        ).torsional
    }
    assert rows["E"]["state"] == "emt" and rows["E"]["before_mw"] is None
    assert rows["R"]["state"] == "not_evaluated"
    assert rows["Z"]["state"] == "pass"


# -- nothing moves without bands (T4, T5): the literals were computed on master 587994d1 ------------------------

MASTER_SMOOTH = {
    "lowpass": "cb126859f19021110ec9a1dc648805e815bfc04d95e7a6fe00a74d92fdc62405",
    "band": "78d2fce7c9902b5642c08e6a486fe9c22f765129f910df242256120cd276603b",
}
#: `lfilter_zi` of the default band filter at 10 ms, as master computed it on the kernel the pins were made on. It
#: solves a 4x4 system of condition 1e10 through LAPACK, and OpenBLAS picks its kernel by CPU: SkylakeX, Cooperlake
#: and Sapphirerapids give these bits, the kernels without AVX-512 (Haswell, Zen, ...) others, up to 1.55e-7 of the
#: value (5.6e-10) away. That moved the "band" digest from one CI runner to the next, with no change to the code.
MASTER_ZI = tuple(
    map(
        float.fromhex,
        (
            "-0x1.d629956ac9a82p-9",
            "-0x1.d629976a104a8p-9",
            "0x1.d6299754647a1p-9",
            "0x1.d629958075e90p-9",
        ),
    )
)
#: Ten times that measured spread; still below condition x machine epsilon (2.3e-6), what any kernel may give.
ZI_RTOL = 10 * 1.55e-7
MASTER_RUN_FILES = "ffbdcb94b6924f090b41a0e1a45813ad0f6cf6eb54fa1dad736b42fcef813756"
MASTER_DIGEST = "4fd0c95d8c434731ad0cfcba26faf139733513bf2c58d5a5bc824ee8a75bbd21"


@pytest.mark.parametrize("bands,shaping", [((), True), ((BAND,), False)])
def test_without_bands_or_with_shaping_off_the_controller_is_masters(
    monkeypatch, bands, shaping
):
    """Byte for byte, with the one input the CPU decides (`MASTER_ZI`) checked, then held to master's bits."""
    real, calls = L.lfilter_zi, []

    def zi(b, a):
        got = real(b, a)
        calls.append(got)
        np.testing.assert_allclose(got, MASTER_ZI, rtol=ZI_RTOL, atol=0)
        return np.array(MASTER_ZI)

    monkeypatch.setattr(L, "lfilter_zi", zi)
    t = np.arange(0, 60, 0.01)
    load = (
        50 + 5 * np.sign(np.sin(2 * np.pi * 7.0 * t)) + 3 * np.sin(2 * np.pi * 0.3 * t)
    )
    for s in (
        SmoothingSettings(cutoff_hz=0.05, torsional_shaping=shaping),
        SmoothingSettings(filter="band", torsional_shaping=shaping),
    ):
        out = L.smooth(
            load,
            0.01,
            s,
            ramp_mw_per_min=60.0,
            cutoff_hz=s.cutoff_hz,
            efficiency_store=0.95,
            efficiency_dispatch=0.95,
            bands=bands,
        )
        assert (
            hashlib.sha256(np.concatenate(out).tobytes()).hexdigest()
            == MASTER_SMOOTH[s.filter]
        )
        assert len(calls) == (s.filter == "band")  # the low-pass solves nothing


@pytest.fixture(scope="module")
def hires():
    from services import dc_hires_load as H
    from tests.test_load_smoothing_store import HS

    return H.generate_windows(_spec(), HS)


def test_a_run_without_bands_stores_masters_bytes_and_digest(tmp_path, hires):
    _store(tmp_path, hires, _network())
    root = S._root(tmp_path)
    h = hashlib.sha256()
    for f in sorted(root.iterdir()):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    manifest = json.loads((root / S.MANIFEST).read_text())
    assert (manifest["digest"], h.hexdigest()) == (MASTER_DIGEST, MASTER_RUN_FILES)
    assert "torsional_shaping" not in manifest["settings"] and "bands" not in manifest


def _digest(hires, bands, settings=None):
    n = _network()
    return S.run_digest(
        hires.digest,
        settings or SmoothingSettings(),
        RAMP,
        S._unit_params(n, "smooth"),
        [w.resolution_s for w in hires.windows],
        bands,
    )


@pytest.mark.parametrize(
    "change",
    [{"mode_hz": 7.3}, {"eps_pu": 0.02}, {"clearance_hz": 0.9}, {"limit_mw": 1.1}],
)
def test_the_bands_enter_the_digest_only_when_there_are_some(hires, change):
    assert _digest(hires, None) == _digest(hires, []) == MASTER_DIGEST
    with_bands = _digest(hires, [BAND])
    assert with_bands != MASTER_DIGEST
    assert _digest(hires, [dict(BAND, **change)]) != with_bands
    assert (
        _digest(hires, [BAND], SmoothingSettings(torsional_shaping=False)) != with_bands
    )


# -- reading the bands and the run's freshness (T6) --------------------------------------------------------------


def _meta(project, bands=None, raw=None):
    path = TB.meta_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"uif": {}, "subsync": {}, "label": "x"}
    if bands is not None:
        meta["bands"] = bands
    path.write_text(raw if raw is not None else json.dumps(meta))


def test_read_bands(tmp_path):
    assert TB.read_bands(tmp_path) == ([], None)
    _meta(tmp_path)
    assert TB.read_bands(tmp_path) == ([], None)
    _meta(tmp_path, [BAND])
    assert TB.read_bands(tmp_path) == ([BAND], None)
    for bad in (
        [dict(BAND, f_lo_hz=9.0)],
        [dict(BAND, limit_mw=float("nan"))],
        [dict(BAND, basis="x")],
        {},
    ):
        _meta(tmp_path, bad)
        assert TB.read_bands(tmp_path) == (None, TB.UNREADABLE)
    _meta(tmp_path, raw="{not json")
    assert TB.read_bands(tmp_path) == (None, TB.UNREADABLE)


def _store_with_bands(tmp_path, hires, n, bands):
    from services import dc_hires_load as H
    from services import dc_load_profile as P

    H.store_windows(tmp_path, hires)
    unit = S._unit_params(n, "smooth")
    run = L.smooth_windows(
        hires.windows,
        SmoothingSettings(),
        ramp_mw_per_min=RAMP,
        envelope=P.dynamic_envelope(_spec()),
        unit_efficiency=(unit["efficiency_store"], unit["efficiency_dispatch"]),
        bands=bands,
    )
    rows = L.requirements(run, active_hours=4000)
    load = pd.Series({w.snapshot: w.hourly_mw for w in run.windows}).sort_index()
    digest = S.run_digest(
        hires.digest,
        SmoothingSettings(),
        RAMP,
        unit,
        [w.resolution_s for w in hires.windows],
        bands,
    )
    S.store_run(
        tmp_path,
        run,
        rows,
        L.reconcile(rows, P.dynamic_envelope(_spec()), RAMP),
        L.hourly_schedule(run, load),
        digest,
    )


def test_a_run_made_on_bands_is_current_only_for_those_bands(tmp_path, hires):
    n = _network()
    band = dict(
        BAND, f_lo_hz=1.2, mode_hz=1.5, f_hi_hz=1.8, clearance_hz=0.3
    )  # under the 2.5 Hz Nyquist
    _meta(tmp_path, [band])
    _store_with_bands(tmp_path, hires, n, [band])
    m = S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR)
    assert (
        m is not None and m["bands"] == [band] and m["torsional"][0]["machine"] == "G1"
    )
    assert m["settings"]["torsional_shaping"] is True
    _meta(tmp_path, [dict(band, mode_hz=1.6)])  # the grid study moved the mode: stale
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is None
    _meta(tmp_path, raw="[]")  # unreadable: never current
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is None
    _meta(tmp_path)  # no bands now: a run made on bands is stale
    assert S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR) is None


def test_generate_and_store_with_bands_makes_a_current_run_with_its_rows(tmp_path):
    """GK A (64) G4: end to end, the bands the grid study wrote enter the stored run, its rows and its digest."""
    from services.solver import load_smoothing_run as R
    from tests.test_load_smoothing_store import HS

    n = _network()
    band = dict(BAND, f_lo_hz=1.2, mode_hz=1.5, f_hi_hz=1.8, clearance_hz=0.3)
    _meta(tmp_path, [band])
    digest = R.generate_and_store(
        tmp_path,
        _spec(),
        HS,
        SmoothingSettings(),
        ramp_mw_per_min=RAMP,
        timezone=None,
        unit=S._unit_params(n, "smooth"),
    )
    m = S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR)
    assert m is not None and m["digest"] == digest and m["bands"] == [band]
    (row,) = m["torsional"]
    assert row["machine"] == "G1" and row["state"] in S.TORSIONAL_STATES
    assert S._rows_readable(m["torsional"])


def test_the_state_view_carries_the_bands_and_rows_only_for_a_run_made_on_bands(
    tmp_path, hires, monkeypatch
):
    """DC 08 PR 2: the step-2 view hands the UI the manifest's rows; a run without bands keeps its keys."""
    from services.solver import load_smoothing_view as V

    n = _network()
    band = dict(BAND, f_lo_hz=1.2, mode_hz=1.5, f_hi_hz=1.8, clearance_hz=0.3)
    monkeypatch.setattr(V, "project_spec", lambda _d: _spec())
    _meta(tmp_path, [band])
    _store_with_bands(tmp_path, hires, n, [band])
    manifest = S.current_run(tmp_path, n, _spec(), RAMP, "smooth", **CUR)
    six = {
        "windows": [
            {"snapshot": "s", "event": "e", "resolution_s": 0.1, "focus_s": None}
        ]
        * len(manifest["windows"])
    }
    monkeypatch.setattr(
        V, "_snapshot", lambda *a, **k: ("current", manifest, six, None)
    )
    out = V.state_view(tmp_path, n, RAMP, timezone=None)
    assert out["bands"] == [band] and out["torsional"] == manifest["torsional"]
    bare = {k: v for k, v in manifest.items() if k not in ("bands", "torsional")}
    monkeypatch.setattr(V, "_snapshot", lambda *a, **k: ("current", bare, six, None))
    out = V.state_view(tmp_path, n, RAMP, timezone=None)
    assert "bands" not in out and "torsional" not in out


def _torsional(*args, **kw):
    return S.project_smoothing(*args, **kw)[1]


def test_project_torsional_states(tmp_path, monkeypatch):
    from services.solver import load_smoothing_view as V

    assert _torsional(tmp_path, None, RAMP, timezone=None) is None
    _meta(tmp_path, raw="oops")
    assert _torsional(tmp_path, None, RAMP, timezone=None) == {
        "state": "not_evaluated",
        "reason": TB.UNREADABLE,
    }
    _meta(tmp_path, [BAND])
    monkeypatch.setattr(
        V, "current_manifest", lambda *a, **k: ("stale", None, "inputs changed")
    )
    got = _torsional(tmp_path, None, RAMP, timezone=None)
    assert (
        got["state"] == "not_evaluated"
        and "bands (inputs changed). Generate the load profile" in got["reason"]
    )
    row = _row("pass", reason="")
    manifest = {
        "digest": "d",
        "torsional": [row],
        "requirements": [
            {"id": "power_mw", "value": 7.5},
            {"id": "energy_mwh", "value": 1.0},
        ],
    }
    monkeypatch.setattr(
        V, "current_manifest", lambda *a, **k: ("current", manifest, None)
    )
    monkeypatch.setattr(
        S,
        "smoothing_floors",
        lambda m: {"power_floor_mw": 7.5, "energy_floor_mwh": 1.0},
    )
    assert _torsional(tmp_path, None, RAMP, timezone=None) == {
        "state": "current",
        "digest": "d",
        "rows": [row],
        "power_floor_mw": 7.5,
    }
    for bad in (
        [{"state": "pass"}],
        [dict(row, state="odd")],
        [dict(row, assumed="eps")],
        ["x"],
        [dict(row, mode_hz=None)],  # GK A (64) G5: the types the check formats
        [dict(row, f_lo_hz="6.2")],
        [dict(row, f_hi_hz=float("nan"))],
        [dict(row, limit_mw="1")],
        [dict(row, machine=1)],
        [dict(row, reason=None)],
        [dict(row, assumed=["bogus"])],
    ):
        manifest["torsional"] = bad
        got = _torsional(tmp_path, None, RAMP, timezone=None)
        assert got["state"] == "not_evaluated" and "cannot be read" in got["reason"]
    manifest["torsional"] = [dict(row, limit_mw=None, assumed=["eps", "clearance"])]
    assert _torsional(tmp_path, None, RAMP, timezone=None)["state"] == "current"
    # GK A (64) G3: a torsional record that is not a list, and floors that cannot be read
    manifest["torsional"] = {"0": row}
    got = _torsional(tmp_path, None, RAMP, timezone=None)
    assert (
        got["state"] == "not_evaluated" and "Generate the load profile" in got["reason"]
    )
    manifest["torsional"] = [row]
    monkeypatch.setattr(S, "smoothing_floors", lambda m: None)
    assert _torsional(tmp_path, None, RAMP, timezone=None) == {
        "state": "not_evaluated",
        "reason": S.FIGURES_UNREADABLE,
    }
    _meta(tmp_path, raw="[1, 2]")  # a meta that is not an object
    assert _torsional(tmp_path, None, RAMP, timezone=None) == {
        "state": "not_evaluated",
        "reason": TB.UNREADABLE,
    }


# -- the forward check (T2, T6, T7, T8) --------------------------------------------------------------------------


def _row(state, **kw):
    return {
        **{
            k: BAND[k]
            for k in ("machine", "mode_hz", "f_lo_hz", "f_hi_hz", "limit_mw", "assumed")
        },
        "state": state,
        "reason": kw.pop("reason", ""),
        **kw,
    }


def _n(flagged=True):
    """A split battery that can grow without limit, marked as the smoothing one or not."""
    n = pypsa.Network()
    n.add("Bus", ["ac", "dc"])
    n.add("Store", "s", bus="dc", e_nom_extendable=True)
    n.add("Link", "s charger", bus0="ac", bus1="dc", p_nom_extendable=True)
    n.stores["charger"] = "s charger"
    n.stores["smoothing_tier"] = 1.0 if flagged else 0.0
    return n


def test_a_shaped_band_no_battery_can_reach_is_not_cut():
    n = _n()
    n.links.loc["s charger", ["p_nom_max"]] = 6.0
    t = SimpleNamespace(torsional=_cur(_row("pass_shaped")), envelope={})
    c = slr._torsional(n, t, {"p_sm": 5.0})
    assert (c["ok"], c["lever"], c["cut"]) == (False, "none", {})
    assert c["note"] == (
        "8 MW is needed, but the smoothing batteries reach 6 MW at most. "
        "Raise their largest size, or lower the load swing."
    )
    assert _check(_cur(_row("pass_shaped")), flagged=False)["note"].startswith(
        "No battery is marked as a smoothing battery. The app has no setting"
    )


def _check(t, p_sm=5.0, flagged=True):
    return slr._torsional(
        _n(flagged), SimpleNamespace(torsional=t, envelope={}), {"p_sm": p_sm}
    )


def _cur(*rows, floor=8.0):
    return {
        "state": "current",
        "digest": "d",
        "rows": list(rows),
        "power_floor_mw": floor,
    }


def test_no_bands_no_check():
    assert _check(None) is None


@pytest.mark.parametrize(
    "t",
    [
        {"state": "not_evaluated", "reason": "no current smoothing run"},
        _cur(_row("not_evaluated", reason="Nyquist")),
    ],
)
def test_stale_missing_or_unresolved_reads_not_evaluated_never_a_pass_or_a_cut(t):
    c = _check(t, p_sm=0.0)
    assert (c["ok"], c.get("skipped"), c["verdict"], c["cut"]) == (
        True,
        True,
        "not_evaluated",
        {},
    )
    assert c["note"].startswith("not evaluated: ")


def test_emt_needed_is_lever_none():
    c = _check(_cur(_row("emt"), _row("pass_shaped")), p_sm=0.0)
    assert (c["ok"], c["lever"], c["verdict"], c["cut"]) == (
        False,
        "none",
        slr.EMT_STUDY,
        {},
    )


def test_a_band_the_shaping_cannot_meet_is_lever_none_with_its_reason():
    c = _check(_cur(_row("fail", reason=L.STILL_ABOVE)))
    assert (c["lever"], c["cut"]) == ("none", {}) and L.STILL_ABOVE in c["note"]


def test_a_shaped_band_short_of_power_cuts_the_smoothing_power_floor_with_its_source():
    c = _check(_cur(_row("pass_shaped")), p_sm=5.0)
    assert (c["ok"], c["lever"], c["cut"]) == (False, "cut", {"p_floor_mw": 8.0})
    assert c["source"] == (
        "SSTI UIF screen and sub-synchronous scan, band(s) G1 7.2 Hz (6.2-8.2 Hz); assumed eps, clearance"
    )
    assert _check(_cur(_row("pass_shaped")), p_sm=5.0, flagged=False)["lever"] == "none"


def test_a_pass_on_an_assumed_input_says_so():
    assert (
        _check(_cur(_row("pass_shaped")), p_sm=8.0)["verdict"]
        == "pass (assumed eps, clearance)"
    )
    assert (
        _check(_cur(_row("pass", assumed=["eps"])), p_sm=0.0)["verdict"]
        == "pass (assumed eps)"
    )
    assert _check(_cur(_row("pass", assumed=[])), p_sm=0.0)["verdict"] == "pass"
    # a band with no limit (UIF 0) rests on no eps
    assert _check(_cur(_row("pass", limit_mw=None)), p_sm=0.0)["verdict"] == "pass"


# -- the loop's history (T7, T9) ---------------------------------------------------------------------------------


def _loop(checks_for_round):
    def solve(state):
        p = state["cuts"].get("p_floor_mw", 5.0)
        return {
            "status": "ok",
            "condition": "optimal",
            "cost_eur": 100.0 + p,
            "sizes": {"p_sm": p},
        }

    def forward(result, state):
        return checks_for_round(result["sizes"]["p_sm"])

    return sl.run_sizing_loop(solve, forward)


def test_the_torsional_cut_lands_in_history_with_its_source_and_is_not_added_to_the_smoothing_floor():
    t = _cur(_row("pass_shaped"), floor=8.0)

    def checks(p_sm):
        smoothing = {
            "name": "smoothing",
            "ok": p_sm >= 8.0,
            "lever": "cut",
            "cut": {"p_floor_mw": 8.0},
        }
        return [
            smoothing,
            slr._torsional(
                _n(), SimpleNamespace(torsional=t, envelope={}), {"p_sm": p_sm}
            ),
        ]

    out = _loop(checks)
    first = out["rounds"][0]
    assert first["cuts_after"] == {"p_floor_mw": 8.0}  # max of the two, never 16
    assert first["cut_sources"] == {
        "p_floor_mw": [
            "torsional: SSTI UIF screen and sub-synchronous scan, band(s) G1 7.2 Hz (6.2-8.2 Hz); assumed eps, clearance"
        ]
    }
    assert out["status"] == "converged" and "cut_sources" not in out["rounds"][1]


def test_a_loop_without_a_sourced_cut_has_no_cut_sources_key():
    out = _loop(
        lambda p: [
            {
                "name": "smoothing",
                "ok": p >= 8.0,
                "lever": "cut",
                "cut": {"p_floor_mw": 8.0},
            }
        ]
    )
    assert out["status"] == "converged"
    assert all("cut_sources" not in r for r in out["rounds"])
    assert set(out["rounds"][0]) == {
        "round",
        "basis",
        "cuts",
        "frozen",
        "solve_s",
        "status",
        "condition",
        "cost_eur",
        "sizes",
        "checks",
        "failing",
        "unresolved",
        "not_run",
        "filter_cost_eur",
        "total_cost_eur",
        "cuts_after",
        "info",
        "forward_s",
    }


# -- the settings form lists the toggle; the stored block keeps its bytes -----------------------------------------


def test_the_settings_view_lists_the_toggle_and_a_save_keeps_its_bytes(tmp_path):
    from services import dc_hires_settings as D

    view = D.settings_view(tmp_path, None)
    assert view["defaults"]["smoothing"]["torsional_shaping"] is True
    assert view["smoothing"]["torsional_shaping"] is True
    assert view["bounds"]["smoothing"]["torsional_shaping"] == {
        "nullable": False,
        "boolean": True,
    }
    assert "boolean" not in view["bounds"]["smoothing"]["filter"]
    assert view["torsional_bands"] is False  # no grid study: nothing to shape
    from models.dc_hires_spec import HiresLoadSettings

    assert (
        "torsional_shaping"
        not in D._encode(HiresLoadSettings(seed=1), SmoothingSettings(), False)[
            "smoothing"
        ]
    )
    off = D._encode(
        HiresLoadSettings(seed=1), SmoothingSettings(torsional_shaping=False), False
    )["smoothing"]
    assert off["torsional_shaping"] is False
    assert (
        D.parse({"load": {"seed": 1}, "smoothing": off})[1].torsional_shaping is False
    )


# -- the guards the mutant run pointed at -------------------------------------------------------------------------


def test_a_band_reaching_zero_hz_is_not_shapeable():
    assert "0 Hz" in L.shapeable(dict(BAND, f_lo_hz=0.0), DT)
    assert L.shapeable(BAND, DT) is None


def test_only_a_band_with_a_limit_that_can_be_built_is_shaped():
    sizes = [(DT, 12000)]
    for band in (
        dict(BAND, limit_mw=None),
        dict(BAND, f_lo_hz=0.0),
        dict(BAND, f_hi_hz=60.0),
    ):
        assert L.band_gate(band, sizes) is not None
    assert L.band_gate(BAND, sizes) is None
    # `_shape` shapes every band it is given: the choice is `band_gate`'s, made in `smooth_windows`
    load = _square(7.0, 4.0)
    assert not np.array_equal(L._shape(load.copy(), DT, [BAND]), load)


def _poc(load, bands):
    return _run(load, SmoothingSettings(filter="band"), bands).windows[0].poc_mw


@pytest.mark.parametrize(
    "band,state",
    [
        (dict(BAND, emt=True), "emt"),
        (dict(BAND, resonance_unread=True), "not_evaluated"),
        (dict(BAND, f_hi_hz=60.0), "not_evaluated"),  # above Nyquist: unresolved
        (dict(BAND, clearance_hz=0.001), "not_evaluated"),  # 120 s cannot resolve it
        (dict(BAND, basis="no_row", limit_mw=None), "not_evaluated"),
        (dict(BAND, basis="no_share", limit_mw=None), "pass"),
    ],
)
def test_a_band_the_rows_do_not_judge_is_not_shaped(band, state):
    """GK A (64) B2: the shaping and the rows share `band_gate`, so a band with no judged row leaves the PoC as
    the no-band run's."""
    load = _square(7.0, 4.0)
    run = _run(load, SmoothingSettings(filter="band"), [band])
    assert run.torsional[0]["state"] == state
    assert np.array_equal(run.windows[0].poc_mw, _poc(load, []))
    assert not np.array_equal(_poc(load, [BAND]), _poc(load, []))


def test_an_unread_resonance_reads_its_reason():
    assert L.band_gate(dict(BAND, resonance_unread=True), [(DT, 12000)]) == (
        "not_evaluated",
        L.RESONANCE_UNREAD,
    )
    # the row's reason is this module's sentence, never the grid study's fragment (UX 57), whatever the note
    sizes = [(DT, 12000)]
    assert L.band_gate(dict(BAND, resonance_unread=True, note="why"), sizes) == (
        "not_evaluated",
        L.RESONANCE_UNREAD,
    )
    assert L.band_gate(dict(BAND, emt=True, note=None), sizes) == (
        "emt",
        L.EMT_NEEDED,
    )


@pytest.mark.parametrize(
    "start,seconds",
    [
        (0.0, 5.0),
        (5.0, 5.0),
        (115.0, 5.0),
        (1.0, 2.0),  # G6: one segment T long, seen only with the T/4 step
    ],
)
def test_a_burst_reads_its_amplitude_wherever_it_sits(start, seconds):
    """GK A (64) B1: a 5 s burst of 4 MW at 7 Hz in a 120 s window reads 4 MW, at the window's start, inside it
    and flush with its end; a whole-window measure would dilute it to about 0.8 MW. A burst exactly T = 2 s long
    off the T grid reads 4 MW only because segments step by T/4 (a step of T reads about 2.6 MW)."""
    t = _t()
    on = (t >= start) & (t < start + seconds)
    x = 50.0 + np.where(on, 4.0 * np.sin(2 * np.pi * 7.0 * t), 0.0)
    assert L.band_amplitude(x, DT, 6.2, 8.2, 1.0) == pytest.approx(4.0, rel=0.05)


def test_the_segment_is_two_over_the_clearance():
    assert L.segment_samples(1.0, DT) == 200
    assert L.segment_samples(0.3, DT) == 667


@pytest.mark.parametrize("sizes", [[(DT, 100), (DT, 12000)], [(DT, 12000), (DT, 100)]])
def test_one_window_that_cannot_resolve_the_band_is_enough(sizes):
    """GK A (64) G2: the gate reads every window, the first one included."""
    state, why = L.band_gate(BAND, sizes)
    assert state == "not_evaluated" and "frequency resolution" in why


def test_rows_over_two_windows_where_only_the_first_is_too_short():
    long = _square(7.0, 4.0)
    run = L.smooth_windows(
        [
            dataclasses.replace(
                _window(long[:100]), snapshot=pd.Timestamp("2028-01-01 08:00")
            ),
            _window(long),
        ],
        SmoothingSettings(filter="band"),
        ramp_mw_per_min=FAST_RAMP,
        unit_efficiency=(0.95, 0.95),
        bands=[BAND],
    )
    (row,) = run.torsional
    assert row["state"] == "not_evaluated" and row["before_mw"] is None


def test_the_band_stop_starts_in_steady_state():
    flat = np.full(2000, 37.0)
    out = L._target(flat, DT, SmoothingSettings(filter="band"), None, [BAND])
    assert np.allclose(out, 37.0, atol=1e-9)


def test_a_row_reason_is_a_whole_sentence_without_setting_keys_or_study_fragments():
    """UX 57: the Expert table shows the reason as written. Pinned literally."""
    assert L.NOT_SHAPED == (
        "Shaping is switched off, so this band's oscillation reaches the connection point."
    )
    assert L.STILL_ABOVE == (
        "Even after shaping, the connection point still exceeds this band's limit. "
        "The ramp limit or the battery's charge recovery brings the oscillation back."
    )
    assert L.EMT_NEEDED == (
        "A sub-synchronous resonance lies close to this band, so a detailed (EMT) study is needed. "
        "This check cannot judge it."
    )
    for text in (
        L.NOT_SHAPED,
        L.STILL_ABOVE,
        L.EMT_NEEDED,
        L.NO_LIMIT_ROW,
        L.NO_SHARE,
        L.RESONANCE_UNREAD,
    ):
        assert text[0].isupper() and text.endswith(".")
        assert "torsional_shaping" not in text and "PoC" not in text
    why = L.resolvable(dict(BAND, clearance_hz=1.0), DT, 100)
    assert why.startswith("The load profile's frequency resolution (")
    assert why.endswith("Use a longer window.")
    assert L.shapeable(dict(BAND, f_lo_hz=0.0), DT) == (
        "This band reaches 0 Hz, so shaping cannot remove it."
    )


def test_a_band_with_no_study_row_reads_the_fixed_reason_not_the_studys_note():
    rows = _run(
        _square(7.0, 4.0),
        SmoothingSettings(cutoff_hz=0.05),
        [dict(BAND, machine="R", basis="no_row", limit_mw=None, note="no row here")],
    ).torsional
    assert rows[0]["reason"] == L.NO_LIMIT_ROW


def test_a_sourced_cut_looser_than_the_merged_one_is_not_named():
    t = _cur(_row("pass_shaped"), floor=8.0)

    def checks(p_sm):
        smoothing = {
            "name": "smoothing",
            "ok": p_sm >= 9.0,
            "lever": "cut",
            "cut": {"p_floor_mw": 9.0},
        }
        return [
            smoothing,
            slr._torsional(
                _n(), SimpleNamespace(torsional=t, envelope={}), {"p_sm": p_sm}
            ),
        ]

    first = _loop(checks)["rounds"][0]
    assert first["cuts_after"] == {"p_floor_mw": 9.0} and "cut_sources" not in first


def test_the_floors_and_the_torsional_rows_come_from_one_read_of_the_run(
    tmp_path, monkeypatch
):
    """Two reads could straddle a new run: the floors of one beside the rows of another (issue 77)."""
    from services.solver import load_smoothing_view as V

    _meta(tmp_path, [BAND])
    reads = []

    def manifest(*a, **k):
        reads.append(k)
        mw = float(len(reads))  # each read finds a newer run
        return (
            "current",
            {
                "digest": f"run {len(reads)}",
                "torsional": [_row("pass", reason="")],
                "requirements": [
                    {"id": "power_mw", "value": mw},
                    {"id": "energy_mwh", "value": mw},
                ],
            },
            None,
        )

    monkeypatch.setattr(V, "current_manifest", manifest)
    floors, torsional = S.project_smoothing(
        tmp_path, None, RAMP, timezone="Europe/Berlin"
    )
    assert reads == [{"timezone": "Europe/Berlin"}]
    assert floors == {"power_floor_mw": 1.0, "energy_floor_mwh": 1.0}
    assert (torsional["digest"], torsional["power_floor_mw"]) == ("run 1", 1.0)


def test_a_screen_that_failed_is_not_a_grid_study_without_bands(tmp_path):
    """The sizing loop's check reads "not evaluated"; the run's fingerprint keeps to `read_bands`."""
    from services import campus_electrical_service as ce

    assert TB.read_judged(tmp_path) == ([], None)
    TB.meta_path(tmp_path).parent.mkdir(parents=True)
    TB.meta_path(tmp_path).with_name(ce.SSTI_SCREENS_ERROR).write_text("{}")
    assert TB.read_judged(tmp_path) == (None, TB.SCREEN_FAILED)
    assert TB.read_bands(tmp_path) == ([], None)
    assert _torsional(tmp_path, None, RAMP, timezone=None) == {
        "state": "not_evaluated",
        "reason": TB.SCREEN_FAILED,
    }


def test_the_bands_are_read_before_the_run_is_judged(tmp_path, monkeypatch):
    """Bands replaced between the two reads: the run is judged against the later ones, so it reads stale. The
    other order would show the old run's rows as current beside bands they were not made on."""
    from services.solver import load_smoothing_view as V

    order = []
    monkeypatch.setattr(
        S, "read_judged", lambda d: order.append("bands") or ([BAND], None)
    )
    monkeypatch.setattr(
        V,
        "current_manifest",
        lambda *a, **k: order.append("run") or ("stale", None, "x"),
    )
    assert _torsional(tmp_path, None, RAMP, timezone=None)["state"] == "not_evaluated"
    assert order == ["bands", "run"]


@pytest.mark.parametrize("value", ["yes", "true", "off", 1, 0, 1.0, None])
def test_torsional_shaping_takes_only_true_or_false(value):
    with pytest.raises(ValueError, match="torsional_shaping"):
        SmoothingSettings(torsional_shaping=value)


@pytest.mark.parametrize("value", [True, False])
def test_torsional_shaping_reads_back_from_json(value):
    raw = SmoothingSettings(torsional_shaping=value).model_dump_json()
    assert SmoothingSettings.model_validate_json(raw).torsional_shaping is value
