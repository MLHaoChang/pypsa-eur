"""
B8 — instant in-memory project switch via `POST /api/projects/{id}/activate`.

The activate endpoint makes `id` the ACTIVE context with NO destructive
round-trip when the project is already resident (pure pointer swap under
`_registry_lock`), and a build-hydrate-register fallback the first time a saved
project is touched. These tests prove:
  * activating a RESIDENT project flips `get_active_id()` + `get_network()`;
  * activating a NON-resident saved project loads it AND makes it resident;
  * unknown id → 404, traversing id → 400;
  * a foreground solve in flight blocks the switch with 409;
  * `load_project` registers its bound ctx (so a later switch is instant).

Mirrors test_path_scoped_reads.py's on-disk setup: a POST to
`/api/projects/{name}` is a destructive SAVE of the active network (see
CLAUDE.md), so to put a project on disk WITHOUT leaving it resident we save it
while live, then install a different network, then drop the registry.
"""

from __future__ import annotations

import pandas as pd
import pypsa

from routers import simulation as sim_router
from services.pypsa_service import PyPSAService


def _bus_network(bus_name: str) -> pypsa.Network:
    n = pypsa.Network()
    n.set_snapshots(pd.date_range("2025-01-01", periods=4, freq="h"))
    n.add("Bus", bus_name)
    n.add("Load", "L1", bus=bus_name, p_set=100.0)
    n.add(
        "Generator", "gas", bus=bus_name, carrier="gas", p_nom=200.0, marginal_cost=50.0
    )
    return n


def _save_project(client, name: str) -> None:
    r = client.post(f"/api/projects/{name}", params={"force": True, "rebind": True})
    assert r.status_code == 200, r.text


def _evict_from_registry(name: str) -> None:
    """
    Drop `name`'s resident context so the project exists on DISK ONLY.

    Step 0b changed what a save leaves behind. A save now CLAIMS the saving
    session's context and registers it under `org:uuid`, so the old recipe
    ("save B while live, then install A") no longer leaves B cold — B stays
    resident under its own key, which is correct behaviour and not what these
    tests are about. Evicting restores the premise: activating a
    saved-but-not-resident project must build-hydrate-register it.
    """
    with PyPSAService._registry_lock:
        for key, ctx in list(PyPSAService._contexts.items()):
            if ctx.loaded_project == name:
                PyPSAService._contexts.pop(key, None)


def _put_A_and_B_on_disk(client, install_network):
    """
    Two saved projects with distinct buses; leaves A as the active foreground
    and B on disk only (not resident in _contexts). Returns (A_bus, B_bus).
    """
    install_network(_bus_network("B_BUS"), name="B")
    _save_project(client, "B")
    install_network(_bus_network("A_BUS"), name="A")
    _save_project(client, "A")
    _evict_from_registry("B")
    return "A_BUS", "B_BUS"


def test_activate_resident_swaps_active(
    client, install_network, tmp_projects_dir, registry_key_for, session_ctx
):
    _put_A_and_B_on_disk(client, install_network)
    key_a, key_b = registry_key_for("A"), registry_key_for("B")
    # A path-scoped read makes B resident WITHOUT moving the active slot.
    client.get("/api/projects/B/network/buses")
    assert PyPSAService.get_context(key_b) is not None
    assert session_ctx(client).registry_key == key_a
    ctx_b = PyPSAService.get_context(key_b)

    r = client.post("/api/projects/B/activate")
    assert r.status_code == 200, r.text
    # B9: the response carries an `evicted` list (empty here — well below cap).
    # `activated`/`evicted` stay DISPLAY NAMES even though the registry key is
    # now `org:uuid` — the frontend's caches are keyed by name.
    #
    # `lock` is NOT None: `_put_A_and_B_on_disk` saves through the real save
    # route, and a save ACQUIRES the lock for its writer (D4/D8 — the writer
    # becomes the holder for the TTL, which is what un-strands a holder whose
    # heartbeat lapsed). The seeded test identity is that writer, so activating
    # B hands back its own live lock.
    assert r.json() == {
        "activated": "B",
        "evicted": [],
        "lock": {"holder_email": "tester@example.com", "yours": True},
        "my_access": "edit",
        "can_manage_members": True,
        "owner_email": "tester@example.com",
        # Edge Investment Case WP1.1c: a resident swap re-checks no Library
        # pins (they were checked when the project was opened).
        "library_issues": [],
    }

    # Active flipped to B; the swap reused the SAME resident ctx (no re-hydrate).
    assert session_ctx(client).registry_key == key_b
    assert session_ctx(client) is ctx_b
    assert [b["name"] for b in client.get("/api/network/buses").json()] == ["B_BUS"]


