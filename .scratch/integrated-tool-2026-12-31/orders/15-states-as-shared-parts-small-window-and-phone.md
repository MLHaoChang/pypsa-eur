# States as shared parts, small window and phone

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

**Files today:** `components/EmptyState.tsx`, `Skeleton.tsx`, `LoadingKey.tsx`, `ErrorBoundary.tsx`, `CanvasEmptyState.tsx`, `SiteEmptyNotice.tsx`, `components/runStatus/`, `runMonitor/`, `pages/hubDesign/noVerdict.tsx`, `hooks/useResultsOutOfDate.ts`, `useIsCoarsePointer.ts`, `useElementWidth.ts`.

**New in `ui/states/`, one part per state**

| State | Props (data comes from) | Must show |
|---|---|---|
| `Empty` | what is missing, one action | never a blank area |
| `Loading` | what is loading | busy for screen readers; "could not be read" is a different state from "has not run" |
| `Calculating` | step, progress, time left, onAbort (run status of today; draws: N18) | Abort always reachable |
| `PartlyFinished` | finished and open parts, cause (Result shape, task 12) | no verdict that needs an open part |
| `Failed` | cause in the server's sentence, what to do, link to the input | never a raw error text |
| `OutOfDate` | what changed since the calculation (Result shape, task 12) | old figures stay readable and marked; no pass mark |
| `GoalMissed`, `NotDecided` | goal, value, range, worst year and need (task 12; words of N24) | beside the answer, opens the matching row |
| `ViewOnly` | reason: member's role, lock holder, calculation running | every changing control off, reason visible |
| `NoMapService` | which service | Diagram and tables keep working |
| `SmallWindow` | - | step list folded, one main view |
| `PhonePage` (PHONE-1) | projects, site, results, assistant as reading pages | no editing control at all; "Editing needs a larger screen" |

Each takes props only; the mapping from the Result shape lives in one file `ui/states/fromResult.ts`, added when task 12 is on master (until then the old hooks feed it).

**Replaced and deleted:** `EmptyState.tsx`, `Skeleton.tsx`, `LoadingKey.tsx` and `CanvasEmptyState.tsx` when their last user is gone (counted by `ui/oldParts.test.ts`); nothing else here.

**Tests:** one per state; a guard that a rendered `PhonePage` holds no input, button that changes a value, or drag handle; "out of date" never together with a pass mark; a failed read never shows 0 or a tick. Phone: browser test at 390 × 844 on projects, site, result and assistant.

**Pictures:** every state in the gallery of task 13, Guided and Expert, light and dark; the four phone pages.

**Slices:** (1) the ten states with gallery and tests, about 1,300; (2) phone pages and their guard, about 900 (after task 14's slice 1).

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** Calculating, Failed, OutOfDate, ViewOnly, PhoneResult, ExpertEmpty. Calculating: five stages as questions ("How reliable is the site today?" … "Do all parts use the same design?"), time left, "You may close the window", no button. Failed: "The calculation stopped", the reason in one sentence, one red button that removes the cause ("Allow batteries") and "Try again", "Your inputs are saved. Nothing was changed", the stage it stopped in. Out of date: orange band under the header with "Calculate again". View only: grey band with "Ask for permission". Phone: one column, verdict, goal bars, three figures, picture, "What to build", and "To change something, open … on a computer"; no switch, no assistant. Empty: "Nothing here yet" with "Add" and "Choose an example".
