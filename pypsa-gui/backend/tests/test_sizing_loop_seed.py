"""DC 32 (`.scratch/dc-template-study-chain/issues/32-chain-feedback-driver.md`, GK A F6): `run_sizing_loop`
takes `initial_cuts`, the cuts the chain feedback driver carries into a round. With no seed (None or {}) the
result is byte-identical to master's: each scenario's result is hashed and compared with the hash computed on
master before the change (not the same code run twice). A seed goes through `merge_cuts`, so an unknown or
non-finite key raises its error, and a seeded key is held from round 1."""

from __future__ import annotations

import hashlib
import json

import pytest

from services.adequacy.sizing_loop import run_sizing_loop

TIMES = ("seconds", "solve_s", "forward_s")


def _ok(cost, **sizes):
    return {
        "status": "ok",
        "condition": "optimal",
        "cost_eur": float(cost),
        "sizes": dict(sizes),
    }


def _check(name, ok, *, lever="cut", cut=None, **kw):
    return {"name": name, "ok": ok, "lever": lever, "cut": cut or {}, **kw}


def _scrub(obj):
    """The result without its wall-clock fields, which differ run to run."""
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items() if k not in TIMES}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    return obj


def _digest(out) -> str:
    return hashlib.sha256(
        json.dumps(_scrub(out), sort_keys=True, default=repr).encode()
    ).hexdigest()


def _accumulating(**kw):
    """Cuts accumulate over three rounds, a library size rounds up and freezes, and a full-year pass confirms."""

    def solve(state):
        return _ok(
            100.0 + 0.5 * len(state["cuts"]), p=40.0 + len(state["cuts"]), t=30.0
        )

    rounds = [
        [
            _check("ramp", False, cut={"p_floor_mw": 40.0}),
            _check("tx", True, library={"t": 40.0}),
        ],
        [
            _check("ramp", True),
            _check("pst", False, cut={"pst_rhs_mva": 5.0}),
            _check("tx", True),
        ],
        [_check("ramp", True), _check("pst", True), _check("tx", True)],
    ]
    return run_sizing_loop(
        solve,
        lambda r, s: rounds[min(s["round"], 3) - 1],
        final_solve=lambda s: _ok(101.5, p=42.0, t=40.0),
        **kw,
    )


def _falling(**kw):
    """The LP cost falls between rounds (warned), then the loop converges."""
    solves = [_ok(100.0, p=1.0), _ok(99.0, p=1.0)]
    checks = [[_check("pst", False, cut={"pst_rhs_mva": 5.0})], [_check("pst", True)]]
    return run_sizing_loop(
        lambda s: solves[s["round"] - 1], lambda r, s: checks[s["round"] - 1], **kw
    )


def _stale(**kw):
    """A failing check whose cut is no tighter: not converged."""
    return run_sizing_loop(
        lambda s: _ok(10.0, p=1.0),
        lambda r, s: [_check("ramp", False, cut={"p_floor_mw": 5.0})],
        **kw,
    )


SCENARIOS = {"accumulating": _accumulating, "falling": _falling, "stale": _stale}
# Computed on master 9f814b6d, before `initial_cuts` existed (GK A F6).
MASTER = {
    "accumulating": "b65a4719b50ca29e2047f37244e65f008214969de2cfc58f405f69d8a23c70dc",
    "falling": "263b295a9097ee9a15e1a7fe1f4367660fea1d4e9f610ce3016417b17270c889",
    "stale": "fe6cbb5ebc03cc53df7cafdf7fdc5bb540e69c4e0e122bf84a69cea2088deeba",
}


@pytest.mark.parametrize("name", sorted(SCENARIOS))
@pytest.mark.parametrize("seed", ["absent", None, {}])
def test_no_seed_is_byte_identical_to_master(name, seed):
    kw = {} if seed == "absent" else {"initial_cuts": seed}
    out = SCENARIOS[name](**kw)
    if name == "falling":
        # The warning's words changed since; everything else is still master's, byte for byte.
        assert out["warnings"] == [
            "The cost fell from 100 to 99 EUR a year in round 2, which should not happen: a limit may have been "
            "lost. Don't rely on this row."
        ]
        out["warnings"][0] = (
            "round 2: LP cost fell from 100 to 99; cuts only shrink the feasible set, so a cut was lost"
        )
    assert _digest(out) == MASTER[name]


def test_a_seeded_cut_is_held_from_round_one_and_never_loosened():
    seen = []

    def solve(state):
        seen.append(dict(state["cuts"]))
        return _ok(100.0, p=1.0)

    checks = [[_check("ramp", False, cut={"p_floor_mw": 30.0})], [_check("ramp", True)]]
    out = run_sizing_loop(
        solve,
        lambda r, s: checks[s["round"] - 1],
        initial_cuts={"p_floor_mw": 40.0, "import_cap_mw": 50.0},
    )
    assert seen[0] == {"p_floor_mw": 40.0, "import_cap_mw": 50.0}
    assert out["rounds"][0]["cuts"] == {"p_floor_mw": 40.0, "import_cap_mw": 50.0}
    # A looser floor (30 < 40) proposed by a failing check leaves the seed; it is stale, so not converged.
    assert out["cuts"]["p_floor_mw"] == 40.0
    assert out["status"] == "not_converged"
    assert out["seeded"] == {"p_floor_mw": 40.0, "import_cap_mw": 50.0}


def test_a_seed_is_tightened_by_a_tighter_check_cut():
    checks = [[_check("ramp", False, cut={"p_floor_mw": 45.0})], [_check("ramp", True)]]
    out = run_sizing_loop(
        lambda s: _ok(100.0, p=1.0),
        lambda r, s: checks[s["round"] - 1],
        initial_cuts={"p_floor_mw": 40.0},
    )
    assert out["status"] == "converged" and out["cuts"] == {"p_floor_mw": 45.0}
    assert out["seeded"] == {"p_floor_mw": 40.0}


@pytest.mark.parametrize("seed", [None, {}])
def test_no_seed_echoes_no_seeded_key(seed):
    assert "seeded" not in _falling(initial_cuts=seed)


@pytest.mark.parametrize(
    "bad, words",
    [
        ({"not_a_cut": 1.0}, "unknown sizing cut"),
        ({"p_floor_mw": float("nan")}, "must be finite"),
        ({"import_cap_mw": float("inf")}, "must be finite"),
    ],
)
def test_an_unknown_or_non_finite_seed_raises_the_modules_error(bad, words):
    with pytest.raises(ValueError, match=words):
        run_sizing_loop(lambda s: _ok(1.0), lambda r, s: [], initial_cuts=bad)
