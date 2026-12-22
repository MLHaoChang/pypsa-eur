# ruff: noqa
"""usage: trace.py PORT DATA PROJECT route..."""

import sys
from lib import *

c = login(sys.argv[1], sys.argv[2])
p = sys.argv[3]
c.post(f"/api/projects/{p}/activate").raise_for_status()
for r in sys.argv[4:]:
    q = r.replace("{name}", p)
    c.get(q)
    x = c.get(q)
    print(x.status_code, q)
