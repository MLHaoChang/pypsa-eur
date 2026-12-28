# A typed declining-balance rate above the legal maximum is accepted

Status: needs-triage
Severity: minor
Area: finance (found while building #3138; read in the code)

A German class typed as `db_<rate>_<years>` is held to its purchase window, but the rate is not compared with the
window's own maximum (`multiple_of_sl`, `max_rate` in the pack). The finance review decides: refuse, or lower to the
maximum and say so.
