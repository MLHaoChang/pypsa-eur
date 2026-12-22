# SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur>
# SPDX-License-Identifier: MIT
# Solve one case of variants.py and its investment case: run.sh <variant> <output folder> [<python run between the solve and the case>]
# PY is a Python with the app's packages.
set -e
here=$(cd "$(dirname "$0")" && pwd); out=$(realpath "$2"); cd "$here/../../../../pypsa-gui/backend"
mapfile -t a < <(${PY:-python} "$here/variants.py" "$1")
TID=${a[0]} PATCH="$(printf '%s\n' "${a[@]:1}")" AFTER="$3" OUT=$out/v_$1.pkl PYTHONPATH=$PWD:$PWD/../.. \
  ${PY:-python} -m pytest -q -s -p tests.conftest --rootdir=. -c pytest.ini "$here/dump_case.py"
