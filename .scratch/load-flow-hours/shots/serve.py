# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
import os

import uvicorn
from services import ac_pf_service as a

real = a._flow_and_capture


def f(*x, **k):
    if os.path.exists(os.environ["FAILFLAG"]):
        raise KeyError(None)
    return real(*x, **k)


a._flow_and_capture = f
uvicorn.run("main:app", port=8000)
