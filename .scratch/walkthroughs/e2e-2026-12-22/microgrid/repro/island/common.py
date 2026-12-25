# ruff: noqa  (audit repro script, run by hand)
import json
import pathlib
import shutil

S = pathlib.Path(__file__).parent
from services import project_registry

from tests import test_campus_electrical_service as _ces

user_and_db = _ces.user_and_db


def make(user_and_db, tid, name=None):
    import sys

    sys.path.insert(0, "project_templates")
    import eh_templates as T

    db, user = user_and_db
    row = project_registry.create_root(db, user, name or tid)
    d = project_registry.ensure_project_dir(row)
    shutil.copy(S / f"{tid}.nc", d / "network.nc")
    (d / "island_config.json").write_text(json.dumps(T.island_config(tid)))
    (d / "solver_config.json").write_text(json.dumps(T.solver_config(tid)))
    return row, d, T
