# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
"""
The integrated design of a project (P0): ``GET /api/projects/{name}/integrated-design``.

The read is for everyone who may see the project. It gives the stored result in the words that the page, the report
and the assistant share (``services.integrated_design.words``), and whether it still fits the project. It writes
nothing, opens nothing and waits for no lock: a project that is not open, or is being changed, reads "unknown".

A stored file that is damaged is no error. The answer is then a fixed sentence, and the log has the kind of the
failure without anything from the file.
"""

from __future__ import annotations

import json
import logging
import traceback

from fastapi import APIRouter

from routers.deps import AuthorizedProject, ProjectAccessDep
from services import project_meta, study_chain
from services.integrated_design import inputs, store, words

logger = logging.getLogger(__name__)

router = APIRouter()

#: A larger ``metadata.json`` is not read here. The stored result is at most ``store.MOST_BYTES`` of it.
MOST_FILE_BYTES = 20_000_000


def stored_design(
    proj: AuthorizedProject, most_inputs: int = words.MOST_ROWS
) -> dict:
    """The body of the read, for the report and the assistant too. ``most_inputs``: how many assumed inputs it lists."""
    try:
        path = project_meta.meta_path(proj.directory)
        if path.exists() and path.stat().st_size > MOST_FILE_BYTES:
            logger.warning("integrated design: the project's metadata is too large")
            return words.CANNOT_BE_READ
        ctx = study_chain._resident(proj.name, proj.registry_key)
        now = inputs.now(proj.directory, ctx)
        out = words.view(store.read(proj.directory, now), most_inputs)
        # What cannot be written as JSON would fail after this function, where nothing catches it.
        json.dumps(out, allow_nan=False, ensure_ascii=False).encode()
        return out
    except Exception as exc:  # noqa: BLE001 - a stored file must never fail this read
        # The kind and the place, never the message: that of a failed read can hold a piece of the file.
        where = "".join(traceback.format_tb(exc.__traceback__))
        logger.error(
            "integrated design: cannot be read (%s)\n%s", type(exc).__name__, where
        )
        return words.CANNOT_BE_READ


@router.get("/{name}/integrated-design")
def get_integrated_design(proj: AuthorizedProject = ProjectAccessDep) -> dict:
    return stored_design(proj)
