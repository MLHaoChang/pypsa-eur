# Process walk 03: Concentrator shortfall chart: bar says 1.4 h/yr, the 'likely range' line says 21.2 to 29.1 h/yr

Status: needs-triage (rechecked 2026-12-22: screen fix on the E2E microgrid branch; report half is e2e-2026-12-22/microgrid 09); partly done (#3477, #3292), checked 2026-12-30; left: The screens now show the range per year, but the requested test that the range contains the estimate is missing, and the assistant's study report still quotes the range in whole-study hours without saying the unit.
Severity: major
Area: process (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

Guided Results for the Mining Concentrator: headline 'Expected shortfall 1.4 h/yr, Certified, goal 3 h/yr'. The bar chart under it shows the bar at 1.4, the goal mark at 3, an interval line from about 21 to 29 and an axis ending at 35 h/yr, with 'The line marks the likely range: 21.2 h/yr to 29.1 h/yr.' The range does not contain the estimate. 1.4 h/yr over the 18-year horizon is about 25 h, which sits inside 21.2 to 29.1, so `certification.lole_ci` (`mc.py` `_mean_ci(lole_all)`) looks to be in horizon-total hours while the headline is per year. Shot 20.

## Why it matters

A reader sees a 'Within goal' verdict next to a range that is eight times the goal. The chart stretches to 35 h/yr and the bar and goal mark shrink to slivers. The verdict itself is probably right; the picture is wrong.

## Suggested fix

Divide the interval by the horizon length (the payload has `horizon_years`) where the headline is built, or emit a per-year `lole_ci_per_year` from the engine and read that. Files are `hubDesign/cards/ResultsHeadline.tsx` (#2413) and `results/` readers (#2409), and the engine payload (GK A), so filed. Needs a test that the interval contains the estimate.

Files: pages/hubDesign/cards/ResultsCard.tsx:94 loleCi, ResultsHeadline.tsx:206; services/adequacy/mc.py:1138, study_report.py:156
