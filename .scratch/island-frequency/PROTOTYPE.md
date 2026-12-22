# Prototype of the corrected island frequency check (E3-01, 02, 03, 04, 08)

Not for merge. On #3124 (`ac98fd6f72`). Nothing changes unless `FREQ_PROTO` names a correction, for example
`FREQ_PROTO=1,2,3,4,8`.

- 1: rate of change over the steepest window anywhere in the event.
- 2: battery energy at the hour. An empty battery gives no upward power, a full one no downward power, in the events and
  in the island flow they start from. An hour an empty battery leaves without an island fails.
- 3: a UPS carries its rating at most and fails by name when its IT load is larger.
- 4: the run goes on until every UPS load is back, every genset has joined and the tail is steady, at most 600 s.
- 8: a UPS that runs out of energy, or whose load is not back, fails the event.

How the stored energy reaches the check: e(t-1) is read from `island_unit_hourly.csv` (`soc_start_mwh`) as before. The
floor, capacity and efficiencies are not in that table yet, so `frequency.BATTERY` must be filled first:
`{unit: {"floor_mwh", "e_max_mwh", "eta_out", "eta_in"}}`. `proto_run.py.txt` does that from the solved `network.nc` and
prints which rows change: `python proto_run.py <run dir with network.nc> <out dir>`. An empty `BATTERY` switches
correction 2 off without a word. Signatures are unchanged; `Unit` has two new fields, `e_out` and `e_in` (MWh).

Not in it: "not checked" for a battery without stored energy, the minutes a battery lasts after the event, the cuts.
