"""FP-OLD-1: the solve input fingerprint's ordered, versioned recipes, and the helper that accepts a recorded
fingerprint written under any of them (`workflow_tools.INPUT_RECIPES`, `matching_input_fingerprint`).

The v1 digests come from `tests/fixtures/input_fingerprint_v1/`, written once on master 3a7de539 before the
recipe list existed; the folder is never edited (MASTER-FIXTURE-IMMUTABLE-1)."""

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from services import workflow_tools as W
from tests.fixtures.input_fingerprint_v1 import make_fixture as V1

BACKEND = Path(__file__).resolve().parents[1]
PINNED = json.loads((V1.HERE / "digests.json").read_text())


def fixture_ctx():
    n, config, user_ts = V1.load()
    return types.SimpleNamespace(
        network=n,
        solver_state={"solver_config": config},
        user_ts=user_ts,
        storage_dir=None,
    )


def newer_recipe(monkeypatch, version=99, narrows_previous=True):
    """Put a test-only recipe in front of the real ones; it moves every digest (its config line differs) and
    hashes no new input."""
    recipe = W.InputRecipe(
        version,
        lambda cfg: {**W.INPUT_RECIPES[-1].config(cfg), "test-recipe": version},
        W._keep_every_series,
        narrows_previous,
    )
    monkeypatch.setattr(W, "INPUT_RECIPES", (recipe, *W.INPUT_RECIPES))
    return recipe


def test_v1_is_the_oldest_recipe_and_reproduces_the_master_fixture():
    assert W.INPUT_RECIPES[-1].version == 1
    versions = [r.version for r in W.INPUT_RECIPES]
    assert versions == sorted(set(versions), reverse=True)
    digests = W._input_digests(fixture_ctx(), (False, True), W.INPUT_RECIPES)
    assert (digests[(False, 1)], digests[(True, 1)]) == (
        PINNED["plain"],
        PINNED["exact"],
    )


def test_v1_reproduces_the_master_fixture_in_a_fresh_process():
    code = (
        "import json, types; from services import workflow_tools as W; "
        "from tests.test_input_recipes import fixture_ctx; "
        "d = W._input_digests(fixture_ctx(), (False, True), W.INPUT_RECIPES); "
        "print(json.dumps([d[(False, 1)], d[(True, 1)]]))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout.strip().splitlines()[-1]) == [
        PINNED["plain"],
        PINNED["exact"],
    ]


def test_the_fixture_is_unedited():
    """Its files' bytes as committed with the fixture; a recipe change adds a recipe, never edits these."""
    import hashlib

    got = {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        for p in sorted(V1.HERE.iterdir())
        if p.suffix in {".json", ".nc"}
    }
    assert got.keys() == {"config.json", "digests.json", "user_ts.json", "network.nc"}
    assert (
        got["digests.json"] == FIXTURE_DIGESTS_SHA
        and got["config.json"] == FIXTURE_CONFIG_SHA
        and got["user_ts.json"] == FIXTURE_USER_TS_SHA
    )


@pytest.mark.parametrize("exact", [False, True])
def test_a_v1_stamp_stays_current_under_a_newer_recipe(monkeypatch, exact):
    ctx = fixture_ctx()
    recorded = PINNED["exact" if exact else "plain"]
    newer_recipe(monkeypatch)
    newest = W._network_input_fingerprint(ctx, exact=exact)
    assert newest != recorded
    assert W.matching_input_fingerprint(ctx, recorded, exact=exact) == recorded


@pytest.mark.parametrize("exact", [False, True])
def test_an_input_edit_is_stale_under_every_recipe(monkeypatch, exact):
    ctx = fixture_ctx()
    recorded = PINNED["exact" if exact else "plain"]
    newer_recipe(monkeypatch)
    ctx.network.generators.loc["gt", "marginal_cost"] = 56.0
    got = W.matching_input_fingerprint(ctx, recorded, exact=exact)
    assert got != recorded and got == W._network_input_fingerprint(ctx, exact=exact)


