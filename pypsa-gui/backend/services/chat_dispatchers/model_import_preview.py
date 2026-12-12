"""
Model-import preview (project-io 05, S3): the dispatcher for read_import_preview.

A thin wrapper over `GET /api/model-import/preview/{sha256}` for the acting user:
the user id comes from the session, never from the model. A read: it takes no lock
and reaches no write. Schema: `harness/catalogue_tools/model_import_preview.py`.
"""

from __future__ import annotations


def read_import_preview(sha256: str) -> dict:
    """The acting user's live preview `sha256`: counts and rows, capped."""
    from routers.model_import import read_preview as _h
    from services.chat_tools import _route

    return _route(_h, sha256)


DISPATCHERS = {
    "read_import_preview": read_import_preview,
}
