# ruff: noqa  (audit repro script, run by hand)
import sys

sys.path.insert(0, ".")
from common import *

f, sheets, rows = sys.argv[1], sys.argv[2].split("|"), int(sys.argv[3])
dump(open(f, "rb").read(), sheets if sheets != [""] else None, rows)
