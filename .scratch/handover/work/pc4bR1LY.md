# Integrated design pages: state on 31 December 2026, session closed

Session: session_01G7qCunx2hNyejGpc4bR1LY. Role: goal page, run, result page, "Use this design" and the report part of
the integrated design. Takes over: session_01G7qCunEoU4EQ21Nzw9RPkd.

## Pull requests: none open

Merged, with their last heads:
- #3365 @dddd6b19368e1b75fae909b65ed1ed80064310df, #3384 @41eab52b7caf33917cdadb0fa8bf8e790cb07e9f,
  #3397 @8f16dffff9e8fbd9121cc04af3835143a7813ae0, #3495 @fec0db139d308f7baf63f0617749aa0b0d3452fb,
  #3548 @fb744f235ec7805e7ef7d728a1054022cb089cfb (batch 70)
- #3564 @d635a2b4902da156c73f2a051092df62adf82a32 (batch 79)
- Earlier: #3144, #3283, #3300, #3313, #3322, #3345

## Unpublished: nothing

- Design, build plan and the source of the owner's page: `claude/integrated-design-pages`
  @9fc6de29bfaf7dafcd0d5ac2a4295dcb0b9f6157, folder `.scratch/integrated-design/pages/`. `prototype/build.mjs` makes the page.
- Notes, tools and the results of the real runs: `claude/integrated-design-notes-wip`
  @2b47cb3dceccbf642ddbf059d434af1ad945fe50, folder `.scratch/integrated-design/session-notes/`
  (later-pr.md, its own tools folder, real-runs).

## Open

1. **The owner's page with the switchgear figures.** The source above has the exact switchgear hours; the page that the
   owner sees has the earlier figures. GK A2 has not confirmed the exact ones, so they are not shown to the owner yet
   (`pages/design.md`, line 132). After the confirmation: build the prototype and publish the page again. The app's own
   pages are not concerned.
2. Small points, each for the next change in its file:
   - `services/integrated_design/candidates.py`: with several names "convert power behind it", not "converts" (UX).
   - `services/adequacy/link_supply.py`: two more sentences that start with "import Link ..." (second pass).
   - `services/integrated_design/inputs.py`, `was_busy`: a project where none of the four own values can be read counts as
     busy, so it is read about 50 times in one second before the same answer comes (Security).
   - `normal_operation.island_of` drops the island settings of a source that stays with a minimum size above 0. Seen,
     not examined further.

## Known limits

- A run cannot end as "Validated": it has no load flow of the outages. The page says so.
- Designs calculated before #3564 read as out of date and need a new run, as after every change in the pinned rules.
- A project that stays busy for more than a second still reads "It cannot be checked ..." until the page opens again or
  the project changes.
- Both real runs ended "Reliability goal not decided", not "reached".

## Measured

Real runs through the pages, from the goal on, on master 6d3dc7ef1b0aa44cbe47ec93f65af76bfd03c375 with the first commit of
#3564: `ROOT=<worktree> PYPSA_COMPOSER_PYTHON=<python> PLAYWRIGHT_MODULE_PATH=<repo>/ node real.mjs "<template>" <folder> [dc]`
- Data Center Energy Hub: 629 s, complete to "Use this design".
- Island Microgrid: 2,587 s; the result was there, "Use this design" was missing. Fixed in #3564; the run was not repeated.

#3564 joined with master 1111b3896: 2,876 backend tests in 33 files pass (`shards.sh <worktree> core`), HiGHS 1.16.1.

## Files only this session should change

None.
