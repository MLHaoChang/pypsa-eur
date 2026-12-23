# The backup proof tries one outage window only

Status: needs-triage

Found by GK A2 in the review of E4-20.

`dc_backup.network_window` picks the window with the most critical energy over all periods, and `_proof` runs that one. In `eh_datacenter_staged` it lies in 2035 (critical peak 51 MW; 17 MW in 2027 and 34 MW in 2030). A period with less load but fewer gensets, or with one that retires later, is never tried, so a plan that fails in 2027 can pass.

Wanted: the window with the most critical energy of each period, or the period with the least left after its gensets, each proved, and the worst reported with its period. The hybrid's string size already uses the period with the least firm gensets (`site_peak.firm_genset_mw` without a period).

Test: two periods, 10 MW then 20 MW of load, with one genset of 10 MW in the first and three in the second, N+1: the second passes, the first fails.