def test_activate_non_resident_loads_and_registers(
    client, install_network, tmp_projects_dir, registry_key_for, session_ctx
):
    _put_A_and_B_on_disk(client, install_network)
    key_a, key_b = registry_key_for("A"), registry_key_for("B")
    # B is on disk but NOT resident (save doesn't register into _contexts).
    assert PyPSAService.get_context(key_b) is None
    assert session_ctx(client).registry_key == key_a

    r = client.post("/api/projects/B/activate")
    assert r.status_code == 200, r.text

    # B is now active AND resident (built + hydrated + registered).
    assert session_ctx(client).registry_key == key_b
    assert PyPSAService.get_context(key_b) is not None
    assert PyPSAService.get_context(key_b).loaded_project == "B"
    assert [b["name"] for b in client.get("/api/network/buses").json()] == ["B_BUS"]


def test_activate_unknown_returns_404(
    client, install_network, tmp_projects_dir, session_ctx
):
    install_network(_bus_network("A_BUS"), name="A")
    _save_project(client, "A")
    r = client.post("/api/projects/DoesNotExist/activate")
    assert r.status_code == 404, r.text


def test_activate_hostile_id_returns_404_not_400(
    client, install_network, tmp_projects_dir, session_ctx
):
    """
    Step 0a changed this from 400 to 404, deliberately.

    Activation used to resolve through `_safe_project_dir`, whose name regex
    rejected `$evil` with a 400 BEFORE any ownership question was asked. That
    made the status code a probe oracle: 400 meant "malformed", 404 meant
    "well-formed but absent", and — on the old code — a well-formed name owned
    by another org resolved to 200. Resolution now goes through the DB inside
    the caller's org, so every id the caller is not entitled to looks the same.
    """
    install_network(_bus_network("A_BUS"), name="A")
    _save_project(client, "A")
    # `%24evil` decodes to `$evil` — no such project in this org.
    r = client.post("/api/projects/%24evil/activate")
    assert r.status_code == 404, r.text
    assert (
        r.json()["detail"]
        == client.post("/api/projects/DoesNotExist/activate").json()["detail"]
    )


def test_activate_blocked_by_foreground_solve(
    client, install_network, tmp_projects_dir, monkeypatch, session_ctx
):
    _put_A_and_B_on_disk(client, install_network)
    active_before = session_ctx(client).registry_key
    # Simulate a live foreground solve on the active (A) ctx by parking a real,
    # alive thread handle in its solver_state — `_solver_in_flight()` reads the
    # active ctx's thread under its lock and calls `.is_alive()`.
    import threading

    started = threading.Event()
    release = threading.Event()

    def _spin():
        started.set()
        release.wait(timeout=5)

    t = threading.Thread(target=_spin, daemon=True)
    t.start()
    started.wait(timeout=5)
    # Park the handle on the CLIENT'S context, not the process foreground:
    # since Step 0b the activate route's in-flight check reads the session's
    # own solver state, so writing the module-global proxy from the test thread
    # would arm a gate nobody consults.
    session_ctx(client).solver_state["thread"] = t
    try:
        r = client.post("/api/projects/B/activate")
        assert r.status_code == 409, r.text
        # The block left the active slot untouched.
        assert session_ctx(client).registry_key == active_before
    finally:
        release.set()
        t.join(timeout=5)


def test_activate_allowed_when_active_solve_is_a_queue_job(
    client, install_network, tmp_projects_dir, monkeypatch, session_ctx
):
    """
    Switching AWAY from a QUEUE-dispatcher solve of the active project is allowed
    (it keeps solving in the background on its captured ctx — B4.3). Only a legacy
    foreground /run blocks the switch. Here the same in-flight-thread state is
    present, but a RUNNING queue job for the active project makes the switch safe.
    """
    _put_A_and_B_on_disk(client, install_network)

    import threading

    started = threading.Event()
    release = threading.Event()

    def _spin():
        started.set()
        release.wait(timeout=5)

    t = threading.Thread(target=_spin, daemon=True)
    t.start()
    started.wait(timeout=5)
    sim_router._state_update(thread=t)

    # Report a RUNNING queue job for the active project A — this is the signal
    # the activate guard uses to permit switching away from a queue solve.
    from services import solve_queue as sq_mod

    # The activate guard keys on `project_key` (the `org:uuid` registry key)
    # since Step 0a — `project_id` remains the display name for the UI.
    active_key = session_ctx(client).registry_key
    monkeypatch.setattr(
        sq_mod.solve_queue,
        "list_jobs",
        lambda: [{"project_id": "A", "project_key": active_key, "status": "running"}],
    )
    try:
        assert sim_router._solver_in_flight() is True
        r = client.post("/api/projects/B/activate")
        assert r.status_code == 200, r.text  # allowed — A solves in background
        assert session_ctx(client).loaded_project == "B"
    finally:
        release.set()
        t.join(timeout=5)


