# The frequency summary and the report do not count a UPS that runs empty

Status: ready-for-agent; partly done (#3187), checked 2026-12-30; left: The island report still counts a UPS as failed when the rule says 'not judged, still on battery when the simulation ended', and never says which UPS runs empty in which event.

`campus_freq_ups.csv` says for each UPS and event whether its battery held out (`autonomy_ok`). The cuts loop reads it (`services/campus_island_verdict.py`), but these do not:

- `campus_freq_summary.json` (`gridspine/drivers/campus_study.py`, `island_frequency_campus`): none of its four lists of failing hours has such an hour;
- the readers of those lists: `run_actions.mg_frequency` (`MG_FREQUENCY_LISTS`) and the island report (`services/campus_island_report.py`), which shows the table but no failure.

So a campus can fail in the cuts loop and read as passing there.

## Wanted

The rule of the cuts loop (GK GridSpine, 22 December 2026), decided once in gridspine and read by all:

- `energy_mwh` above `e_mwh`: failing, "UPS <name> runs empty during <event>";
- `t_online_s` empty with the energy within `e_mwh`: not judged, still on battery at the end of the simulated time (20 s);
- `e_mwh` empty: not judged;
- the event itself failed: only the event is named.

The same for a start from a dead bus that stops before its last block: fewer E4 rows than `pickup_blocks` is a failure, also on a site without a UPS.
