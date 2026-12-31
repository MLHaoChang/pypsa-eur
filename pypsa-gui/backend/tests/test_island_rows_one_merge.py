"""The island rows are built with one merge per row and each battery's
headroom share once (speed only): on every template that ships island rows the
LP is the one a chain of ``+`` gives, entry by entry, and on the single-year
ones so are the objective and the dispatch (the same LP on the staged ones)."""

from __future__ import annotations

import copy
import functools
import operator
import pathlib
import sys

import numpy as np
import pandas as pd
import pypsa
import pytest

from services.adequacy import island_config as IC
from services.solver import island as I
from tests.test_island_rows import _BESS, _a, _genset, _seamless

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parents[1] / "project_templates")
)
import eh_templates as T  # noqa: E402

SINGLE_YEAR = [t for t in sorted(T.ISLAND_CONFIG) if not t.endswith("_staged")]


def _chain(terms):
    return functools.reduce(operator.add, terms)


def _add_rebuilding(self, other, sign=1.0):
    self.terms += [t * sign for t in other.terms]
    self.const = self.const + sign * other.const
    return self


def _as_chains(monkeypatch):
    monkeypatch.setattr(I, "_total", _chain)
    monkeypatch.setattr(I._Lin, "add", _add_rebuilding)


def _variants(tid):
    """The shipped island data with a cut of each kind and the seamless rows,
    and, where the template ships pickup blocks, with ``ups_bridged`` alone
    (as shipped) and beside them."""
    raw = T.ISLAND_CONFIG[tid]
    blocks = "pickup_blocks" in raw["requirements"]
    if blocks:
        yield IC.validate(copy.deepcopy(raw))
    more = copy.deepcopy(raw)
    more["requirements"]["scenarios"] = [
        "planned",
        "seamless",
        *(["ups_bridged"] if blocks else []),
    ]
    island = IC.validate(more)
    first = T.BUILDERS[tid]().snapshots[0]
    period = first[0] if isinstance(first, tuple) else first.year
    island["cuts"] = [
        {
            "kind": kind,
            "scenario": "seamless",
            "period": int(period),
            "hour": 3,
            "required": 1e-3,
        }
        for kind in I.CUT_KINDS
    ]
    yield island


def _build(n, island, **kw):
    with I.linearised_uc(n, island) as uc:
        n.optimize.create_model(
            multi_investment_periods=isinstance(n.snapshots, pd.MultiIndex), **uc
        )
        return n, I.add_island_rows(n, n.snapshots, island, **kw)


def _lp(tid, island):
    return _build(T.BUILDERS[tid](), island)


def _entries(m):
    """Every array of the LP, in the order it goes to the solver, and the
    island rows as built (their terms in order)."""
    M = m.matrices
    A = M.A.tocsc()
    out = {
        "indptr": A.indptr,
        "indices": A.indices,
        "data": A.data,
        "b": M.b,
        "c": M.c,
        "lb": M.lb,
        "ub": M.ub,
        "sense": M.sense,
        "vlabels": M.vlabels,
        "clabels": M.clabels,
    }
    for name in m.constraints:
        if name.startswith("Island-"):
            c = m.constraints[name]
            out.update(
                {
                    f"{name}.{k}": getattr(c, k).values
                    for k in ("vars", "coeffs", "rhs", "labels")
                }
            )
    return out


@pytest.mark.parametrize("tid", sorted(T.ISLAND_CONFIG))
def test_the_lp_is_the_one_a_chain_of_additions_gives(monkeypatch, tid):
    for island in _variants(tid):
        n, facts = _lp(tid, island)
        with monkeypatch.context() as m:
            _as_chains(m)
            ref_n, ref_facts = _lp(tid, island)
        assert facts == ref_facts and facts["instant"]["rows"]
        assert facts["cuts"]["applied"] or not island.get("cuts")
        got, ref = _entries(n.model), _entries(ref_n.model)
        assert got.keys() == ref.keys()
        for key in ref:
            np.testing.assert_array_equal(got[key], ref[key], err_msg=f"{tid} {key}")


