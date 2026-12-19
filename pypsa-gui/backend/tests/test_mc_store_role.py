"""DC chain 73b: the adequacy Monte Carlo reads a split Store's battery role through `bess_roles.store_role`, the
reader the four-stage table and the sizing loop's BESS floor rows use (73), so one fleet has one role. A Store
flagged ``smoothing_tier`` with no ``eh_bess_role`` is load side there too: no hourly discharge credited, not a
missing supply of its pocket, and its derived role enters the MC fingerprint. StorageUnits keep `role_of`.
Also (GK A N1): the four-stage table refuses a split Store with a time-varying usable window by name.
"""

from __future__ import annotations

import hashlib
import types

import pandas as pd
import pypsa
import pytest

from services.adequacy import bess_four_stage as bfs
from services.solver import bess_roles as R
from services.solver.envelope_floors import tag_store
from services.solver.split_storage import migrate_storage_unit

NOTE = "bess: load-side BESS: no hourly discharge credited (ride-through is sub-hourly; issue 07)"


def _split(role=None, *, tier=False):
    """A split battery ``bess`` (Store + charger/discharger Links) beside a load and a generator."""
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "l", bus="ac", p_set=[1.0, 2.0, 1.5])
    n.add("Generator", "g", bus="ac", p_nom=10.0, marginal_cost=50.0)
    n.add("StorageUnit", "bess", bus="ac", carrier="battery", p_nom=2.0, max_hours=2.0)
    migrate_storage_unit(n, "bess")
    if role is not None:
        n.stores[R.COLUMN] = role
    if tier:
        tag_store(n, "bess", smoothing_tier=True)
    return n


# ── the storage walk (services.adequacy.mc) ──────────────────────────────────


@pytest.mark.parametrize(
    "role, tier, credited",
    [
        (None, False, True),
        (None, True, False),  # derived load side: the 73b change
        ("", True, False),
        ("generation_side", False, True),
        (
            "both",
            True,
            True,
        ),  # explicit wins; both takes smoothing, so no contradiction
        ("load_side", False, False),
        ("load_side", True, False),
    ],
)
def test_the_mc_walk_reads_the_store_role(role, tier, credited):
    from services.adequacy.mc import snapshot_inputs

    inp = snapshot_inputs(_split(role, tier=tier))
    assert ("bess" in [s.name for s in inp.storage]) is credited
    assert (NOTE in inp.storage_notes) is (not credited)


def test_a_storage_unit_keeps_role_of_and_its_tier_flag_is_not_read():
    """A StorageUnit has no smoothing_tier reading: an unset one stays credited."""
    from services.adequacy.mc import snapshot_inputs

    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2030-01-01", periods=3, freq="h"))
    n.add("Bus", "ac", carrier="AC")
    n.add("Load", "l", bus="ac", p_set=1.0)
    n.add("Generator", "g", bus="ac", p_nom=10.0)
    n.add("StorageUnit", "bess", bus="ac", carrier="battery", p_nom=2.0, max_hours=2.0)
    n.storage_units["smoothing_tier"] = 1.0
    assert "bess" in [s.name for s in snapshot_inputs(n).storage]


def test_the_mc_walk_refuses_a_contradiction_by_name():
    from services.adequacy.mc import snapshot_inputs

    with pytest.raises(
        ValueError,
        match="Store bess: eh_bess_role = 'generation_side' takes no smoothing",
    ):
        snapshot_inputs(_split("generation_side", tier=True))


def test_the_contradiction_is_a_store_role_error_and_an_unknown_role_is_not():
    """DC 73c: the contradiction has its own ValueError subclass, so the grid-side snapshot can refuse the study on
    it while its other refusals keep their scope note."""
    with pytest.raises(R.StoreRoleError, match="Store bess: .* takes no smoothing"):
        R.store_role_source(_split("generation_side", tier=True).stores, "bess")
    with pytest.raises(ValueError, match="not a battery role") as e:
        R.store_role_source(_split("bogus", tier=True).stores, "bess")
    assert not isinstance(e.value, R.StoreRoleError)


# ── the pocket's supply (services.adequacy.critical_feeders) ─────────────────


