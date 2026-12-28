"""DC chain 72b: the chat COPT answer discloses the project's stored
common-cause groups and maintenance windows, as /copt does, from a hidden
evidence-record key beside the digested raw, never inside it (GK A (55) 1).

Saving windows changes neither the raw, its digest (``source_sha256``, the
conversation's run key) nor the public record; the note is captured with the
record and an earlier answer keeps the note it was captured with.
"""

# ruff: noqa: F811 -- imported shared fixtures.
import logging
import pathlib
from types import SimpleNamespace

import pytest

from harness import calculations, copt_calculations
from services import assurance_records as records
from services.adequacy import ram_inputs as R
from services.pypsa_service import PyPSAService
from tests.assurance_acceptance.support import approval, public_text
from tests.test_answer_assurance import checked  # noqa: F401
from tests.test_copt_assurance import ask, classical, fleet, private_store, published  # noqa: F401
from tests.test_workflow_tools import baseline  # noqa: F401

PROFILE = "copt-screening/1"
SCOPE = {"version": 1, "profile": PROFILE, "entity_id": "network"}
KEY = "stored_inputs_notes"


def _ok(_items):
    return None


def _windows(d, n=1):
    R.save_windows(
        d,
        R.load_windows(d).version,
        [{"component": "thermal1", "start_h": i, "end_h": i + 1} for i in range(n)],
        _ok,
    )


def _groups(d):
    R.save_groups(
        d,
        R.load_groups(d).version,
        [
            {
                "name": "gas",
                "kind": "gas_supply",
                "members": ["thermal1", "thermal2"],
                "beta": 0.1,
            }
        ],
        _ok,
    )


