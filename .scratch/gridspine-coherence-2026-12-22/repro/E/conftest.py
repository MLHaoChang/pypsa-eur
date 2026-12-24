# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# ruff: noqa
# Throwaway evidence script of the 2026-12-22 coherence review; see ../../README.md.
import sys

sys.path.insert(0, "/home/user/pypsa-eur/pypsa-gui/backend")
from tests.conftest import *  # noqa
from tests.conftest import (
    _auth_db,
    _acting_user,
    _reset_tenant_tables,
    _clean_llm_profiles,
    _clean_assurance_records,
    _returned_assurance_shapes,
    _site_located,
)  # noqa
