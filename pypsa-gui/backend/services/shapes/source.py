"""Which network and settings a shape is read from, and which shapes there are.

The open project when it is open, else its saved files, and the answer says which. Reading changes nothing: no undo
step, no file, no cleared result.
"""

from __future__ import annotations

import importlib
import json
import logging
import pkgutil
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from services import shapes, template_marker
from services.dispatch_status import dispatch_status, edit_kept
from services.solver import partial_dispatch

logger = logging.getLogger(__name__)

OPEN, SAVED = "the open project", "the saved project"
#: How long a read waits for an edit of the open project to finish.
BUSY_SECONDS = 5.0


class ShapeUnavailable(Exception):
    """The project cannot be read now. ``status`` is the HTTP status of the refusal."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@dataclass
class Source:
    """What one read sees. ``config`` carries the settings as attributes; ``problems`` names what cannot be read."""

    network: object
    config: object
    island: dict | None
    state: str
    solved: bool
    out_of_date: bool
    problems: dict = field(default_factory=dict)
    marker: dict | None = None


def kinds() -> dict:
    """``{KIND: module}`` of every shape module in the package."""
    out = {}
    for info in pkgutil.iter_modules(shapes.__path__):
        module = importlib.import_module(f"{shapes.__name__}.{info.name}")
        if hasattr(module, "KIND"):
            out[module.KIND] = module
    return out


@contextmanager
def open_or_saved(registry_key: str, directory: Path):
    """The ``Source`` of the project at ``registry_key``, held still while the caller reads it."""
    from services.pypsa_service import PyPSAService

    ctx = PyPSAService.get_context(registry_key)
    if ctx is None:
        yield _saved(Path(directory))
        return
    if not ctx.mutation_lock.acquire(timeout=BUSY_SECONDS):
        raise ShapeUnavailable(
            409,
            "The project is busy with another change or a solve. Try again when it has ended.",
        )
    try:
        with ctx.solver_state_lock:
            config = ctx.solver_state.get("solver_config")
        yield _source(ctx.network, config, Path(directory), OPEN, {}, ctx)
    finally:
        ctx.mutation_lock.release()


def _saved(directory: Path) -> Source:
    import pypsa

    from services.pypsa_service import PyPSAService
    from services.solver.earlier_results import drop_a_plan_with_gaps

    path = directory / "network.nc"
    if not path.is_file():
        raise ShapeUnavailable(404, "The project has no saved network.")
    n = pypsa.Network()
    try:
        with PyPSAService.get_netcdf_io_lock():
            n.import_from_netcdf(str(path))
            drop_a_plan_with_gaps(n)
    except Exception as exc:  # noqa: BLE001  a damaged file raises many kinds
        logger.warning(
            "shapes: the saved network cannot be read (%s)", type(exc).__name__
        )
        raise ShapeUnavailable(422, "The saved network cannot be read.") from None
    problems: dict = {}
    config = None
    settings = directory / "solver_config.json"
    if settings.exists():
        try:
            raw = json.loads(settings.read_text("utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("not an object")
            config = SimpleNamespace(**{str(k): v for k, v in raw.items()})
        except Exception as exc:  # noqa: BLE001  other bytes than text, not JSON, nested too deep
            logger.warning(
                "shapes: the saved solver settings cannot be read (%s)",
                type(exc).__name__,
            )
            problems["solver settings"] = True
    return _source(n, config, directory, SAVED, problems)


def _source(n, config, directory: Path, state: str, problems: dict, ctx=None) -> Source:
    from services.adequacy.island_config import ContractError, project_island

    island = None
    try:
        island = project_island(directory)
    except ContractError as exc:
        logger.warning(
            "shapes: the island settings cannot be read (%s)", type(exc).__name__
        )
        problems["island settings"] = True
    solved, out_of_date = False, False
    try:
        status = dispatch_status(n, transient={})
        solved = status != "none" and getattr(n, "_objective", None) is not None
        out_of_date = status != "none" and _is_out_of_date(n, status, ctx)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "shapes: whether the project is solved cannot be read (%s)",
            type(exc).__name__,
        )
        problems["results"] = True
    marker = template_marker.read_marker(directory)
    return Source(n, config, island, state, solved, out_of_date, problems, marker)


def _is_out_of_date(n, status: str, ctx) -> bool:
    """``runs.kept_run_stale`` without its write: a value edit that kept the last dispatch leaves the columns
    matching, so the run's own verdict decides, and one that cannot be read counts as out of date."""
    if status == "stale" or partial_dispatch.is_partial(n):
        return True
    if not edit_kept(n):
        return False
    if ctx is None:
        return True
    from services.provenance_graph.runs import read_runs, results_verdicts

    try:
        read = read_runs(ctx)
        state = results_verdicts(read)["optimisation"].state
    except Exception:  # noqa: BLE001
        return True
    return not (state == "fresh" or (read.island_unrecorded and state != "stale"))
