"""DC 21 PR 1a: kills the mutants GK A (65) named as surviving.

The orphan sweep skips what a role keeps; the Store-link cascade skips a built
Link; the scenario-bundle view and override edit read only the scenario keys.
"""

from __future__ import annotations

import json

from services.study_chain import bundle as B
from services.study_chain import mix as M
from tests.test_dc21_gka64_fixes import _net, _role, _shared_bus
from tests.test_scenario_bundle_routes import URL, made  # noqa: F401
from tests.test_template_marker import (  # noqa: F401
    baseline,
    dc_marker,
    eh_base,
)


def test_a_kept_unbuilt_store_without_links_is_not_swept_as_an_orphan():
    n = _shared_bus(keep_e=0.0)
    n.remove("Link", ["ch", "dis"])
    M.apply_mix(n, M.SCGT_HEAVY)
    assert "st" not in n.stores.index
    assert "keep" in n.stores.index and "sb" in n.buses.index
    assert not {"keep", "sb"} & M.removed_names(n)


def test_the_store_link_cascade_leaves_a_built_link():
    n = _net()
    n.add("Bus", "sb", carrier="battery")
    n.add("Store", "st", bus="sb", carrier="battery", e_nom=0.0, e_nom_extendable=True)
    _role(n, "st", "generation_side")
    n.add(
        "Link",
        "ch",
        bus0="b",
        bus1="sb",
        carrier="battery charger",
        p_nom=30.0,
        p_nom_extendable=True,
    )
    n.add(
        "Link",
        "dis",
        bus0="sb",
        bus1="b",
        carrier="battery discharger",
        p_nom=0.0,
        p_nom_extendable=True,
    )
    M.apply_mix(n, M.SCGT_HEAVY)
    assert not {"st", "dis"} & (set(n.stores.index) | set(n.links.index))
    assert "ch" in n.links.index and "sb" in n.buses.index
    assert not bool(n.links.at["ch", "p_nom_extendable"])
    assert float(n.links.at["ch", "p_nom"]) == 30.0
    assert "ch" not in M.removed_names(n)


def _store_candidate_mix(fork_dir) -> dict:
    block = {B.CANDIDATE_MIX: M.SCGT_HEAVY}
    path = fork_dir / "metadata.json"
    meta = json.loads(path.read_text())
    meta[B.OVERRIDES_KEY] = block
    path.write_text(json.dumps(meta))
    return block


def test_a_scenario_fork_view_names_a_stored_candidate_mix(client, made):  # noqa: F811
    _store_candidate_mix(made.dirs[0])
    r = client.get(URL)
    assert r.status_code == 200, r.text
    fork = next(f for f in r.json()["forks"] if f["slot"] == 1)
    assert B.CANDIDATE_MIX in (fork["overrides_problem"] or "")


def test_a_scenario_override_edit_refuses_a_stored_candidate_mix(client, made):  # noqa: F811
    block = _store_candidate_mix(made.dirs[0])
    r = client.patch(f"{URL}/forks/1", json={"overrides": {"load_growth": 1.1}})
    assert r.status_code == 409, r.text
    assert r.json()["detail"]["error_kind"] == "scenario_bundle_unreadable"
    after = json.loads((made.dirs[0] / "metadata.json").read_text())
    assert after[B.OVERRIDES_KEY] == block