def test_load_project_registers_bound_ctx(
    client, install_network, tmp_projects_dir, registry_key_for, session_ctx
):
    """
    A foreground load (GET /{name}) makes the project resident for instant
    switching next time (B8 / B-2).
    """
    install_network(_bus_network("X_BUS"), name="X")
    _save_project(client, "X")
    key_x = registry_key_for("X")
    # Drop the registry so the only way X becomes resident is load registering it.
    PyPSAService._contexts.clear()
    assert PyPSAService.get_context(key_x) is None

    r = client.get("/api/projects/X")
    assert r.status_code == 200, r.text

    ctx = PyPSAService.get_context(key_x)
    assert ctx is not None
    assert ctx.loaded_project == "X"
    # The registered ctx IS the active one (load binds the active ctx to X).
    assert ctx is session_ctx(client)


# ── OS-level access denials must be legible, not a 500 ───────────────────────
# The default projects root lives under `~/Documents`, which macOS privacy
# (TCC) gates. A denial arrives as `PermissionError: [Errno 1] Operation not
# permitted` on a file whose mode, owner and ACL are ordinary and which the
# same user reads fine from a shell — so the raw error looks like a corrupt
# install, and it reached the user as a bare "request failed with error code
# 500". It is also partial: a file that carries a `com.apple.macl` grant (one
# the user once picked in an open dialog) still reads, so `network.nc` loads
# and the sidecars beside it do not.


def _deny_reads_of(monkeypatch, filename: str):
    """Make `Path.read_text` raise EPERM for one filename, as TCC does."""
    import errno
    import pathlib as _pl

    real = _pl.Path.read_text

    def guarded(self, *a, **kw):
        if self.name == filename:
            raise PermissionError(errno.EPERM, "Operation not permitted", str(self))
        return real(self, *a, **kw)

    monkeypatch.setattr(_pl.Path, "read_text", guarded)


def test_activate_reports_a_blocked_solver_config_instead_of_500(
    client,
    install_network,
    tmp_projects_dir,
    registry_key_for,
    session_ctx,
    monkeypatch,
):
    _put_A_and_B_on_disk(client, install_network)
    _deny_reads_of(monkeypatch, "solver_config.json")

    r = client.post("/api/projects/B/activate")

    assert r.status_code == 503, r.text
    detail = r.json()["detail"]
    # The message has to name the file and tell the user what to change —
    # the whole failure is invisible from inside the app.
    assert "solver_config.json" in detail
    assert "Privacy" in detail or "permission" in detail.lower()


def test_a_blocked_solver_config_never_silently_defaults(
    client,
    install_network,
    tmp_projects_dir,
    session_ctx,
    monkeypatch,
):
    """Defaulting on a denial is worse than failing.

    `exists()` answering True is not permission to read. Falling back to a
    default SolverConfig would open the project with a DIFFERENT configuration
    than the one on disk, and the next save would write that over the user's
    real settings — silent, and destructive.
    """
    _put_A_and_B_on_disk(client, install_network)
    _deny_reads_of(monkeypatch, "solver_config.json")

    r = client.post("/api/projects/B/activate")
    assert r.status_code != 200, "a project must not open with a guessed solver config"


def test_an_unreadable_layout_is_not_reported_as_no_layout(
    client,
    install_network,
    tmp_projects_dir,
    session_ctx,
    monkeypatch,
):
    """`{}` means "nothing saved", and the canvas acts on that.

    It runs its layout algorithm and the next scheduleSave writes those
    generated positions over a layout.json that was perfectly good and merely
    unreadable. The user's schematic, silently replaced.
    """
    install_network(_bus_network("A_BUS"), name="A")
    _save_project(client, "A")
    r = client.put(
        "/api/projects/A/layout",
        json={"version": 1, "savedAt": 1, "nodes": [], "edges": []},
    )
    assert r.status_code in (200, 201), r.text
    assert client.get("/api/projects/A/layout").json().get("version") == 1

    _deny_reads_of(monkeypatch, "layout.json")

    r = client.get("/api/projects/A/layout")
    assert r.status_code == 503, f"a denial must not read as 'no layout': {r.text}"
    assert "layout.json" in r.json()["detail"]


def test_a_corrupt_layout_still_degrades_to_the_algorithm(
    client,
    install_network,
    tmp_projects_dir,
    session_ctx,
    monkeypatch,
):
    """Corruption is the case the graceful path exists for — keep it."""
    install_network(_bus_network("A_BUS"), name="A")
    _save_project(client, "A")
    r = client.put(
        "/api/projects/A/layout",
        json={"version": 1, "savedAt": 1, "nodes": [], "edges": []},
    )
    assert r.status_code in (200, 201), r.text

    import pathlib as _pl

    real = _pl.Path.read_text
    monkeypatch.setattr(
        _pl.Path,
        "read_text",
        lambda self, *a, **kw: (
            "{not json at all" if self.name == "layout.json" else real(self, *a, **kw)
        ),
    )

    r = client.get("/api/projects/A/layout")
    assert r.status_code == 200, r.text
    assert r.json() == {}
