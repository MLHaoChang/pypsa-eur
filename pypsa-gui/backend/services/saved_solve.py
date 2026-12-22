# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""
The one gate in front of a study that reads a project's saved solve (GridSpine
coherence issue 01): the planning study and the campus study both call it, so
they refuse for the same reasons in the same words.

``require`` judges the saved project (``provenance_graph.runs.saved_run_state``)
and refuses an out-of-date dispatch; ``unchanged`` refuses when the network the
study then read is not the one judged; ``write_check`` keeps the answer beside
the study's results, in a file of its own so the study's manifest is untouched.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import HTTPException

from services.provenance_graph import runs
from services.provenance_graph.runs import SavedRun

#: Beside a study run's results: ``{state, reason, network, network_sha256, solved}``.
CHECK_FILE = "solve_check.json"
#: A study whose source was used before this check existed.
UNCHECKED = "its dispatch was taken before solves were checked"
#: A study whose source network no longer exists, so its verdict cannot be checked again.
GONE = "the project network its dispatch was made from is gone"
#: A study that came in a project bundle: the network its check names is on another machine.
IMPORTED = "it was imported, and the solve behind it is not in this app"


def _whose(name: str) -> str:
    return f"project '{name}'" if name else "the source project"


def out_of_date(
    name: str,
    reason: str,
    fix: str = "Solve the project again and save it, then start the study.",
) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "error_kind": "saved_solve_out_of_date",
            "message": f"The saved results of {_whose(name)} are out of date: {reason}. {fix}",
        },
    )


def moved(name: str) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "error_kind": "saved_solve_moved",
            "message": f"The study could not start: {_whose(name)} was saved while it was being read. Try again.",
        },
    )


def require(project_dir, name: str = "") -> SavedRun:
    """The saved project's run; a 409 when its dispatch is out of date. ``none`` (never solved) and ``unknown``
    (not verified) come back to the caller."""
    from services.ic_sensitivity import StepStale

    try:
        run = runs.saved_run_state(project_dir, name)
    except StepStale as exc:
        raise moved(name) from exc
    except (OSError, ValueError) as exc:
        # An unreadable project file or sidecar: nothing vouches for the dispatch (fail closed, ADR-0001).
        raise out_of_date(name, runs.UNREADABLE) from exc
    if run.state == "out_of_date":
        raise out_of_date(name, run.reason)
    return run


def unchanged(run: SavedRun, name: str, *read: str) -> None:
    """Refuse when a sha256 the study ``read`` is not the network ``run`` judged."""
    if any(sha != run.network_sha256 for sha in read):
        raise moved(name)


def write_check(run_dir, run: SavedRun, network) -> None:
    from services.atomic_io import atomic_write_text

    atomic_write_text(
        Path(run_dir) / CHECK_FILE,
        json.dumps(
            {
                "state": run.state,
                "reason": run.reason,
                "network": str(network),
                "network_sha256": run.network_sha256,
                "solved": run.solved,
            }
        ),
    )


def read_check(run_dir) -> dict | None:
    """The run's recorded check; None when it has none (made before solves were checked) or it does not parse."""
    try:
        data = json.loads((Path(run_dir) / CHECK_FILE).read_text())
    except (OSError, ValueError):
        return None
    return (
        data if isinstance(data, dict) and isinstance(data.get("state"), str) else None
    )


def same_solve(check: dict, network) -> bool:
    """Whether ``network`` still holds the solve a run's ``check`` recorded: the same file, or a file saved
    again whose solve is current and was made from the same inputs (a finance edit)."""
    if runs.file_sha256(network) == check.get("network_sha256"):
        return True
    if not check.get("solved"):
        return False
    try:
        now = require(Path(network).parent)
    except HTTPException as exc:
        if exc.detail["error_kind"] == "saved_solve_moved":
            raise
        return False
    return now.solved is not None and list(now.solved) == list(check["solved"])


def sentence(exc: BaseException) -> str:
    """A refusal as a job's error shows it: the message, never the detail dict."""
    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict) and detail.get("message"):
        return str(detail["message"])
    return f"{type(exc).__name__}: {detail if detail is not None else exc}"
