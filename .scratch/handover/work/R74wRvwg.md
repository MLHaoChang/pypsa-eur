# R74wRvwg: EMT playback (DC 50 PR-2) and the harmonic findings E6-03, E6-02, E6-06

State 31 Dec 2026, 11:30Z. Session `session_01G7qCujkY44JueyR74wRvwg`. The session ends. **No open PR.** The follow-ups
below go to `session_01G7qCumsBwwr3v9eR6JHCau`.

## PRs, all merged to master

| PR | What | Head |
|---|---|---|
| #3108 | DC 50 PR-2: load playback and the study-chain record in the EMT pack | `d6af89aac13006145ba33fb33ca8a39f8d2e653d` |
| #3198 | E6-03: harmonic checks read every load, generator and battery | `e054413ec609e5bf99b207ecb133edfcf1e8bc36` |
| #3358 | E6-02 and E6-06: the filter is judged over the fault-level range and against the voltage limits | `4622909d05a5de0a886c2a68a114133c9df5edc4` |

## Unpublished

Nothing. Every checkout was looked through: what is left there are test merges and planted faults, and one early form of
playback tests, whose new tests are all on master.

## Follow-ups, none started, no PR

1. **Fault levels in the draft** (the open part of E6-02): `gridspine/producers/campus.py` writes the highest level from
   the project's one bus figure and assumes the lowest equal to it. It does not read the lowest and highest levels entered
   on the project's grid connection. Until then the lowest level stays assumed until it is typed into the campus file.
2. **Two owed tests** for `_judge` in `gridspine/static/harmonic_filter.py`, both for the plant's current entering at the
   PoC (second pass, comment on #3358; the code is right):
   - the entry's impedance holds the transformer: `behind.z_f` in place of `behind.z_f + behind.z_tr` must fail a test;
   - the shown current distortion is the worse entry's: `behind.share(` in place of `entry.share(` must fail a test.
3. **Time of the filter design step:** 169 s in Security's comment on #3358 (4 capacitor banks, two filter buses; 71 s
   before the change). The study cannot be stopped during it. A check for a stop between two sets, or a time limit.
4. **`psse_status.json`** (`_psse_bundles` in `campus_electrical_service.py`) lists EMT playback windows when the EMT pack
   was refused in every bundle. Nothing shows it yet; fix it, with a test, before a screen reads it (second pass, comment
   on #3108).
5. **Switchgear and busbar rating results** do not say that the highest fault level is assumed. Its own issue; the
   coordinator knows.
6. Wording, optional (UX): end `FILTER_NO_BACKGROUND` (`harmonicFilterWords.ts`) with "Measure the background at the
   connection point and enter it, then run the grid checks again."

3 to 5 were not tried again on today's master.

## Measurements

- #3358 at its head: 151 affected test files passed, each run to its end.
- Nine templates, largest load as a six-pulse drive, the rest linear: the staged concentrator is the only one with a
  chosen filter: 1.79 Mvar, 33,901 EUR before; as drafted now "not judged" (74 of 96 sets fail, 22 open); with both levels
  stated 3.58 Mvar, 67,801 EUR. The table is in the PR text.

## Known limit

IEEE 519-2014's wording comes from published reproductions, not from the licensed text.
