# All results: grid checks

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `pages/results/LoadFlow.tsx` (1,637), `BranchLoading.tsx`, `LoadPfNote.tsx`, `LoadPfShort.tsx`, `GridStudyTabs.tsx`, `ControlStudyTabs.tsx`, `GridRiskTab.tsx`, `EquipmentScheduleTab.tsx`, `equipmentSchedule.tsx`, `diagramRefusal.ts`; `components/gridReadiness/GridReadinessScorecard.tsx` (424), `AfterRunChecks.tsx`, `EnergizationTimeline.tsx`, `GridConnectionCard.tsx`, `gridConnectionWords.ts`; result parts of `pages/CampusElectricalPanel.tsx`, `CampusInvestmentSection.tsx` (698), `CampusUnitQCurveSection.tsx`, `CampusHarmonicScanSection.tsx`, `CampusHarmonicFilterBlock.tsx`, `CampusHarmonicEmissionSection.tsx`, `CampusDipsRestartSection.tsx`, `CampusIslandSection.tsx` (result), `CampusEmtResults.tsx`, `CampusResultsAlias.tsx`; `pages/IntentComparisonSection.tsx`; `pages/hubDesign/cards/PowerQualityCard.tsx`, `RunGridChecks.tsx`, `powerQualityWords.ts`.

**New in `pages/result/grid/`; every check is printed from the result record's grid checks (task 12)**

| Page of the group | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `Checks` | one row per check: passed, failed or not checked, each with its reason, its limit with source, its worst case and year; n of m as on the answer; compliance at the connection point per case | F19, F21 | `GridReadinessScorecard.tsx`, `AfterRunChecks.tsx`, `GridStudyTabs.tsx` |
| `LoadFlowPage` | loadings of lines and transformers with tap positions, voltages and reactive flows per stage, year and hour; the same figures on the diagram (task 18); verdicts at other power factors with notes | F23, F27, G33 | `LoadFlow.tsx`, `BranchLoading.tsx`, `LoadPfNote.tsx`, `LoadPfShort.tsx` |
| `ShortCircuit` | fault levels against switchgear; relay and earth-fault results of the island study | F24, N12 | the short-circuit part of the `Campus*` panels |
| `ReactiveAndQuality` | reactive power, compensation and the unit's P-Q curve; harmonic scan, filter design and current distortion; power quality at the connection point, recorded | F22, F25, C36 | `CampusUnitQCurveSection.tsx`, the three harmonic sections, `PowerQualityCard.tsx` |
| `DipsAndRestart` | voltage dips, motor starts, process restart | F26 | `CampusDipsRestartSection.tsx` |
| `ElectricalEquipment` | transformers, switchgear and cables chosen, with cost; rating schedule to see and download; owner's assets | F20, F29, F30 | `CampusInvestmentSection.tsx`, `EquipmentScheduleTab.tsx` |
| `ConnectionOptions` | connection options compared by intent: run, pick a row | G43 | `IntentComparisonSection.tsx` |
| `OutsideResults` | uploaded PowerFactory results compared with ours | F67 | `CampusEmtResults.tsx` compare part |

"Frequency" and "protection" of the task's text: island frequency results stand on `ShortCircuit` beside the relay results until the island study has its own record entry; the builder asks the page lead if the record splits them.

**States (never hidden):** passed; failed (limit, value, where, which year); not checked with its reason (study off, input missing, limits unconfirmed, does not apply); passed on demo or indicative data (never a bare pass, says so); an estimate (called an estimate); out of date; hours without a solved load flow (named, nothing compared with them); a limit without a source (assumed, counted); a case shipped out for download; view only.

**Tests** (R7, R6 for load flow): every check says passed, failed or not checked with its reason; a check not judged never reads passed; a failed read never says "not run yet"; a loading in the table equals the diagram's for the same hour; assumed power factors and voltages are labelled; a pass on demo spectra is never a bare pass; the count n of m equals the answer's; a missing figure is a reason, never 0; the downloaded schedule equals the page and says "out of date" when it is; each limit shows "kept" or "missed" as step 11 links it.

**Pictures:** `Checks` with all three kinds of row; each page for the data centre; loadings on the diagram beside the table; Guided and Expert; light and dark.

**Slices:** (1) `Checks`; deletes the scorecard, about 1,300; (2) `LoadFlowPage`; deletes `LoadFlow.tsx`, about 1,400; (3) `ShortCircuit`, `DipsAndRestart`, about 1,200; (4) `ReactiveAndQuality`, about 1,400; (5) `ElectricalEquipment`, `ConnectionOptions`, `OutsideResults`, about 1,400. GridSpine reads every slice; Security slice 5 (upload, download).

**Waits for:** task 53, task 12; task 26 (load flow for every stage) for per-stage rows; task 18 slice 6 for loadings on the diagram.

**Depends on the owner's approval of the redrawn pages:** the pages of the group and the look of a check's row. The three words with their reason, and equal figures on table and diagram, do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet):** drawn only as the figure "Grid checks 5 of 5", the closed row "Grid checks" and Expert's Results node Grid; no picture of the detail yet.