@pytest.mark.parametrize("tid", SINGLE_YEAR)
def test_the_objective_and_the_dispatch_are_the_same(monkeypatch, tid):
    def solved():
        n = T.BUILDERS[tid]()
        status = n.optimize(
            solver_name="highs",
            extra_functionality=I.island_extra_functionality(
                IC.validate(copy.deepcopy(T.ISLAND_CONFIG[tid]))
            ),
        )
        assert status == ("ok", "optimal")
        return n

    n = solved()
    _as_chains(monkeypatch)
    ref = solved()
    assert n.objective == ref.objective
    for frame, attr in (
        ("generators_t", "p"),
        ("links_t", "p0"),
        ("storage_units_t", "p"),
        ("storage_units_t", "state_of_charge"),
        ("stores_t", "e"),
    ):
        pd.testing.assert_frame_equal(
            getattr(n, frame)[attr], getattr(ref, frame)[attr], check_exact=True
        )
    for frame in ("generators", "links", "storage_units"):
        pd.testing.assert_series_equal(
            getattr(n, frame).p_nom_opt, getattr(ref, frame).p_nom_opt, check_exact=True
        )


# ── a site with three grid-forming batteries ───────────────────────────────

#: Fixed ratings in MW; ``b`` is sizable unless ``sizable`` is False.
BATTERIES = {"a": 5.0, "b": 7.0, "c": 3.0}
GENSETS = {"g1": 6.0, "g2": 4.0}


def _site(*, periods=(), sizable=True, gensets=()):
    n = pypsa.Network()
    hours = pd.date_range("2030-01-01", periods=4, freq="h")
    if periods:
        n.set_snapshots(
            pd.MultiIndex.from_product([periods, hours], names=["period", "timestep"])
        )
        n.set_investment_periods(list(periods))
    else:
        n.set_snapshots(hours)
    n.add("Bus", ["grid", "site"])
    n.add("Generator", "supply", bus="grid", p_nom=100.0, marginal_cost=10.0)
    n.add("Link", "imp", bus0="grid", bus1="site", p_nom=100.0, efficiency=0.98)
    n.links["eh_role"] = "grid_import"
    n.add("Load", "crit", bus="site", p_set=2.0)
    for g in gensets:
        n.add("Generator", g, bus="site", p_nom=GENSETS[g], marginal_cost=1000.0)
    for s, mw in BATTERIES.items():
        size = (
            {"p_nom_extendable": True, "capital_cost": 100.0}
            if sizable and s == "b"
            else {"p_nom": mw}
        )
        n.add(
            "StorageUnit",
            s,
            bus="site",
            max_hours=4.0,
            cyclic_state_of_charge=True,
            **size,
        )
    return n


def _site_island(*, gensets=(), uc=False, **kw):
    units = {
        "crit": {"kind": "load", "critical": True},
        **{s: dict(_BESS) for s in BATTERIES},
    }
    units.update({g: _genset(p_min_pu=_a(0.3)) for g in gensets})
    island = _seamless(units, **kw)
    if uc:
        island["requirements"]["linearised_uc"] = True
    return island


def _by_chain(monkeypatch, build):
    """``build()`` as built, and with the chain and the multiplying ``add``."""

    def outcome():
        try:
            n, facts = build()
        except I.IslandRefusal as exc:
            return str(exc), exc.row, exc.short
        return _entries(n.model), facts

    got = outcome()
    with monkeypatch.context() as m:
        _as_chains(m)
        return got, outcome()


def _assert_same(got, ref):
    assert got[1] == ref[1] and got[0].keys() == ref[0].keys()
    for key in ref[0]:
        np.testing.assert_array_equal(got[0][key], ref[0][key], err_msg=key)


def test_committed_gensets_give_the_same_lp(monkeypatch):
    gensets = tuple(GENSETS)
    got, ref = _by_chain(
        monkeypatch,
        lambda: _build(_site(gensets=gensets), _site_island(gensets=gensets, uc=True)),
    )
    assert got[1]["uc"]["committed"] == list(gensets)
    _assert_same(got, ref)


def test_fixed_sizes_only_give_the_same_lp(monkeypatch):
    got, ref = _by_chain(
        monkeypatch, lambda: _build(_site(sizable=False), _site_island(), check=True)
    )
    assert "skipped" not in got[1]
    _assert_same(got, ref)


def test_a_given_step_gives_the_same_lp(monkeypatch):
    got, ref = _by_chain(
        monkeypatch, lambda: _build(_site(), _site_island(), delta_p_plus=1.5)
    )
    assert "Island-step-up" not in {k.split(".")[0] for k in got[0]}
    _assert_same(got, ref)


