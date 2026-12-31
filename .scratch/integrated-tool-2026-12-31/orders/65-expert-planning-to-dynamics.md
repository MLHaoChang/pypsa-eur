# Expert: planning to dynamics

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

Expert only by the owner's decision (STEP-ORDER-1 point 8: the one exception to "every function in both modes").

**Files today:** `pages/GridspinePanel.tsx` (1,238: every stage drawn from the status payload; dispatch source; study hours; run; uploads), its test `GridspinePanel.test.tsx`, the study entry of `layout/NewProjectWizard.tsx` (gone with task 42, whose `WaysToStart` keeps the entry "Planning → dynamics study"), `api/gridspine*.ts`, server `routers/gridspine.py` (unchanged).

**New in `pages/expert/dynamics/`** (tree group "Studies", node "Planning → dynamics", in a project of that kind)

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| start | create a study project (from the start page, task 42) | F60 | - |
| `DispatchSource` | where the year's dispatch comes from: generate, a solved project, a folder or a file; only a solved project that is not itself a study can be chosen; upload limits said before | F61 | that part of `GridspinePanel.tsx` |
| `StudyHours` | study hours, hours kept, outage screening | F62 | that part of `GridspinePanel.tsx` |
| `RunAndStages` | run the chain (year dispatch, screening, load flow, fault levels) with the Calculate control of task 52 and 63; each stage with its state from the status payload | F63 | the stage list of `GridspinePanel.tsx` |
| `Assumptions` | the ledger of unit data: each value with its source; change a unit template value with its source, and edit the source of a changed value (F65's place: a field "source" beside the value, required for a change) | F64, F65 | the ledger part of `GridspinePanel.tsx` |
| `Headroom` | how many MW of load or generation a bus can take; limits set by overloads that already exist are named and never read as headroom | F68 | that part of `GridspinePanel.tsx` |
| `ConnectFacility` | assess connecting one facility at a bus | F69 | the rest; `GridspinePanel.tsx` is deleted here |

The results tables use `ui/DataTable`; the network picture is the Diagram of task 18 where the study has one.

**States:** no dispatch source yet; source project not solved (cannot be chosen, with the reason); loading or running (Run off with the reason); a stage failed with cause; out of date after a changed setting; upload refused (too large, wrong kind) in words; a value changed without a source (Save off, says why); view only; opened in Guided ("This study is in Expert", with a button to switch; nothing hidden silently).

**Tests:** today's results are the same before and after (the stored example study gives identical tables through the new page; request bodies compared with today's for the same settings); every stage draws from the status payload; only edited settings are sent; only a solved project that is not a study can be the source; an existing overload is not read as headroom; a changed unit value needs its source and shows it in the ledger; oversized or wrong files are refused in words; Run is off while loading or running.

**Pictures:** each part with the example study; a failed stage; headroom with an existing overload; light and dark.

**Slices:** (1) `DispatchSource`, `StudyHours`, `RunAndStages`, about 1,300; (2) `Assumptions`, `Headroom`, `ConnectFacility`; deletes `GridspinePanel.tsx`, about 1,300. GridSpine reads both; Security slice 1 (upload).

**Waits for:** task 63 (studies and the Calculate control), task 60 (workbench).

**Depends on the owner's approval of the redrawn pages:** only the arrangement inside the workbench; this study has no design page of its own. Equal results do not depend on it.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet):** not drawn; the Expert tree has no node for it. Where planning to dynamics is reached from (a node under Studies or Results) is open and goes to the owner with the approval.
