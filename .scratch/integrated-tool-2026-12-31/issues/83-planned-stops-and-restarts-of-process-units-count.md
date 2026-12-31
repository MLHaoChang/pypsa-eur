# Planned stops and restarts of process units count

Status: ready-for-agent
Blocked by: -
Size: 2 PRs
Can start before the new pages: yes; #3295 changes the failure data of the same units, whichever lands second takes master in

Package B5 a of `../plan.md`, step 2 of its order. Builder track: **Process sites**. Led by: planning lead. Reviewed by: GK A2, SP18.

## What

Checked on master 01dbd662. Shown or asked today, and without effect:

- **Planned stops.** A project can hold maintenance windows. The simulation of electricity takes them out of service (`mc_loop_runner.py:599`). The simulation of products (`product_system.py`, `product_reliability.py`, `product_dispatch.py`) doesn't read them, and studies only note "stored, not modelled here" (`ram_inputs.py:647`).
- **Restart time.** `restart_time_h` of a process unit is read by the dip screen only (`gridspine/drivers/process_chain.py`).
- **Failures** of mills, crusher, flotation and synthesis: ranges exist (`assumed_ranges.py:118` on); the templates' data come with #3295. Nothing to do here but the test below.

PR 1: windows take process units out in the plan and in the product simulation, by the rule `ram_inputs.apply_windows_to_fleet` already has. The planned stop counts once, never again as a failure. Until a study counts them, it says so beside its figure, not in a note at the end.
PR 2: after a trip or an outage a process unit stays off for its restart time; its output is lost for these hours. Empty means "not entered" and is named; it is never read as 0 without a word.

## Done when

- A mill of 100 t/h with a planned stop of 240 h: 24,000 t less, before the stock and the make-up help. By hand.
- One trip of 1 h with a restart time of 4 h loses 5 h of output.
- The concentrator and the ammonia template before and after; what moves goes to the owner first.
- No page says "not counted yet" for a stop that a study counts.

## Takes in

"Planned stops" and "Restart time after a trip" of the template review; the maintenance point of `.scratch/mining-default-window/spec.md`

## Not in it

The calendar page (task 50). Overhaul that changes a unit (task 34). Extra energy for a restart: the sites state none, so the result goes on saying so.