def test_no_record_or_a_foreign_one_gets_the_newest(monkeypatch):
    ctx = fixture_ctx()
    newer_recipe(monkeypatch)
    newest = W._network_input_fingerprint(ctx)
    assert W.matching_input_fingerprint(ctx, None) == newest
    assert W.matching_input_fingerprint(ctx, "0" * 64) == newest
    # The other form's v1 digest is not this form's.
    assert W.matching_input_fingerprint(ctx, PINNED["exact"]) == newest


def test_one_walk_hashes_every_vouching_recipe(monkeypatch):
    """GK B (2): one code path, one walk, whether the stamp is the newest recipe's, an older one's or neither."""
    ctx = fixture_ctx()
    newer_recipe(monkeypatch)
    newest = W._network_input_fingerprint(ctx)
    calls = []
    real = W._walk_digests
    monkeypatch.setattr(
        W,
        "_walk_digests",
        lambda c, forms, *rest: calls.append((forms, *rest)) or real(c, forms, *rest),
    )
    for recorded, got in (
        (newest, newest),
        (PINNED["plain"], PINNED["plain"]),
        ("0" * 64, newest),
    ):
        calls.clear()
        assert W.matching_input_fingerprint(ctx, recorded) == got
        assert calls == [((False,), W.vouching_recipes())]


def test_one_input_walk_serves_both_forms_with_every_recipe(monkeypatch):
    ctx = fixture_ctx()
    newer_recipe(monkeypatch)
    calls = []
    real = W._walk_digests
    monkeypatch.setattr(
        W,
        "_walk_digests",
        lambda c, forms, *rest: calls.append(forms) or real(c, forms, *rest),
    )
    with W.one_input_walk():
        got = (
            W.matching_input_fingerprint(ctx, PINNED["plain"]),
            W.matching_input_fingerprint(ctx, PINNED["exact"], exact=True),
        )
    assert got == (PINNED["plain"], PINNED["exact"]) and calls == [(False, True)]


def test_each_recipe_judges_each_series_once(monkeypatch):
    """B5: one judgement per entry per recipe, whatever the number of forms."""
    ctx = fixture_ctx()
    judged = []
    recipe = W.InputRecipe(
        99,
        W.INPUT_RECIPES[-1].config,
        lambda n, key, s: judged.append(key) or True,
        True,
    )
    W._input_digests(ctx, (False, True), (recipe,))
    assert sorted(judged) == sorted(ctx.user_ts)


def test_the_newest_recipe_is_the_fingerprint(monkeypatch):
    ctx = fixture_ctx()
    recipe = newer_recipe(monkeypatch)
    for exact in (False, True):
        assert (
            W._network_input_fingerprint(ctx, exact=exact)
            == W._input_digests(ctx, (exact,), W.INPUT_RECIPES)[(exact, recipe.version)]
        )


# sha256[:16] of the fixture's text files as committed (network.nc's bytes carry a write time).
FIXTURE_DIGESTS_SHA = "3330012e4c522827"
FIXTURE_CONFIG_SHA = "4cc87edb6165b4ae"
FIXTURE_USER_TS_SHA = "2da1cd08701aa455"


def widening_recipe(monkeypatch):
    """A test-only newest recipe that hashes an input v1 does not (`target_lole_h`, a goal field v1 drops,
    W3b-R): it cuts the chain."""

    def config(cfg):
        return {**W.INPUT_RECIPES[-1].config(cfg), "watched": cfg.get("target_lole_h")}

    recipe = W.InputRecipe(98, config, W._keep_every_series, narrows_previous=False)
    monkeypatch.setattr(W, "INPUT_RECIPES", (recipe, *W.INPUT_RECIPES))
    return recipe


