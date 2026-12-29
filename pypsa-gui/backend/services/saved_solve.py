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
import logging
from pathlib import Path
from typing import get_args, get_type_hints

from fastapi import HTTPException

from services.provenance_graph import runs
from services.provenance_graph.runs import SavedRun

logger = logging.getLogger(__name__)

#: Beside a study run's results: ``{state, reason, network, network_sha256, solved}``.
CHECK_FILE = "solve_check.json"
#: The longest text a check file may hold: a path, a reason or a digest.
_LONGEST = 4096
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


def refuse_flow_only(project_dir, name: str = "") -> None:
    """A 422 for a project whose saved network holds only an AC power flow over investment periods, saved before the
    app refused it (``saved_flow_only``): it is not solved, and the file's flow tables are no dispatch."""
    from routers.projects import saved_flow_only

    if why := saved_flow_only(Path(project_dir)):
        whose = f"Project '{name}'" if name else "The source project"
        raise HTTPException(status_code=422, detail=f"{whose} is not solved. {why}")


def require(project_dir, name: str = "") -> SavedRun:
    """The saved project's run; a 409 when its dispatch is out of date, a 422 when it saved only a flow that is not
    kept (``refuse_flow_only``). ``none`` (never solved) and ``unknown`` (not verified) come back to the caller."""
    from services.ic_sensitivity import StepStale

    try:
        run = runs.saved_run_state(project_dir, name)
    except StepStale as exc:
        raise moved(name) from exc
    except Exception as exc:  # noqa: BLE001
        # An unreadable project file or sidecar, whatever its shape: nothing vouches for the dispatch (ADR-0001).
        logger.warning(
            "saved project %s could not be judged", project_dir, exc_info=True
        )
        raise out_of_date(name, runs.UNREADABLE) from exc
    if run.state == "out_of_date":
        raise out_of_date(name, run.reason)
    if run.state == "none":
        refuse_flow_only(project_dir, name)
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
    """The run's recorded check; None when it has none (made before solves were checked) or it is not one this
    app writes: the file may have come in a project bundle."""
    try:
        data = json.loads((Path(run_dir) / CHECK_FILE).read_text())
    except (OSError, ValueError, RecursionError):
        return None

    def text(value) -> bool:
        return isinstance(value, str) and len(value) <= _LONGEST

    if not isinstance(data, dict):
        return None
    solved = data.get("solved")
    whole = (
        data.get("state") in get_args(get_type_hints(SavedRun)["state"])
        and (data.get("reason") is None or text(data["reason"]))
        and text(data.get("network"))
        and text(data.get("network_sha256"))
        and (
            solved is None
            or (
                isinstance(solved, list)
                and len(solved) == 2
                and text(solved[0])
                and (solved[1] is None or text(solved[1]))
            )
        )
    )
    return data if whole else None


def same_solve(check: dict, network) -> bool:
    """Whether ``network`` still holds the solve a run's ``check`` recorded: the same file, or a file saved
    again whose solve is current and was made from the same inputs (a finance edit)."""
    same_file = runs.file_sha256(network) == check.get("network_sha256")
    # A run that recorded no dispatch is judged again: the gate refuses a flow saved alone, whatever the file.
    if same_file and check.get("state") != "none":
        return True
    if not same_file and not check.get("solved"):
        return False
    try:
        now = require(Path(network).parent)
    except HTTPException as exc:
        # A refusal in plain words (not solved) and "try again" are the caller's answer.
        if (
            not isinstance(exc.detail, dict)
            or exc.detail["error_kind"] == "saved_solve_moved"
        ):
            raise
        return False
    return same_file or (
        now.solved is not None and list(now.solved) == list(check["solved"])
    )


def sentence(exc: BaseException) -> str:
    """A refusal as a job's error shows it: the message, never the detail dict."""
    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict) and detail.get("message"):
        return str(detail["message"])
    return f"{type(exc).__name__}: {detail if detail is not None else exc}"
