# States as shared parts, small window and phone

Status: ready-for-agent
Blocked by: 13

Package D1 of `../plan.md`, step 2 of its order. Builder track: **Page frame**. Led by: page lead. Reviewed by: GK app, SP17 (second pass), Design check.

## What

Empty, loading, calculating, partly finished, failed with cause, out of date, goal missed, view only, no map service. On a phone: read projects, site and results, ask the assistant; editing asks for a larger screen (PHONE-1).

## Done when

Each state has a picture and a test; the phone page has no editing control.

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