def _folder(ctx):
    d = pathlib.Path(ctx.storage_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _copt_rows():
    """The not-modelled rows the real /copt response carries, in its order."""
    import routers.results as routes

    return [
        r["shown"]
        for r in routes.get_copt()["assumptions"]
        if r.get("source") == "not_modelled"
    ]


def _evidence(frames):
    return records.evidence(
        records.actor_id(), approval(frames)["receipt"]["evidence_ids"][0]
    )


STORED = {
    "neither": lambda d: None,
    "groups": _groups,
    "windows": _windows,
    "both": lambda d: (_groups(d), _windows(d, 2)),
    "unreadable windows": lambda d: (d / R.MW_FILE).write_text("not json"),
    "unreadable groups": lambda d: (d / R.CC_FILE).write_bytes(b"{not json"),
}


@pytest.mark.parametrize("case", list(STORED))
def test_the_chat_answer_carries_the_rows_copt_shows(classical, checked, case):
    STORED[case](_folder(classical))
    rows = _copt_rows()
    assert bool(rows) == (case != "neither")
    if case.startswith("unreadable"):
        assert "cannot be read" in rows[0]  # never "none stored" (GK A (48) G4-2)
    values = published(
        classical,
        {"screening_lole": 1.68, "screening_eue": 58.8, "screening_lolp_max": 0.28},
    )
    frames = ask(checked, classical, values)
    text = public_text(frames)
    for row in rows:
        assert row in text
    assert "not modelled here" in text if rows else "not modelled here" not in text
    stored = _evidence(frames)
    assert stored.get(KEY, []) == rows
    assert (KEY in stored) == bool(rows)  # no key at all when nothing is stored
    assert KEY not in stored["raw"]


def test_saving_windows_changes_no_digest_and_the_note_still_reaches_notes(
    classical, checked
):
    owner = records.actor_id()
    scope = {**SCOPE, "project_id": classical.project_uuid, "retain": False}
    before_raw = calculations.scoped_source(classical, dict(SCOPE))
    before = records.capture_scoped(owner, dict(scope))
    _windows(_folder(classical))
    after_raw = calculations.scoped_source(classical, dict(SCOPE))
    after = records.capture_scoped(owner, dict(scope))
    # The raw, its digest and the conversation's run key (digest of the live source).
    assert after_raw == before_raw
    assert records.digest(after_raw) == records.digest(before_raw)
    assert (
        after["source_sha256"] == before["source_sha256"] == records.digest(before_raw)
    )
    assert KEY not in before and after[KEY] == _copt_rows()
    # Equal identity apart from the per-record id, times and the note.
    volatile = {"evidence_id", "expires_at", "validity", KEY}
    assert {k: v for k, v in after.items() if k not in volatile} == {
        k: v for k, v in before.items() if k not in volatile
    }
    assert after["validity"]["warnings"] == before["validity"]["warnings"]
    # The public record is byte-equal with and without the note.
    strip = {"evidence_id", "expires_at", "validity"}
    assert records.digest(
        {k: v for k, v in records.public(after).items() if k not in strip}
    ) == records.digest(
        {k: v for k, v in records.public(before).items() if k not in strip}
    )
    assert KEY not in records.public(after)
    # The note reaches notes() from the record, after the calculation's own lines.
    lines = copt_calculations.notes(after["raw"], after[KEY])
    own = copt_calculations.notes(before["raw"])
    assert lines[: len(own)] == own and lines[len(own) :] == after[KEY]


def test_public_is_byte_equal_with_and_without_the_note(classical, checked):
    owner = records.actor_id()
    record = records.capture_scoped(
        owner, {**SCOPE, "project_id": classical.project_uuid, "retain": False}
    )
    noted = {**record, KEY: ["1 maintenance window stored, not modelled here"]}
    assert records.digest(records.public(noted)) == records.digest(
        records.public(record)
    )


def test_the_calculations_own_context_folder_is_read_never_the_active_one(
    classical, tmp_path
):
    _windows(_folder(classical))
    other = tmp_path / "other"
    other.mkdir()
    assert PyPSAService.get_active_context() is classical
    assert (
        calculations.stored_disclosures(SimpleNamespace(storage_dir=str(other)), SCOPE)
        == []
    )
    _groups(other)
    assert calculations.stored_disclosures(
        SimpleNamespace(storage_dir=str(other)), SCOPE
    ) == [R.not_modelled_note(other)]
    assert calculations.stored_disclosures(SimpleNamespace(), SCOPE) == []
    assert calculations.stored_disclosures(classical, SCOPE) == [
        R.maintenance_note(classical.storage_dir)
    ]
    # Only the COPT profiles disclose stored inputs.
    assert (
        calculations.stored_disclosures(
            classical, {**SCOPE, "profile": "network-linear-cost/1"}
        )
        == []
    )


def test_an_earlier_answer_keeps_the_note_it_was_captured_with(classical, checked):
    values = published(
        classical,
        {"screening_lole": 1.68, "screening_eue": 58.8, "screening_lolp_max": 0.28},
    )
    first = ask(checked, classical, values)
    old_id = approval(first)["answer_id"]
    old_text = checked.client.get("/api/chat/answers/" + old_id).json()
    _windows(_folder(classical))
    # A pre-72b-shaped record (no key) and its answer read back unchanged.
    assert KEY not in _evidence(first)
    assert checked.client.get("/api/chat/answers/" + old_id).json() == old_text
    assert "not modelled here" not in public_text(first)
    # A COPT answer is never frozen for a follow-up (its scope carries no
    # snapshot window: unsupported_snapshot_scope), so no replay re-reads a file.
    second = ask(checked, classical, values)
    assert "1 maintenance window stored, not modelled here" in public_text(second)
    second_id = approval(second)["answer_id"]
    second_text = checked.client.get("/api/chat/answers/" + second_id).json()
    _windows(_folder(classical), 3)
    # Read back after the file changed: the note it was captured with, never the live file's.
    assert _evidence(second)[KEY] == ["1 maintenance window stored, not modelled here"]
    assert checked.client.get("/api/chat/answers/" + second_id).json() == second_text
    third = ask(checked, classical, values)
    assert "3 maintenance windows stored, not modelled here" in public_text(third)
    assert "3 maintenance windows" not in public_text(second)


def test_a_note_that_fails_to_read_never_fails_the_capture(
    classical, checked, caplog, monkeypatch
):
    owner = records.actor_id()
    scope = {**SCOPE, "project_id": classical.project_uuid, "retain": False}
    # A real bad file: the windows file's name is taken by a directory. /copt
    # and the chat both say it cannot be read, never "none stored".
    (_folder(classical) / R.MW_FILE).mkdir()
    record = records.capture_scoped(owner, dict(scope))
    assert record["facts"] and record[KEY] == _copt_rows() == [
        R.maintenance_note(classical.storage_dir)
    ]
    assert "cannot be read" in record[KEY][0]
    # Any other failure (here a project folder that is not a path) says the
    # inputs could not be checked, never "none stored" (GK A (59) K3), is
    # logged with its traceback and never fails the capture.
    # The figures need the folder too, for the unit sizes (E4-56), so it goes
    # bad once they are there.
    source = copt_calculations.source

    def then_the_folder_goes(*args):
        raw = source(*args)
        monkeypatch.setattr(classical, "storage_dir", 1)
        return raw

    monkeypatch.setattr(copt_calculations, "source", then_the_folder_goes)
    with caplog.at_level(logging.WARNING):
        record = records.capture_scoped(owner, dict(scope))
    assert record["facts"] and record[KEY] == [
        "Stored reliability inputs (common-cause groups, maintenance windows) "
        "could not be checked for this note."
    ]
    logged = [r for r in caplog.records if "stored inputs" in r.getMessage()]
    assert logged and logged[0].exc_info


def _key_uses():
    """(file, kind) for each use of the key's string in the app code."""
    import ast

    root = pathlib.Path(__file__).resolve().parents[1]
    found = []
    for path in [
        *root.glob("harness/**/*.py"),
        *root.glob("services/**/*.py"),
        *root.glob("routers/**/*.py"),
    ]:
        text = path.read_text()
        if KEY not in text:
            continue
        tree = ast.parse(text)
        parents = {
            child: node
            for node in ast.walk(tree)
            for child in ast.iter_child_nodes(node)
        }
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Constant) and node.value == KEY):
                continue
            up = parents[node]
            if isinstance(up, ast.Dict):
                kind = "write"
            elif isinstance(up, ast.Set):
                kind = "hidden"
            elif isinstance(up, ast.Expr):
                kind = "docstring"
            else:
                kind = "read"
                while not (
                    isinstance(up, ast.Call)
                    and getattr(up.func, "attr", None) == "notes"
                ):
                    up = parents.get(up)
                    if up is None:
                        kind = "read outside notes()"
                        break
                else:
                    kind = "read by " + ast.unparse(up.func)
            found.append((path.relative_to(root).as_posix(), kind))
    return sorted(found)


def test_only_the_copt_notes_call_reads_the_key():
    """K4: the key is written by the capture, hidden by public(), and read only
    to word the COPT notes; no verdict-making caller reads it."""
    assert [u for u in _key_uses() if u[1] != "docstring"] == [
        ("harness/assurance.py", "read by assurance_metrics.copt_screen.notes"),
        ("services/assurance_records.py", "hidden"),
        ("services/assurance_records.py", "write"),
    ]
