"""The project's model-set store (GC-04e): where a frozen GC-01 ``ModelSet``
lives, so a campus study can cite it.

One JSON file per model set, ``<folder>/<model_set_id>.json``, holding
``gridspine.schema.model_set.to_dict``. The folder is the campus folder's
``MODEL_SETS_DIR``. Reading a file rebuilds the model set from its frozen data
(``from_dict``), so a file edited after the freeze is never cited: ``matching``
skips it with a warning, as it skips a file it cannot read.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from gridspine.schema.contracts import ContractError
from gridspine.schema.model_set import VARIANTS, from_dict, model_hash, to_dict
from services.atomic_io import atomic_write_text

logger = logging.getLogger(__name__)

#: The store's folder, under the project's campus folder.
MODEL_SETS_DIR = "model_sets"


def save(folder: Path, ms) -> Path:
    """Write ``ms`` to the store at ``folder``; the same model set (same id)
    is written again in place."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{ms.model_set_id}.json"
    atomic_write_text(path, json.dumps(to_dict(ms), indent=1, sort_keys=False, allow_nan=False))
    return path


def matching(folder: Path, spec) -> tuple | None:
    """``(model_set, variant)``: the stored model set of which ``spec`` (a
    campus description) is a frozen variant, the one frozen last when several
    are; None when none is. A variant matches when its ``model_hash`` is
    ``spec``'s, so a campus edited after its freeze matches nothing."""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    found = model_hash(spec)
    best = None
    for path in sorted(folder.glob("ms-*.json")):
        try:
            ms = from_dict(json.loads(path.read_text(encoding="utf-8")))
        except (ContractError, OSError, UnicodeDecodeError, ValueError, TypeError, KeyError) as exc:
            logger.warning("model set %s not read, so never cited: %s", path.name, exc)
            continue
        for variant in VARIANTS:
            if ms.model_hashes[variant] == found and (best is None or ms.created_utc > best[0].created_utc):
                best = (ms, variant)
    return best