def test_a_widening_recipe_cuts_the_chain(monkeypatch):
    """GK B R1: v1 never sees `target_lole_h` (W3b-R), so editing it leaves v1's digest as it was. Behind a
    recipe that hashes it, a v1 stamp must not vouch: after the edit it reads stale."""
    ctx = fixture_ctx()
    widening_recipe(monkeypatch)
    assert W.vouching_recipes() == W.INPUT_RECIPES[:1]
    ctx.solver_state["solver_config"]["target_lole_h"] = 2.4
    assert (
        W._input_digests(ctx, (False,), W.INPUT_RECIPES[1:])[(False, 1)]
        == PINNED["plain"]
    )  # v1 unmoved
    assert W.matching_input_fingerprint(ctx, PINNED["plain"]) != PINNED["plain"]


@pytest.mark.parametrize("exact", [False, True])
def test_two_stacked_narrowing_recipes_let_every_older_stamp_vouch(monkeypatch, exact):
    """GK B R5: two recipes stacked on the shipped list, each narrowing the one behind it, chain through to
    v1; a stamp under v1 and one under the middle recipe both read current, and an input edit stales both."""
    shipped = [r.version for r in W.vouching_recipes()]
    middle = newer_recipe(monkeypatch, version=96)
    newer_recipe(monkeypatch, version=97)
    assert [r.version for r in W.vouching_recipes()] == [97, 96, *shipped]
    ctx = fixture_ctx()
    v1 = PINNED["exact" if exact else "plain"]
    mid = W._input_digests(ctx, (exact,), (middle,))[(exact, 96)]
    newest = W._network_input_fingerprint(ctx, exact=exact)
    assert len({v1, mid, newest}) == 3
    for stamp in (v1, mid):
        assert W.matching_input_fingerprint(ctx, stamp, exact=exact) == stamp
    ctx.network.generators.loc[ctx.network.generators.index[0], "marginal_cost"] += 1.0
    for stamp in (v1, mid):
        assert W.matching_input_fingerprint(ctx, stamp, exact=exact) != stamp


def test_the_chain_runs_through_narrowing_recipes_only(monkeypatch):
    shipped = [r.version for r in W.INPUT_RECIPES]
    assert [
        r.version for r in W.vouching_recipes()
    ] == shipped  # each shipped recipe narrows the next
    newer_recipe(monkeypatch, version=97)  # narrows the newest shipped one
    widening_recipe(monkeypatch)  # in front, cuts
    assert [r.version for r in W.INPUT_RECIPES] == [98, 97, *shipped] and [
        r.version for r in W.vouching_recipes()
    ] == [98]
    monkeypatch.setattr(W, "INPUT_RECIPES", W.INPUT_RECIPES[1:])
    assert [r.version for r in W.vouching_recipes()] == [97, *shipped]


# ── GK A: narrowing checked mechanically, forms kept apart, stamps written newest ──


def _edits():
    """Single-input edits of the fixture project, each as `(name, apply(ctx))`: every solver-config field
    (finance included), one attribute per component class, a user_ts entry added, changed and removed, and the
    snapshot weightings."""
    import pandas as pd

    def config(key, value):
        return f"config:{key}", lambda c: c.solver_state["solver_config"].__setitem__(
            key, value
        )

    def finance(key, value):
        return f"finance:{key}", lambda c: c.solver_state["solver_config"][
            "finance"
        ].__setitem__(key, value)

    def static(table, name, attr, value):
        return f"{table}:{attr}", lambda c: getattr(c.network, table).__setitem__(
            attr,
            getattr(c.network, table)[attr].where(
                getattr(c.network, table).index != name, value
            ),
        )

    def ts_change(c):
        key = ("loads", "p_set", "site")
        c.user_ts[key] = c.user_ts[key].where(
            c.user_ts[key].index != c.user_ts[key].index[0], 9.0
        )

    def ts_add(c):
        c.user_ts[("generators", "p_max_pu", "added")] = pd.Series(
            0.5, index=c.network.snapshots, name="added"
        )

    def ts_remove(c):
        del c.user_ts[("generators", "p_max_pu", "pv")]

    def ts_remove_upload(c):
        del c.user_ts[
            ("loads", "p_set", "site")
        ]  # differs from the network's column (an upload)

    def weightings(c):
        c.network.snapshot_weightings.loc[c.network.snapshots[0], "objective"] = 2.0

    def series(c):
        c.network.generators_t.p_max_pu.iloc[1, 0] = 0.15

    return [
        config("solver_name", "glpk"),
        config("goal", {"kind": "renewable_share"}),
        config("target_lole_h", 2.4),
        config("new_field", 1),
        config("finance", None),
        finance("currency", "USD"),
        finance("discount_rate", 0.08),
        finance("tariff_eur_per_mwh", 62.0),
        static("generators", "gt", "marginal_cost", 56.0),
        static("generators", "pv", "p_nom", 11.0),
        static("loads", "site", "carrier", "AC"),
        static("buses", "b0", "v_nom", 33.0),
        static("carriers", "gas", "co2_emissions", 0.2),
        ("network:p_max_pu", series),
        ("user_ts:change", ts_change),
        ("user_ts:add", ts_add),
        ("user_ts:remove", ts_remove),
        ("user_ts:remove_upload", ts_remove_upload),
        ("snapshot_weightings", weightings),
    ]


