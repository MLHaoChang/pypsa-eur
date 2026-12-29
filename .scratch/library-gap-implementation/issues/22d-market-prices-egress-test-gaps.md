# ENTSO-E egress guard: three test gaps

Status: ready-for-agent

From the second pass on #3031 (not blocking):

1. `set_org_enabled(<unknown org>, False)` raises `NoOrg` (without the check: a 503 instead of a 409, and nothing changes).
2. `changed_row(..., channel="bogus")` raises `ValueError`.
3. The goal "ENTSO-E kill switch" returns the switch entry.
