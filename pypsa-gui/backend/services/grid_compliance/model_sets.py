"""The project's model-set store (GC-04e): where a frozen GC-01 ``ModelSet``
lives, so a campus study can cite it.

One JSON file per model set, ``<folder>/<model_set_id>.json``, holding
``gridspine.schema.model_set.to_dict``. The folder is ``MODEL_SETS_DIR`` beside
the grid-compliance tracker (``tracker.model_sets_dir``), so it travels with
the project as the tracker does; the tracker's freeze writes it under its lock.
Reading a file rebuilds the model set from its frozen data (``from_dict``), so
a file edited after the freeze, or named for another id, is never cited:
``matching`` skips it with a warning, as it skips a file it cannot read.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from services.atomic_io import atomic_write_text

# Guarded like campus_electrical_service: a build without gridspine still
# imports the tracker; its freeze then answers 503 (``ce.require_engine``).
try:
    from gridspine.schema.contracts import ContractError
    from gridspine.schema.model_set import VARIANTS, from_dict, model_hash, to_dict
except ImportError:  # pragma: no cover - build-shape branch
    ContractError = ValueError
    VARIANTS = ()
    from_dict = model_hash = to_dict = None

logger = logging.getLogger(__name__)

#: The store's folder, beside the grid-compliance tracker file.
MODEL_SETS_DIR = "model_sets"


def save(folder: Path, ms) -> Path:
    """Write ``ms`` to the store at ``folder``; the same model set (same id)
    is written again in place."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{ms.model_set_id}.json"
    atomic_write_text(
        path, json.dumps(to_dict(ms), indent=1, sort_keys=False, allow_nan=False)
    )
    return path


def read(path: Path):
    """The model set stored at ``path``, checked (``from_dict``) and refused
    when the file is named for another id."""
    ms = from_dict(json.loads(Path(path).read_text(encoding="utf-8")))
    if Path(path).name != f"{ms.model_set_id}.json":
        raise ContractError(
            f"stored model set {ms.model_set_id!r} is filed as {Path(path).name}"
        )
    return ms


def matching(folder: Path, spec, citable) -> tuple | None:
    """``(model_set, variant)``: the stored model set whose id is in
    ``citable`` (a fresh freeze, GK A2 G6) and of which ``spec`` (a campus
    description) is a frozen variant; None when none is. A variant matches when
    its ``model_hash`` is ``spec``'s, so a campus edited after its freeze
    matches nothing. Of several, the one frozen last, then the greatest id."""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    found = model_hash(spec)
    hits = []
    for path in sorted(folder.glob("*.json")):
        if path.stem not in citable:
            continue
        try:
            ms = read(path)
        except (
            ContractError,
            OSError,
            UnicodeDecodeError,
            ValueError,
            TypeError,
            KeyError,
        ) as exc:
            logger.warning("model set %s not read, so never cited: %s", path.name, exc)
            continue
        hits += [
            ((ms.created_utc, ms.model_set_id), ms, v)
            for v in VARIANTS
            if ms.model_hashes[v] == found
        ]
    if not hits:
        return None
    _, ms, variant = max(hits, key=lambda h: h[0])
    return ms, variant
