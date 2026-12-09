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


def test_the_chain_runs_through_narrowing_recipes_only(monkeypatch):
    newer_recipe(monkeypatch, version=97)  # narrows v1
    widening_recipe(monkeypatch)  # in front, cuts
    assert [r.version for r in W.INPUT_RECIPES] == [98, 97, 1] and [
        r.version for r in W.vouching_recipes()
    ] == [98]
    monkeypatch.setattr(W, "INPUT_RECIPES", W.INPUT_RECIPES[1:])
    assert [r.version for r in W.vouching_recipes()] == [97, 1]