def _pocket_supply(n):
    from services.adequacy.critical_feeders import _carried_supply

    pocket = types.SimpleNamespace(pocket_buses=list(n.buses.index), feeders=[])
    n.stores.loc["bess", "e_nom"] = 4.0
    return _carried_supply(n, pocket, set(), set())


def test_a_derived_load_side_store_is_not_a_missing_pocket_supply():
    assert "bess" in _pocket_supply(_split())[2]
    assert "bess" not in _pocket_supply(_split(tier=True))[2]
    assert "bess" in _pocket_supply(_split("generation_side"))[2]


def test_the_pocket_supply_refuses_a_contradiction_by_name():
    with pytest.raises(ValueError, match="Store bess: .* takes no smoothing"):
        _pocket_supply(_split("generation_side", tier=True))


# ── the MC fingerprint (services.adequacy.portfolio) ─────────────────────────


#: master 002a9df2's `portfolio.network_fingerprint` on these networks (no role derived).
MASTER = {
    (
        None,
        False,
    ): "v2:c9d4488bdc3cfdb4c13a9c58aa8b6f3dc7e925ead0b19cc23e6ad1f6061465be",
    ("", False): "v2:c9d4488bdc3cfdb4c13a9c58aa8b6f3dc7e925ead0b19cc23e6ad1f6061465be",
    (
        "generation_side",
        False,
    ): "v2:a5f92beee1598fda9dbc97986febf541ab65ccb231adf49ee4f406f4f0f3a9dc",
    (
        "load_side",
        True,
    ): "v2:39c756d9c9e37232e5af46756133027abcf808fe0418426fba342d4fe470a79b",
    (
        "both",
        True,
    ): "v2:d00dd2e59a9946646c40c3046f45eeded6e62a75389ea174ea088cf0ea4a9b64",
}


def _derived_names(n):
    return [
        s for s in n.stores.index if R.store_role_source(n.stores, s)[1] == R.DERIVED
    ]


@pytest.mark.parametrize("role, tier", list(MASTER))
def test_the_fingerprint_is_masters_when_no_role_is_derived(role, tier):
    """Byte-equal to master: the derived block is appended only when a role is derived."""
    from services.adequacy.portfolio import network_fingerprint

    n = _split(role, tier=tier)
    assert not _derived_names(n)
    assert network_fingerprint(n) == MASTER[(role, tier)]


def test_a_derived_role_moves_the_fingerprint():
    from services.adequacy import portfolio

    flagged, plain = _split(tier=True), _split()
    assert _derived_names(flagged) == ["bess"]
    fp = portfolio.network_fingerprint(flagged)
    assert (
        fp != MASTER[(None, False)]
    )  # master hashed the flagged Store as the plain one
    flagged.stores[R.COLUMN] = (
        "load_side"  # the same role, now explicit: a different input, a different stamp
    )
    assert fp != portfolio.network_fingerprint(flagged)
    assert fp != portfolio.network_fingerprint(plain)


def test_the_derived_block_hashes_names_and_roles():
    from services.adequacy import portfolio

    h = hashlib.sha256()
    portfolio._derived_store_roles(_split(tier=True), h)
    want = hashlib.sha256()
    want.update(b"\x1dbess_roles_stores_derived")
    want.update(b"bess=load_side")
    assert h.digest() == want.digest()
    empty = hashlib.sha256()
    portfolio._derived_store_roles(_split(), empty)
    assert empty.digest() == hashlib.sha256().digest()


def test_the_fingerprint_does_not_raise_on_a_contradiction():
    """A hash names nothing: the contradiction is refused by the walk, not the stamp."""
    from services.adequacy import portfolio

    portfolio.network_fingerprint(_split("generation_side", tier=True))


# ── N1: a time-varying usable window is refused by name ──────────────────────


def _varying(col):
    n = _split("load_side")
    n.stores_t[col] = pd.DataFrame({"bess": [0.1, 0.2, 0.1]}, index=n.snapshots)
    return n


@pytest.mark.parametrize("col", ["e_min_pu", "e_max_pu"])
def test_the_table_refuses_a_time_varying_usable_window(col):
    with pytest.raises(
        bfs.BessFourStageError, match=f"Store bess: {col} is time-varying"
    ):
        bfs.units_from_network(_varying(col), {"charger:bess": 2.0, "store:bess": 4.0})


