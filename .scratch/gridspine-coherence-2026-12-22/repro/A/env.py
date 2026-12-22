# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
import os, sys, tempfile, logging, warnings

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "x")
for k in (
    "PROJECTS_ROOT",
    "PYPSAGUI_APP_DATA_DIR",
    "LEGACY_ROOT",
    "FLAT_PROJECTS_ROOT",
):
    os.environ.setdefault(k, tempfile.mkdtemp(prefix="traceA-"))
sys.dont_write_bytecode = True
sys.path[:0] = ["/home/user/pypsa-eur/pypsa-gui/backend", "/home/user/pypsa-eur"]
warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
