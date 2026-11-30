# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT

"""
Minimal random test order for pytest, no dependency (pytest-randomly is not installed).

Load with ``-p pytest_shuffle`` and ``PYTHONPATH`` holding this folder, and set
``PYTEST_SHUFFLE_SEED``. It shuffles the collected items across all files.
"""

import os
import random


def pytest_collection_modifyitems(config, items):
    seed = os.environ.get("PYTEST_SHUFFLE_SEED")
    if seed is not None:
        random.Random(seed).shuffle(items)
