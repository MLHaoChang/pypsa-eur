# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
import os, sys, warnings, logging

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)
sys.path[:0] = ["/home/user/pypsa-eur", "/home/user/pypsa-eur/pypsa-gui/backend"]
sys.dont_write_bytecode = True
from pathlib import Path

OUT = Path(__import__("tempfile").mkdtemp())
import numpy as np, pandas as pd, pandapower as pp, pypsa
