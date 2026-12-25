# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
import time as _t

import pytest


class T:  # the watcher's poll, as slow as a loaded machine makes it
    def __getattr__(s, k):
        return getattr(_t, k)

    def sleep(s, x):
        _t.sleep(1.2 if x == 0.25 else x)


@pytest.fixture(autouse=True)
def _slow():
    import services.run_evidence as R

    R.time = T()
    yield