def _narrowing_breaches(recipes, exact):
    """`(newer, older, edit)` for each adjacent pair the newer one declares narrowing where an edit moves the
    newer recipe's digest and leaves the older one's as it was."""
    base = W._input_digests(fixture_ctx(), (exact,), recipes)
    breaches = []
    for name, apply in _edits():
        ctx = fixture_ctx()
        apply(ctx)
        now = W._input_digests(ctx, (exact,), recipes)
        for newer, older in zip(recipes, recipes[1:]):
            moved = lambda r: now[(exact, r.version)] != base[(exact, r.version)]  # noqa: E731
            if newer.narrows_previous and moved(newer) and not moved(older):
                breaches.append((newer.version, older.version, name))
    return breaches


@pytest.mark.parametrize("exact", [False, True])
def test_every_declared_narrowing_holds_on_the_edit_corpus(exact):
    """GK A 1: a recipe that hashes something its older neighbour does not, yet declares `narrows_previous`,
    fails here instead of letting old stamps vouch for an edit they never saw."""
    assert _narrowing_breaches(W.INPUT_RECIPES, exact) == []


@pytest.mark.parametrize("exact", [False, True])
def test_the_corpus_check_catches_a_widening_recipe_declared_narrowing(exact):
    widening = W.InputRecipe(
        98,
        lambda cfg: {
            **W.INPUT_RECIPES[0].config(cfg),
            "watched": cfg.get("target_lole_h"),
        },
        W.INPUT_RECIPES[0].ts_kept,
        narrows_previous=True,
    )
    assert _narrowing_breaches((widening, *W.INPUT_RECIPES), exact) == [
        (98, W.INPUT_RECIPES[0].version, "config:target_lole_h")
    ]


@pytest.mark.parametrize("exact", [False, True])
def test_each_corpus_edit_moves_the_newest_digest(exact):
    """The corpus is live: every edit there is an input the fingerprint sees, but the finance inputs v2 cuts
    (finance-2 05: a solve reads only the currency), which still move v1's digest. The removal of the stored
    pv series, an exact copy of the network's own column, is asserted on its own in
    `test_removing_a_stored_copy_alone_leaves_the_newest_digest`."""
    base = W._network_input_fingerprint(fixture_ctx(), exact=exact)
    still = []
    for name, apply in _edits():
        ctx = fixture_ctx()
        apply(ctx)
        if W._network_input_fingerprint(ctx, exact=exact) == base and name not in (
            "config:target_lole_h",
            "user_ts:remove",
        ):
            still.append(name)
    assert still == ["finance:discount_rate", "finance:tariff_eur_per_mwh"]


