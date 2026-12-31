# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
#
# SPDX-License-Identifier: MIT
"""Fetch the demonstration's year of hours, with its measured load, to a place outside the repository.

The load's licence was not found, so the file is not stored here. Run by hand::

    python -I fetch_measured_year.py /tmp/measured_year.csv

The file downloaded on 30 December 2026 (from a clone at this commit) had the hash below.
"""

import hashlib
import sys
import urllib.request

URL = (
    "https://raw.githubusercontent.com/Microgrids-X/Microgrids.py/"
    "289da9f3270c6d3a8e8c99e7cae268c63a3d9c31/examples/data/Ouessant_data_2016.csv"
)
SHA256 = "5d8c77ec15e104b4412733033fe550c35c3dfa45f8301a666d0406af36331c06"


def main(out: str) -> None:
    with urllib.request.urlopen(URL, timeout=60) as response:
        data = response.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != SHA256:
        sys.exit(f"the file has changed: sha256 {digest}, expected {SHA256}")
    with open(out, "wb") as fh:
        fh.write(data)


if __name__ == "__main__":
    main(sys.argv[1])
