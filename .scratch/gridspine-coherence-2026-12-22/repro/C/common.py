# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
import os, sys, logging, warnings, tempfile

warnings.filterwarnings("ignore")
sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "x")
os.environ.setdefault("PYPSA_GUI_DATA_DIR", tempfile.mkdtemp())
logging.disable(logging.WARNING)
import pandas as pd, numpy as np, pypsa
from project_templates import eh_templates as T
from services import period_utils as P