def test_a_static_window_and_an_unsized_store_are_read_as_before():
    n = _varying("e_min_pu")
    assert bfs.units_from_network(n, {}) == []  # not a solved split storage: not read
    units = bfs.units_from_network(
        _split("load_side"), {"charger:bess": 2.0, "store:bess": 4.0}
    )
    assert [(u.name, u.e_min_pu, u.e_max_pu) for u in units] == [("bess", 0.0, 1.0)]


@pytest.mark.parametrize("col", ["e_min_pu", "e_max_pu"])
def test_the_runner_names_the_refusal_in_its_check(col):
    from services.adequacy import sizing_loop_runner as slr
    from tests.test_sizing_loop_runner import _inputs

    n = _varying(col)
    sizes = {"charger:bess": 2.0, "store:bess": 4.0}
    check = slr._bess_check(n, _inputs(), {"cuts": {}}, sizes)
    assert check["skipped"] and check["note"].startswith("could not be checked: ")
    assert f"Store bess: {col} is time-varying" in check["note"]
    out = slr.bess_requirement(n, {"final": {"sizes": sizes}}, _inputs())
    assert (
        set(out) == {"refused"}
        and f"Store bess: {col} is time-varying" in out["refused"]
    )


# ── P1: readiness never contradicts the MC ────────────────────────────────────


def test_readiness_names_a_derived_store_and_still_asks_for_a_role():
    from services.adequacy.eh_readiness import _bess_roles

    r = _bess_roles(_split("", tier=True))
    assert r["missing"] == ["bess"] and r["derived"] == ["bess"]
    plain = _bess_roles(_split(""))
    assert plain["missing"] == ["bess"] and "derived" not in plain  # master's payload
    assert "derived" not in _bess_roles(
        _split("generation_side", tier=True)
    )  # contradiction: not derived
    assert _bess_roles(_split("load_side", tier=True))["missing"] == []


def test_readiness_names_a_contradicted_store_and_never_shows_its_role_as_set():
    """DC 73d: every engine refuses the contradiction by name, so readiness names it as a gap, never a set role."""
    from services.adequacy.eh_readiness import _bess_roles

    n = _split("generation_side", tier=True)
    n.add("StorageUnit", "ups", bus="ac", carrier="battery", p_nom=1.0, max_hours=1.0)
    n.storage_units[R.COLUMN] = "load_side"
    r = _bess_roles(n)
    assert r["units"] == {"bess": None, "ups": "load_side"}
    assert (
        r["missing"] == ["bess"]
        and r["contradicted"] == ["bess"]
        and "derived" not in r
    )
    # master's payload otherwise, byte for byte (literals read off master's _bess_roles)
    assert _bess_roles(_split("generation_side")) == {
        "units": {"bess": "generation_side"},
        "missing": [],
        "flagged": [],
    }
    assert _bess_roles(_split("both", tier=True)) == {
        "units": {"bess": "both"},
        "missing": [],
        "flagged": [],
    }
    assert _bess_roles(_split("", tier=True)) == {
        "units": {"bess": None},
        "missing": ["bess"],
        "flagged": [],
        "derived": ["bess"],
    }
    assert _bess_roles(_split("")) == {
        "units": {"bess": None},
        "missing": ["bess"],
        "flagged": [],
    }
    # a stale unknown value keeps today's None/missing path, never contradicted
    assert _bess_roles(_split("bogus", tier=True)) == {
        "units": {"bess": None},
        "missing": ["bess"],
        "flagged": [],
    }


def test_readiness_reads_a_storage_unit_battery_by_its_own_layout():
    """An unset StorageUnit battery is never derived, even beside a flagged Store of the same name's column."""
    from services.adequacy.eh_readiness import _bess_roles

    n = _split("", tier=True)
    n.add(
        "StorageUnit", "su_bess", bus="ac", carrier="battery", p_nom=1.0, max_hours=1.0
    )
    n.storage_units[R.COLUMN] = ""
    r = _bess_roles(n)
    assert set(r["missing"]) == {"bess", "su_bess"} and r["derived"] == ["bess"]
