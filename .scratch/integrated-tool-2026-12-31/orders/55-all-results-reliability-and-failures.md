# All results: reliability and failures

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today (under `pages/results/`):** `AdequacyTab.tsx`, `adequacy.tsx` (534), `EhReferenceDesignPanel.tsx` (2,671, result part), `McPanel.tsx` (1,028), `LoopPanel.tsx` (689), `MarginLoopPanel.tsx` (545), `LoopDrawing.tsx`, `LoopNotStarted.tsx`, `FrontierPanel.tsx`, `front/`, `FrontPanel.tsx`, `IntegratedDesignCurve.tsx`, `ReserveMarginPanel.tsx` (706), `FmeaTab.tsx` (544), `FmecaSection.tsx`, `RbdSection.tsx`, `RamSummary.tsx`, `RamStages.tsx`, `LostLoadTab.tsx`, `ScucResult.tsx`, `ContingencyResult.tsx`, `FirmPowerResult.tsx`, `OperationalGap.tsx`, `OperatingReserve.tsx`, `ReserveCommitments.tsx`, `AssumedDataLines.tsx`, `LeftOutLine.tsx`, `SiteAssumedNote.tsx`, `BatteryNote.tsx`, `EditedSinceStudyBanner.tsx`, `fmea.ts`, `studyVerdict.ts`, `assumedData.ts`, `notCounted.ts`; `pages/hubDesign/verdictWords.ts`. The launch forms of these panels go with task 63; the input editors (common causes, maintenance, stress cases) with task 50.

**New in `pages/result/reliability/`; verdicts, hours, ranges and notes are printed from the result record (task 12), never decided on the page**

| Page of the group | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `GoalAndHours` | per need and stage: goal, hours without supply before and after, range, how far the draws went, worst year; the four marks; energy not supplied in the sizing | D68, N11 (with task 53), D51 (the template's facts beside the figures) | `adequacy.tsx`, `LostLoadTab.tsx`, the result part of `EhReferenceDesignPanel.tsx` |
| `Notes` (shared part, shown above every page of the group and beside the answer of task 53) | what the study left out, assumed or refused, gaps first: a load nothing connects, a supply behind a shut connection, loads apart; a plan without its reserves for running without the grid; storage level not settled or a repair time too long; a loop that could not start because feeders alone miss the goal, with which feeders, hours and what helps | N17, N19, N20, N23 | `AssumedDataLines.tsx`, `LeftOutLine.tsx`, `SiteAssumedNote.tsx`, `BatteryNote.tsx`, `LoopNotStarted.tsx`, `EditedSinceStudyBanner.tsx` |
| `Outages` | outage draws: hours by cause, rare outages with "several units at once" and the range where few years were short; quick table of outage probability; each link outage and stress case | D53, D64, N22 | `McPanel.tsx` result part |
| `Sizing` | resizing until the goal is met: each round with size, hours and cost; cost against the goal as calculated points only; reserve margin (met is not a met reliability goal); candidate mixes compared | D54, D58, C61 | `LoopPanel.tsx`, `MarginLoopPanel.tsx`, `FrontierPanel.tsx`, `front/`, `IntegratedDesignCurve.tsx`, `ReserveMarginPanel.tsx` |
| `Failures` | failure modes: what fails, how often, yearly cost; single points of failure and availability; reliability block diagram as a table | D63, D66, D67 | `FmeaTab.tsx`, `FmecaSection.tsx`, `RbdSection.tsx`, `RamSummary.tsx`, `RamStages.tsx` |
| `LossOfUnit` | loss-of-unit cover, emergency events, firm power, operating reserve, gap between planned and operated | D69, D70, D71, D72, D74 | `ScucResult.tsx`, `ContingencyResult.tsx`, `FirmPowerResult.tsx`, `OperationalGap.tsx`, `OperatingReserve.tsx`, `ReserveCommitments.tsx` |

Expert shows the term in brackets from the same text key ("Hours without supply (LOLE)"). Expert placement of each page in the same slice (rule 12).

**States (never hidden):** goal reached; not reached; not decided (range, draws done, what it would take); no goal set; reached only with assumed failure data (said beside the verdict); out of date (which input changed; no mark of reached); study did not start (N17); a need left out (N19); partly finished (stages done and open); an unpriced risk ("Not set", sorted last); a study switched off ("not checked"); draws still running (progress of task 52); an earlier run.

**Tests** (R3, R4, R5): figures and ranges equal the engine's record for three templates, including one "not decided"; "not decided" is never shown as reached; ranges, never plus-minus; zero hours short reads as "below what the draws can show", not 0; each of N17, N19, N20, N22, N23 has its text on this group and, where it touches the verdict, beside the answer; a met reserve margin is not called a met goal; null severity stays "Not set", also in the CSV; cost against the goal draws only calculated points; out of date removes every mark of reached; the Guided and Expert pages read the same text keys.

**Pictures:** each page for a reached, a missed and a not-decided result; the notes with three entries; Guided and Expert; light and dark.

**Slices:** (1) `GoalAndHours` and `Notes`; deletes `adequacy.tsx` and the note files, about 1,400; (2) `Outages`; deletes the result part of `McPanel.tsx`, about 1,300; (3) `Sizing`; deletes the loop and frontier panels, about 1,500; (4) `Failures`; deletes `FmeaTab.tsx` and its sections, about 1,400; (5) `LossOfUnit`, about 1,200.

**Waits for:** task 53, task 12; task 29 (reliability base) for the record's ranges and notes; task 32 for the cost curve on request.

**Depends on the owner's approval of the redrawn pages:** the pages of the group, how a range is drawn, where the notes stand. The marks, the never-hidden notes and "figures equal the engine's" do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet):** drawn only as the closed row "What causes the remaining outages" and Expert's Results node Reliability; no picture of the detail yet.
