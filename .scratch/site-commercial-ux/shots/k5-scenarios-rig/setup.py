"""Bootstrap a scratch app-data dir (creates the dev admin password) for the 15d shots.

    PYPSAGUI_APP_DATA_DIR=<dir> python setup.py
"""
import os
import sys
from pathlib import Path

assert os.environ.get("PYPSAGUI_APP_DATA_DIR"), "set PYPSAGUI_APP_DATA_DIR"
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "pypsa-gui" / "backend"))
os.chdir(sys.path[0])

from app_paths import app_data_dir  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402

with TestClient(app) as c:
    assert c.get("/api/health").status_code == 200
print("seeded", (app_data_dir() / "dev-admin-password").exists())
