# A finished study counts as a run everywhere

Status: needs-triage; partly done, checked 2026-12-30; left: Some screens count a finished study as a run, but the canvas and the snapshot picker still say to run a simulation.
Size: M
Changes an owner decision: No. Extends TE2E-30-2 and DC-STUDY-RUN-1 (fall back to the study's solve, named) to three more places.

## What was seen

After a finished study, Results shows its figures, but the canvas says "Run a simulation to enable", Scenarios says "Solved 0", and the assistant's greeting asks for a run.

## What it should do

- [ ] The canvas results overlay opens on the study's solve and names it.
- [ ] Scenarios counts it, labelled as the study's.
- [ ] The greeting and the snapshot picker use the same signal.

## Notes

`SnapshotPicker.tsx` needs `status.condition` and `solve_time`; `ChatLaunchGreeting.tsx` copies that signal on purpose, so change them together.

## Shots

![05-canvas-after-study](../shots/05-canvas-after-study.small.png)
