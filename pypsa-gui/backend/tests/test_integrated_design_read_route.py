# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""``GET /api/projects/{name}/integrated-design`` (P0): who may read it, what it never does, and what a damaged file
gives."""

import json
import logging
import uuid
from types import SimpleNamespace

import pytest

from routers import integrated_design as route
from services.integrated_design import input_values, inputs, words
from services.integrated_design import store as S
from tests import test_integrated_design_routes as stored
from tests import test_study_chain_routes as chain
from tests import test_viewer_role_gate as gate

baseline, helpers_state = gate.baseline, gate.helpers_state
world, as_user = gate.world, gate.as_user
key_of, ctx_of, net_of = chain.key_of, chain.ctx_of, chain.net_of
designed = stored.designed
SECRET = "do-not-show-this"


def _get(client, name):
    r = client.get(f"/api/projects/{name}/integrated-design")
    assert r.status_code == 200, r.text
    return r.json()


def _edit(d, change):
    path = d / "metadata.json"
    meta = json.loads(path.read_text())
    change(meta["study_chain"]["design"])
    path.write_text(json.dumps(meta))


# ── what it reads ────────────────────────────────────────────────────────────


def test_a_project_without_a_design_says_so(client, api_project):
    name = api_project("bare")
    got = _get(client, name)
    assert (got["state"], got["answer"]) == (S.NONE, None)


def test_a_stored_design_is_current_while_its_inputs_can_be_read(
    client, designed, monkeypatch
):
    got = _get(client, designed[0])
    assert (got["state"], got["text"]) == (S.CURRENT, words.STATE_WORDS[S.CURRENT])
    assert got["answer"]["headline"] == "€ 10 of upgrades reach the goal"
    assert got["stored_at"]
    monkeypatch.setattr(input_values, "of", lambda n: 1 / 0)
    got = _get(client, designed[0])
    assert (got["state"], got["text"]) == (S.UNKNOWN, words.STATE_WORDS[S.UNKNOWN])


def test_a_change_of_the_network_reads_out_of_date(client, designed, ctx_of):
    name, _, _ = designed
    ctx, before = ctx_of(name), _get(client, name)
    with ctx.mutation_lock:
        ctx.network.add("Bus", "added")
        ctx.network_revision += 1
    got = _get(client, name)
    assert before["because"] == []
    assert (got["state"], got["because"]) == (S.OUT_OF_DATE, ["the network"])


def test_a_result_of_another_version_says_that(client, designed):
    name, d, _ = designed
    _edit(d, lambda x: x["result"].update(schema_version=99))
    got = _get(client, name)
    assert (got["state"], got["answer"]) == (words.OTHER_VERSION, None)


# ── who may read it, and what it never does ──────────────────────────────────


def test_a_viewer_reads_and_everyone_else_gets_the_plain_404(
    world, as_user, other_org_client
):
    url = f"/api/projects/{world['project']}/integrated-design"
    before = gate._state(world)
    for who in ("viewer", "editor"):
        r = as_user(world[who]).get(url)
        assert (r.status_code, r.json()["state"]) == (200, S.NONE)
    assert gate._state(world) == before
    member = as_user(gate._member(world["session_local"], gate._org_of(world)))
    for client in (member, other_org_client):
        real = client.get(url)
        fake = client.get(f"/api/projects/{uuid.uuid4()}/integrated-design")
        assert (real.status_code, real.json()) == (fake.status_code, fake.json())
        assert real.status_code == 404


def test_it_writes_nothing_and_waits_for_no_lock(client, designed, ctx_of):
    name, d, _ = designed
    before = gate._disk(d)
    with ctx_of(name).mutation_lock:
        assert _get(client, name)["state"] == S.UNKNOWN
    assert gate._disk(d) == before


def test_a_project_that_is_not_open_is_read_and_stays_closed(
    client, designed, key_of, monkeypatch
):
    from services.pypsa_service import PyPSAService

    asked = []
    monkeypatch.setattr(PyPSAService, "get_context", lambda key: asked.append(key))
    name, d, _ = designed
    proj = SimpleNamespace(name=name, registry_key=key_of(name), directory=d)
    got = route.stored_design(proj)
    assert (got["state"], asked) == (S.UNKNOWN, [key_of(name)])
    assert got["answer"]["headline"]


def test_the_network_is_hashed_once_for_each_state_of_it(
    client, designed, ctx_of, monkeypatch
):
    """The slow part of the comparison, over a second at 100,000 assets."""
    from services.provenance_graph import runs

    name, _, _ = designed
    ctx, read, real = ctx_of(name), [], runs._read_set
    monkeypatch.setattr(runs, "_read_set", lambda *a, **k: read.append(1) or real(*a, **k))  # fmt: skip
    for hashed in (1, 2):
        ctx.network_revision += 1
        for _ in range(3):
            _get(client, name)
        assert len(read) == hashed


def test_new_solved_sizes_are_seen_without_a_new_revision(client, designed, ctx_of):
    """A solve changes them and leaves the revision as it is, so they are never kept."""
    name, _, _ = designed
    assert _get(client, name)["because"] == []
    n = ctx_of(name).network
    if n.generators.empty:
        n.add("Generator", "g", bus=n.buses.index[0])
        ctx_of(name).network_revision += 1
        _get(client, name)
    n.generators["p_nom_extendable"] = True
    n.generators["p_nom_opt"] = 5.0
    assert "the solved sizes" in _get(client, name)["because"]


# ── a damaged file ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        SECRET,
        '{"study_chain": "' + SECRET + '"}',
        '{"study_chain": {"design": ["' + SECRET + '"]}}',
        '{"study_chain": ' + "[" * 100_000,
        '{"study_chain": {"design": ' + '{"result": ' * 900 + "1" + "}" * 902,
        '{"study_chain": {"design": {"result": NaN, "made_from": Infinity}}}',
        '{"study_chain": {"design": {"schema_version": 1' + "0" * 5000 + "}}}",
        b"\xff\xfe\x00",
    ],
    ids=["empty", "list", "text", "chain", "design", "open", "deep", "nan", "huge", "bytes"],
)  # fmt: skip
def test_a_damaged_file_gives_a_fixed_sentence(client, designed, caplog, text):
    name, d, _ = designed
    raw = text if isinstance(text, bytes) else text.encode()
    (d / "metadata.json").write_bytes(raw)
    with caplog.at_level(logging.DEBUG):
        got = _get(client, name)
    assert got in (words.CANNOT_BE_READ, words.view(S.Design(S.NONE)))
    assert SECRET not in json.dumps(got)
    assert not [x for x in caplog.records if SECRET in x.getMessage() and "integrated" in x.getMessage()]  # fmt: skip


def test_a_file_that_is_too_large_is_not_read(client, designed, monkeypatch):
    name, _, _ = designed
    monkeypatch.setattr(route, "MOST_FILE_BYTES", 10)
    monkeypatch.setattr(route.store, "read", lambda *a: pytest.fail("it was read"))
    assert _get(client, name) == words.CANNOT_BE_READ


def test_an_error_nobody_thought_of_is_no_server_error(
    client, designed, monkeypatch, caplog
):
    def fail(*_):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(route.store, "read", fail)
    assert _get(client, designed[0]) == words.CANNOT_BE_READ
    assert "RuntimeError" in caplog.text and SECRET not in caplog.text


def _paths(x, at=()):
    """One path to every field of the stored design; of a list, its first entry."""
    yield at
    entries = x.items() if isinstance(x, dict) else enumerate(x[:1]) if isinstance(x, list) else ()  # fmt: skip
    for k, v in entries:
        yield from _paths(v, (*at, k))


def test_no_value_of_any_field_is_a_server_error(designed, monkeypatch):
    """The readers answer themselves: the catch-all of the route is not what holds."""
    name, d, _ = designed
    now, failed = inputs.now(d), []
    monkeypatch.setattr(inputs, "now", lambda *_: now)
    monkeypatch.setattr(route.logger, "error", lambda _, *kind: failed.append(kind))
    whole = json.loads((d / "metadata.json").read_text())
    proj = SimpleNamespace(name=name, registry_key="closed", directory=d)
    deep = json.loads("[" * 500 + "]" * 500)
    odd = "2026-01-01\ud80010:00:00+00:00"  # Python reads this as a time
    values = (None, "\ud800\x00", odd, 10**400, -1.0, float("nan"), [], {}, True, deep)
    paths = [p for p in _paths(whole["study_chain"]["design"]) if p]
    assert len(paths) > 150
    for path in paths:
        at = whole["study_chain"]["design"]
        for k in path[:-1]:
            at = at[k]
        kept = at[path[-1]]
        for value in values:
            at[path[-1]] = value
            (d / "metadata.json").write_text(json.dumps(whole))
            got = route.stored_design(proj)
            json.dumps(got, allow_nan=False, ensure_ascii=False).encode()
            assert got["text"] in words.STATE_WORDS.values(), (path, value)
            assert not failed, (path, str(value)[:50], failed)
        at[path[-1]] = kept
