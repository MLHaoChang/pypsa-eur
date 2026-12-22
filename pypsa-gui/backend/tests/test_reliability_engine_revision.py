# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""F8 of E4-02 / E4-03: an energy-hub study stored before the Monte Carlo was
corrected reads out of date, unless its network proves the figures the same."""

import types

import pandas as pd
import pypsa
import pytest

from services import dirty_state, study_state
from services.adequacy import engine_revision as R


def _net(p_nom=100.0, freq="h", rate=0.05, **gen):
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=8, freq=freq))
    n.add("Bus", "b", carrier="AC")
    n.add("Bus", "c", carrier="AC")
    n.add("Load", "l", bus="b", p_set=50.5)
    n.add(
        "Generator", "g", bus="b", p_nom=p_nom, carrier="genset",
        outage_rate_value=rate, outage_rate_basis="FOR", mttr_hours=50.0, **gen,
    )  # fmt: skip
    # A fractional size without outage data was never summed in 32 bit.
    n.add("Generator", "sun", bus="b", p_nom=33.3, carrier="none")
    return n


def _record(**kw):
    return {
        "study": "eh_study", "status": "done", "network_revision": 0,
        "project_dir": None, "sidecar_digests": {}, "report": {"mc_lole_h": 1.0}, **kw,
    }  # fmt: skip


def test_a_whole_mw_hourly_network_spares_the_record():
    assert R.outdated(_record(), _net()) is False
    half = pd.Series([1.0, 0.5] * 4, index=_net().snapshots)
    assert R.outdated(_record(), _net(p_max_pu=half)) is False
    solved = _net()
    solved.generators["p_nom_opt"] = solved.generators["p_nom"]
    assert R.outdated(_record(), solved) is False


@pytest.mark.parametrize(
    "net",
    [
        lambda: None,
        lambda: object(),  # unreadable
        lambda: _net(freq="3h"),
        lambda: _net(p_nom=33.3),
        lambda: _net(p_nom=33.3, rate=0.0),  # never fails, still summed
        lambda: _net(p_max_pu=0.333),
        lambda: _net(p_max_pu=pd.Series([1.0] * 7 + [0.333], index=_net().snapshots)),
        lambda: _net(p_nom_extendable=True),
    ],
)
def test_any_doubt_marks_it(net):
    assert R.outdated(_record(), net()) is True


def test_a_solved_size_that_differs_marks_it():
    n = _net()
    n.generators.loc["g", "p_nom_opt"] = 99.5
    assert R.outdated(_record(), n) is True


def test_a_link_with_outage_data_marks_it():
    n = _net()
    n.add("Link", "imp", bus0="c", bus1="b", p_nom=100.0, carrier="x",
          outage_rate_value=0.01, outage_rate_basis="FOR", mttr_hours=5.0)  # fmt: skip
    assert R.outdated(_record(), n) is True


def test_the_step_is_read_per_period():
    # 8 h of one period then 8 h of the next: no step is longer than 1 h.
    n = _net()
    t = pd.date_range("2030-01-01", periods=4, freq="h")
    n.set_snapshots(pd.MultiIndex.from_product([[2030, 2040], t]))
    assert R.outdated(_record(), n) is False


@pytest.mark.parametrize(
    "record",
    [
        None,
        {"study": "margin_loop", "report": {"mc_lole_h": 1.0}},
        _record(**{R.ENGINE_KEY: R.ENGINE_REVISION}),
        _record(report=None),
        _record(report={"mc_lole_h": None}),
        _record(report={"pipeline": {"stages": [
            {"stage": "mc_certify", "status": "skipped"},
            {"stage": "ens_solve", "status": "run"}]}}),
    ],
)  # fmt: skip
def test_a_record_without_old_monte_carlo_figures_is_left_alone(record):
    assert R.outdated(record, None) is False


@pytest.mark.parametrize("made_with", [None, 1, "2"])
@pytest.mark.parametrize(
    "report",
    [{"mc_lole_h": 0.0}, {"pipeline": {"stages": [{"stage": "front", "status": "run"}]}}],
)
def test_an_older_or_unreadable_stamp_is_old(made_with, report):
    rec = _record(report=report, **{R.ENGINE_KEY: made_with})
    assert R.outdated(rec, _net(p_nom=33.3)) is True


@pytest.fixture
def open_project(monkeypatch):
    """A project at revision 0 whose network is ``ctx.network``."""
    ctx = types.SimpleNamespace(network=_net(p_nom=33.3), network_revision=0,
                                storage_dir=None)  # fmt: skip
    monkeypatch.setattr(study_state, "_active_context", lambda: ctx)
    monkeypatch.setattr(dirty_state, "_active", lambda: ctx)
    return ctx


def test_edited_since_reads_the_mark(open_project):
    rec = _record()
    assert study_state.edited_since(rec) is True
    assert study_state.out_of_date_reason(rec) == {"out_of_date_reason": R.REASON}
    # Another project's record without its network proves nothing; with it, it may.
    assert study_state.edited_since(rec, revision=0) is True
    ctx = types.SimpleNamespace(network=_net(), storage_dir=None)
    assert study_state.edited_since(rec, revision=0, ctx=ctx) is False
    # The open project's own network can prove it too.
    open_project.network = _net()
    assert study_state.edited_since(rec) is False
    assert study_state.out_of_date_reason(rec) == {}


def test_a_new_record_is_current(open_project):
    rec = _record(**{R.ENGINE_KEY: R.ENGINE_REVISION})
    assert study_state.edited_since(rec) is False
    assert study_state.out_of_date_reason(rec) == {}


def test_an_edit_keeps_its_own_words(open_project, monkeypatch):
    rec = _record()
    open_project.network_revision = 1
    assert study_state.edited_since(rec) is True
    assert study_state.out_of_date_reason(rec) == {}
    open_project.network_revision = 0
    monkeypatch.setattr(study_state, "_eh_sidecars_changed", lambda _r: True)
    assert study_state.out_of_date_reason(rec) == {}


def test_a_record_without_a_basis_still_reads_the_mark(open_project, monkeypatch):
    monkeypatch.setattr(study_state, "_eh_sidecars_changed", lambda _r: None)
    assert study_state.edited_since(_record()) is True
    new = _record(**{R.ENGINE_KEY: R.ENGINE_REVISION})
    assert study_state.edited_since(new) is None


def test_the_review_carries_the_reason():
    from services.adequacy import eh_review

    rep = {"archetype": "x"}
    for reason in ({}, {"out_of_date_reason": R.REASON}):
        rec = _record(report=rep, edited_since_study=True, **reason)
        out = eh_review.review_latest({}, rec)
        assert out.get("out_of_date_reason") == reason.get("out_of_date_reason")
