# ruff: noqa
"""usage: serve.py STORAGE PORT DIST  -- isolated authenticated backend (mirrors composer-fixture.py env)."""

import json, os, secrets, subprocess, sys
from pathlib import Path

repo = Path("/home/user/pypsa-eur")
backend = repo / "pypsa-gui/backend"
storage, port, dist = Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3]
app = storage / "app-data"
app.mkdir(parents=True, exist_ok=True)
env = {
    k: v
    for k, v in os.environ.items()
    if not k.startswith(
        (
            "ANTHROPIC_",
            "OPENAI_",
            "MOONSHOT_",
            "KIMI_",
            "DEEPGRAM_",
            "LIVEKIT_",
            "PYPSA_GUI_",
        )
    )
}
keyf = storage / "secret"
if not keyf.exists():
    keyf.write_text(secrets.token_urlsafe(32))
env.update(
    PYPSAGUI_APP_DATA_DIR=str(app),
    PYPSAGUI_LOCAL_MODE="0",
    DATABASE_URL=f"sqlite:///{app}/f.sqlite",
    PROJECTS_ROOT=str(storage / "projects"),
    LEGACY_ROOT=str(storage / "legacy"),
    FLAT_PROJECTS_ROOT=str(storage / "flat"),
    SECRET_KEY=keyf.read_text(),
    PYTHONDONTWRITEBYTECODE="1",
    PYTHONPATH=f"{backend}{os.pathsep}{repo}",
    FRONTEND_DIST=dist,
    CORS_ALLOWED_ORIGINS=f"http://127.0.0.1:{port}",
    MPLCONFIGDIR=str(storage / "mpl"),
    XDG_CACHE_HOME=str(storage / "cache"),
    OPENBLAS_NUM_THREADS="1",
    OMP_NUM_THREADS="1",
    NO_PROXY="127.0.0.1,localhost",
)
cred = storage / "credentials.json"
if not cred.exists():
    cred.write_text(
        json.dumps(
            {"email": "bench@example.test", "password": secrets.token_urlsafe(24)}
        )
    )
    seed = """
import json,sys
from pathlib import Path
from local_bootstrap import ensure_app_dirs, ensure_schema
from settings import get_settings
ensure_app_dirs(); ensure_schema(get_settings().database_url)
from tools.bootstrap_super_admin import bootstrap_super_admin
from db.session import SessionLocal
from db.models import User
from services.tenancy_service import ensure_personal_org
u = bootstrap_super_admin(**json.loads(Path(sys.argv[1]).read_text()))
with SessionLocal() as db: ensure_personal_org(db, db.get(User, u.id))
"""
    subprocess.run(
        [sys.executable, "-c", seed, str(cred)],
        cwd=backend,
        env=env,
        check=True,
        stdout=subprocess.DEVNULL,
    )
os.chdir(backend)
target = "main:app"
if len(sys.argv) > 4 and sys.argv[4] == "gz":
    env["PYTHONPATH"] += os.pathsep + str(Path(__file__).parent)
    target = "gzapp:app"
os.execvpe(
    sys.executable,
    [
        sys.executable,
        "-m",
        "uvicorn",
        target,
        "--host",
        "127.0.0.1",
        "--port",
        port,
        "--log-level",
        "info",
    ],
    env,
)
