"""
gridspine. Importing the package keeps PyPSA from calling out.

PyPSA asks GitHub for its newest version inside a process's first read of a
network, with no time limit. The variable is read when PyPSA is imported and
reaches child processes; an operator who sets it in the shell keeps their
choice. The app's ``services`` package does the same, as it runs without gridspine.
"""

import os
import sys

if "PYPSA_GENERAL__ALLOW_NETWORK_REQUESTS" not in os.environ:
    os.environ["PYPSA_GENERAL__ALLOW_NETWORK_REQUESTS"] = "false"
    if "pypsa" in sys.modules:  # imported first: it has read the variables already
        sys.modules["pypsa"].options.general.allow_network_requests = False