def test_a_row_without_a_variable_refuses_with_the_same_text(monkeypatch):
    """15 MW of fixed grid-forming storage cannot carry 2 MW at a margin of 9."""
    got, ref = _by_chain(
        monkeypatch,
        lambda: _build(_site(sizable=False), _site_island(margin=9.0), check=True),
    )
    assert got == ref
    assert (
        got[0].startswith("grid-forming MVA in the steady island")
        and "Nothing this solve can size adds to it" in got[0]
    )


# ── each battery's share of the headroom, against the model's variables ────


def _row_terms(m, name):
    """``[({variable label: coefficient}, right side)]`` per snapshot."""
    c = m.constraints[name]
    vs, cs = (
        getattr(c, k).transpose("snapshot", "_term").values for k in ("vars", "coeffs")
    )
    out = []
    for v, k, rhs in zip(vs, cs, np.broadcast_to(c.rhs.values, len(vs))):
        terms = {}
        for label, coef in zip(v, k):
            if label != -1:
                terms[int(label)] = terms.get(int(label), 0.0) + float(coef)
        out.append((terms, float(rhs)))
    return out


def _expected(m, sns_p, batteries, sign, extra=()):
    """The same from the variables themselves: p_nom + sign·(p_dispatch −
    p_store) over ``batteries``, plus ``extra`` ``[(variable, name, coef)]``."""
    out = []
    for t in sns_p:
        terms, fixed = {}, 0.0
        wanted = list(extra)
        for s in batteries:
            if s == "b":
                label = int(m.variables["StorageUnit-p_nom"].labels.sel(name=s))
                terms[label] = terms.get(label, 0.0) + 1.0
            else:
                fixed += BATTERIES[s]
            wanted += [
                ("StorageUnit-p_dispatch", s, sign),
                ("StorageUnit-p_store", s, -sign),
            ]
        for var, name, coef in wanted:
            labels = m.variables[var].labels
            label = int(
                (labels if name is None else labels.sel(name=name)).sel(snapshot=t)
            )
            terms[label] = terms.get(label, 0.0) + coef
        out.append((terms, fixed))
    return out


@pytest.mark.parametrize("periods", [(), (2030, 2040)], ids=["one_year", "two_periods"])
def test_each_headroom_row_holds_its_own_batteries_in_its_own_period(periods):
    n, _ = _build(_site(periods=periods), _site_island(), delta_p_plus=1.5)
    m, everyone = n.model, list(BATTERIES)

    def check_given(row, side, sns_p, others, lost, sign):
        """The row of a trip: what each of the others has given, against the power that is lost."""
        got = _row_terms(m, row)
        for t, (terms, rhs) in zip(sns_p, got, strict=True):
            want = {
                int(
                    m.variables[f"Island-settled-{side}-{s}{tag}"].labels.sel(
                        snapshot=t
                    )
                ): 1.0
                for s in others
            }
            for var, k in (
                ("StorageUnit-p_dispatch", -sign),
                ("StorageUnit-p_store", sign),
            ):
                want[int(m.variables[var].labels.sel(name=lost).sel(snapshot=t))] = k
            assert terms == want and rhs == 0.0, row

    def check(name, sns_p, batteries, sign, need=0.0, extra=()):
        got, want = _row_terms(m, name), _expected(m, sns_p, batteries, sign, extra)
        assert len(got) == len(sns_p)
        for (terms, rhs), (want_terms, fixed) in zip(got, want):
            assert terms == want_terms, name
            assert rhs == need - fixed, name

    for period, sns_p in I._periods(n.snapshots):
        tag = "" if period is None else f"-{period}"
        check(f"Island-headroom-up{tag}", sns_p, everyone, -1.0, need=1.5)
        check(
            f"Island-headroom-down{tag}",
            sns_p,
            everyone,
            1.0,
            extra=[("Link-p", "imp", 0.98)],
        )
        for s in everyone:
            others = [x for x in everyone if x != s]
            check_given(f"Island-n1-up-{s}{tag}", "up", sns_p, others, s, 1.0)
            check_given(f"Island-n1-down-{s}{tag}", "down", sns_p, others, s, -1.0)
            # what a battery gives is held under its own share of the headroom
            for side, sign in (("up", -1.0), ("down", 1.0)):
                name = f"Island-settled-{side}-{s}{tag}"
                check(name, sns_p, [s], sign, extra=[(name, None, -1.0)])
