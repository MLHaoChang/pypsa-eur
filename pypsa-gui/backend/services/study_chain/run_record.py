# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
What the user's own optimisation records on the study chain of the project it ran on (issue 78 of
``dc-template-study-chain``): today the inputs stage.

The solve queue and the direct run make one ``RunRecord`` per run. ``read_inputs`` runs at the start of the run, under
the lock the run holds on its network, so an edit made later leaves the stage out of date. ``write`` runs once the run
has finished; a run that failed, was stopped or was replaced never gets there. Neither can fail the run: a record that
cannot be written leaves the stage as it was, and the run's log says so.

A run that the assistant or Guided starts solves a captured copy of the project; it counts once its result has become
the project's (``solve_queue._apply_capture``), and not otherwise.

Every optimisation counts: full, rolling, year by year and with fixed sizes. A load flow alone does not, since it
decides nothing. Nor do the solves inside a study, which call the solver themselves, or a "Three futures" copy, whose
stages belong to its own run.
"""

from __future__ import annotations

import functools
import logging
import pathlib

from services import project_meta, study_chain
from services.study_chain import bundle as B

logger = logging.getLogger(__name__)

#: The stages a finished optimisation marks as done.
STAGES = ("inputs",)
NOT_WRITTEN = (
    "[PHASE] The run has finished, but its study record could not be written. "
    "The study step “Inputs and assumptions” stays as it was."
)


class ProjectGone(RuntimeError):
    """The project's folder no longer holds a project."""


class RunRecord:
    """One run's record on the project in ``project_dir``; None (a project that was never saved) records nothing.
    ``read_from``: the folder a captured run reads instead of the project's."""

    def __init__(self, project_dir, config, log_queue, *, read_from=None) -> None:
        self._dir = pathlib.Path(project_dir) if project_dir else None
        self._read_from = pathlib.Path(read_from) if read_from else self._dir
        self._optimises = getattr(config, "mode", None) == "lopf"
        self._log = log_queue
        self._rows: list | None = None

    def through(self, state_update):
        """``state_update``, the run's own state writer, with ``read_inputs`` on it: the solver calls it as it takes
        the inputs. Only the user's own runs pass such a writer (as for ``solve_snapshot.keeper``)."""

        @functools.wraps(state_update)
        def own(**kw):
            state_update(**kw)

        own.on_inputs = self.read_inputs
        return own

    def read_inputs(self) -> None:
        """The ledger as the run reads it."""
        if self._dir is None or not self._optimises:
            return
        try:
            self._rows = study_chain._ledger(self._read_from)[0]
        except Exception:  # noqa: BLE001 - said by `write`
            logger.exception("the run's assumption rows cannot be read")

    def write(self) -> None:
        """Mark the stages of a finished run."""
        if self._dir is None or not self._optimises:
            return
        try:
            overrides, problem = project_meta.read_key_checked(
                self._dir, B.OVERRIDES_KEY
            )
            if overrides is not None:
                return
            if problem or self._rows is None:
                raise study_chain.StudyChainStoreError(
                    problem or "the assumption rows could not be read"
                )
            study_chain.record_stage(
                self._dir, "inputs", all_rows=self._rows, guard=self._still_there
            )
        except Exception:  # noqa: BLE001 - the run itself is fine
            logger.exception("the run's study record was not written")
            self._log.put(NOT_WRITTEN)

    def _still_there(self, _stored) -> None:
        # under the lock of the write; a deleted project's folder is moved away, so no write can bring it back
        if not project_meta.meta_path(self._dir).is_file():
            raise ProjectGone("the project's folder no longer holds a project")