@pytest.mark.parametrize("exact", [False, True])
def test_removing_a_stored_copy_alone_leaves_the_newest_digest(exact):
    """Recipe v3 (dc 17, FP-COPY-1) drops a stored series that is an exact copy of the network's column, which the
    network parts hash already, so removing that copy alone leaves the newest digest (v2's still moves). The
    solve reads the network, which still holds the column; the delete route drops the column there too
    (`network_time_axis`), and that moves every digest. Removing an upload still moves it
    (`user_ts:remove_upload` in the corpus)."""
    edits = dict(_edits())
    base = W._input_digests(fixture_ctx(), (exact,), W.INPUT_RECIPES)
    ctx = fixture_ctx()
    edits["user_ts:remove"](ctx)
    now = W._input_digests(ctx, (exact,), W.INPUT_RECIPES)
    assert now[(exact, 3)] == base[(exact, 3)]
    assert now[(exact, 2)] != base[(exact, 2)]
    ctx = fixture_ctx()
    edits["user_ts:remove_upload"](ctx)
    assert W._network_input_fingerprint(ctx, exact=exact) != base[(exact, 3)]


@pytest.mark.parametrize("exact", [False, True])
def test_each_corpus_edit_moves_the_oldest_digest(exact):
    """Every corpus edit but the goal field v1 drops (W3b-R) moves v1's digest."""
    oldest = W.INPUT_RECIPES[-1:]
    base = W._input_digests(fixture_ctx(), (exact,), oldest)
    still = []
    for name, apply in _edits():
        ctx = fixture_ctx()
        apply(ctx)
        if W._input_digests(ctx, (exact,), oldest) == base:
            still.append(name)
    assert still == ["config:target_lole_h"]


@pytest.mark.parametrize("exact", [False, True])
def test_a_stamp_of_one_form_never_vouches_for_the_other(monkeypatch, exact):
    """GK A 2: the plain and exact forms each match only their own digests, under every recipe."""
    ctx = fixture_ctx()
    newer_recipe(monkeypatch)
    other = PINNED["plain" if exact else "exact"]
    newest_other = W._network_input_fingerprint(ctx, exact=not exact)
    for recorded in (other, newest_other):
        assert (
            W.matching_input_fingerprint(ctx, recorded, exact=exact)
            == W._network_input_fingerprint(ctx, exact=exact)
            != recorded
        )


def test_a_solve_stamps_the_newest_recipe(monkeypatch):
    """GK A 3: the solve stamp is written under the newest recipe, never an older one that still matches."""
    from services.pypsa_service import PyPSAService

    ctx = fixture_ctx()
    newer_recipe(monkeypatch)
    monkeypatch.setattr(PyPSAService, "get_active_context", staticmethod(lambda: ctx))
    W._record_solve_inputs(ctx.network, ctx.solver_state["solver_config"])
    meta = ctx.network.meta
    assert (
        (
            meta["assistant_solve_input_fingerprint"],
            meta["assistant_solve_exact_input_fingerprint"],
        )
        == (
            W._network_input_fingerprint(ctx),
            W._network_input_fingerprint(ctx, exact=True),
        )
        != (PINNED["plain"], PINNED["exact"])
    )


def test_the_solve_stamp_has_one_writer_and_recipes_one_home():
    """GK A 3: only `_record_solve_inputs` writes the solve stamp, and only `workflow_tools` (and the
    provenance graph's read of `input_digest_set`) touches the recipe list or the per-recipe walk."""
    import re

    stamp = re.compile(
        r"""\[["']assistant_solve_(exact_)?input_fingerprint["']\]\s*=[^=]"""
    )
    recipe = re.compile(
        r"\b(INPUT_RECIPES|vouching_recipes|_walk_digests)\b|_input_digests\([^)]*,[^)]*,"
    )
    writers, users = [], []
    for path in sorted(BACKEND.glob("**/*.py")):
        rel = path.relative_to(BACKEND).as_posix()
        if rel.startswith(("tests/", ".venv")) or "/node_modules/" in rel:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        writers += [rel for _ in stamp.finditer(text)]
        if rel not in (
            "services/workflow_tools.py",
            "services/provenance_graph/runs.py",
        ) and recipe.search(text):
            users.append(rel)
    assert writers == ["services/workflow_tools.py"] * 2 and users == []
