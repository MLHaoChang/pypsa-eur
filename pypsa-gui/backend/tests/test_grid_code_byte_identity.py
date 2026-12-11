"""GRID-04 byte identity (GK A G4-5): a project with no stored grid code gives the same scorecard payload,
campus run settings and report chapter as master did before the setting existed. The literals were taken
on master e110c37b with this same file's ``_digests``."""

import hashlib
import json

import pytest

from services import campus_electrical_service as ce
from services import project_registry
from services.adequacy import grid_readiness as G
from services.reports import chapters
from tests.test_campus_electrical_service import hub, user_and_db  # noqa: F401 - fixtures


def _sha(obj) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, default=str).encode()
    ).hexdigest()


def _digests(project, last_run):
    if last_run is not None:
        (ce.campus_dir(project) / ce.SETTINGS_FILE).write_text(
            json.dumps({**ce.DEFAULTS, "profile": last_run})
        )
    card = G.grid_readiness_for(project, source="saved")
    payload = chapters.grid_readiness_payload(card)
    return {
        # Coherence 07 added the card's one `count`; every other key is still master's, byte for byte.
        "scorecard": _sha({k: v for k, v in card.items() if k != "count"}),
        "chapter": _sha(payload),
        "settings": _sha(
            ce._settings(
                {"k": 1}, ce.profiles(project), *([project] if _takes_project() else [])
            )
        ),
    }


def _takes_project() -> bool:
    import inspect

    return "project" in inspect.signature(ce._settings).parameters


MASTER = {
    None: {
        # moved by #2600: THD limit clause wording
        "scorecard": "5f0c7c5aeced46412adba905200d381dcf8d5e98c3bad374f13fcd5015482834",
        # moved by #2600: THD limit clause wording
        "chapter": "5c71520994232c3eac0f5114b9bb82fb4d9646520234278d1ad87f92bdff503b",
        "settings": "94c9abea905204f610365f212c1c2a80f2ab3578520fd460813fe1ab5e64b67f",
    },
    "us_ieee2800_nerc": {
        "scorecard": "64edfb47ba43f4278dd50a38a1148b071d72ed73d5558f61734ef393fc0b0a92",
        "chapter": "d26fae7917be3baf4fcd01d9ed57acf59eec589f30d9f153167caf3416b74cab",
        "settings": "94c9abea905204f610365f212c1c2a80f2ab3578520fd460813fe1ab5e64b67f",
    },
}


@pytest.mark.parametrize("last_run", [None, "us_ieee2800_nerc"])
def test_no_stored_grid_code_is_byte_identical_to_master(hub, last_run):  # noqa: F811
    got = _digests(hub, last_run)
    assert got == MASTER[last_run]
    assert not (
        project_registry.project_dir(hub) / ce.SUBDIR / "grid_code.json"
    ).exists()
