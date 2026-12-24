"""The app's services. Importing the package keeps PyPSA from calling out.

PyPSA asks GitHub for its newest version inside a process's first read of a
network, with no time limit, while the app holds the one netCDF lock. The
variable is read when PyPSA is imported and reaches the child processes. An
operator who sets it in the shell keeps their choice; the app's ``.env`` files
are read later and do not change it.
"""

import os
import sys

if "PYPSA_GENERAL__ALLOW_NETWORK_REQUESTS" not in os.environ:
    os.environ["PYPSA_GENERAL__ALLOW_NETWORK_REQUESTS"] = "false"
    if "pypsa" in sys.modules:  # imported first: it has read the variables already
        sys.modules["pypsa"].options.general.allow_network_requests = False
