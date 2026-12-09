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
    return types.SimpleNamespace(network=n, solver_state={"solver_config": config}, user_ts=user_ts,
                                 storage_dir=None)


def newer_recipe(monkeypatch, version=99):
    """Put a test-only recipe in front of the real ones; it moves every digest (its config line differs)."""
    recipe = W.InputRecipe(version, lambda cfg: {**W.INPUT_RECIPES[-1].config(cfg), "test-recipe": version},
                           W._keep_every_series)
    monkeypatch.setattr(W, "INPUT_RECIPES", (recipe, *W.INPUT_RECIPES))
    return recipe


def test_v1_is_the_oldest_recipe_and_reproduces_the_master_fixture():
    assert W.INPUT_RECIPES[-1].version == 1
    versions = [r.version for r in W.INPUT_RECIPES]
    assert versions == sorted(set(versions), reverse=True)
    digests = W._input_digests(fixture_ctx(), (False, True), W.INPUT_RECIPES)
    assert (digests[(False, 1)], digests[(True, 1)]) == (PINNED["plain"], PINNED["exact"])


def test_v1_reproduces_the_master_fixture_in_a_fresh_process():
    code = ("import json, types; from services import workflow_tools as W; "
            "from tests.test_input_recipes import fixture_ctx; "
            "d = W._input_digests(fixture_ctx(), (False, True), W.INPUT_RECIPES); "
            "print(json.dumps([d[(False, 1)], d[(True, 1)]]))")
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, check=True)
    assert json.loads(out.stdout.strip().splitlines()[-1]) == [PINNED["plain"], PINNED["exact"]]


def test_the_fixture_is_unedited():
    """Its files' bytes as committed with the fixture; a recipe change adds a recipe, never edits these."""
    import hashlib

    got = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
           for p in sorted(V1.HERE.iterdir()) if p.suffix in {".json", ".nc"}}
    assert got.keys() == {"config.json", "digests.json", "user_ts.json", "network.nc"}
    assert got["digests.json"] == FIXTURE_DIGESTS_SHA and got["config.json"] == FIXTURE_CONFIG_SHA \
        and got["user_ts.json"] == FIXTURE_USER_TS_SHA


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


def test_walks_once_when_current_and_once_more_when_not(monkeypatch):
    ctx = fixture_ctx()
    newer_recipe(monkeypatch)
    newest = W._network_input_fingerprint(ctx)
    calls = []
    real = W._walk_digests
    monkeypatch.setattr(W, "_walk_digests", lambda c, forms, *rest: calls.append((forms, *rest)) or real(c, forms, *rest))
    assert W.matching_input_fingerprint(ctx, newest) == newest
    assert len(calls) == 1
    calls.clear()
    assert W.matching_input_fingerprint(ctx, PINNED["plain"]) == PINNED["plain"]
    assert [len(c) for c in calls] == [1, 2] and calls[1][1] == W.INPUT_RECIPES


def test_each_recipe_judges_each_series_once(monkeypatch):
    """B5: one judgement per entry per recipe, whatever the number of forms."""
    ctx = fixture_ctx()
    judged = []
    recipe = W.InputRecipe(99, W.INPUT_RECIPES[-1].config, lambda n, key, s: judged.append(key) or True)
    W._input_digests(ctx, (False, True), (recipe,))
    assert sorted(judged) == sorted(ctx.user_ts)


def test_the_newest_recipe_is_the_fingerprint(monkeypatch):
    ctx = fixture_ctx()
    recipe = newer_recipe(monkeypatch)
    for exact in (False, True):
        assert W._network_input_fingerprint(ctx, exact=exact) == \
            W._input_digests(ctx, (exact,), W.INPUT_RECIPES)[(exact, recipe.version)]


# sha256[:16] of the fixture's text files as committed (network.nc's bytes carry a write time).
FIXTURE_DIGESTS_SHA = "3330012e4c522827"
FIXTURE_CONFIG_SHA = "4cc87edb6165b4ae"
FIXTURE_USER_TS_SHA = "2da1cd08701aa455"
