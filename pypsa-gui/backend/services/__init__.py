"""The app's services. Importing the package keeps PyPSA from calling out.

PyPSA asks GitHub for its newest version inside every read of a network, with
no time limit, while the app holds the one netCDF lock. The variable is read
when PyPSA is imported and reaches the child processes; an operator who sets
it keeps their choice. No network is loaded from a URL anywhere in the app.
"""

import os
import sys

if "PYPSA_GENERAL__ALLOW_NETWORK_REQUESTS" not in os.environ:
    os.environ["PYPSA_GENERAL__ALLOW_NETWORK_REQUESTS"] = "false"
    if "pypsa" in sys.modules:  # imported first: it has read the variables already
        sys.modules["pypsa"].options.general.allow_network_requests = False
