# Experience review, 2026-12-22

## Summary for the owner

The app holds the right answers, but the user has to look for them. I walked a data-centre hub and a hydrogen hub, both the app's own synthetic templates, from first open to export, in Guided and Expert.

- **The answer comes late, and once it disagrees.** For the same data-centre study, Guided says "Not certified" and Expert Summary shows a green reliability line.
- **Guided hides its own map.** On a laptop the ten steps are numbers without names, beside an almost empty sidebar.
- **Headers crowd out the results.** On Expert Dispatch the page body starts a third of the way down the screen.
- **The charts do not speak one colour language.** The energy-flow diagram is grey; the charts under it are not.

I recommend starting with 1. It brings the answer to the first screen in both modes, and the other three do not depend on it. A fix already in progress for the Expert Reliability line removes the plainest part of the contradiction.

## Ranked proposals

| # | Proposal | Size | Changes an owner decision |
|---|---|---|---|
| 1 | [Results open with the answer](issues/01-answer-first.md) | L | No |
| 2 | [The ten Guided sections, named, in the sidebar](issues/02-guided-section-rail.md) | M | Yes, a small one |
| 3 | [One results header instead of six rows](issues/03-one-results-header.md) | M | No |
| 4 | [One colour per carrier in every chart](issues/04-one-colour-per-carrier.md) | M | No recorded owner decision |
| 5 | [A finished study counts as a run everywhere](issues/05-study-counts-as-a-run.md) | M | No |
| 6 | [Loading says loading](issues/06-loading-says-loading.md) | S | No |
| 7 | [The report on screen opens with the figures](issues/07-report-opens-with-figures.md) | M | No |
| 8 | [Project cards say what the project is and where it stands](issues/08-home-cards-say-where-it-stands.md) | M | No |
| 9 | [The project's own name in the header and export file](issues/09-project-name-everywhere.md) | S | No |
| 10 | [Section 1 shows this site first](issues/10-start-shows-this-site.md) | S | No |
| 11 | [Axis titles clear of the legend, unit once](issues/11-chart-axis-titles.md) | S | No |
| 12 | [Commercial & finance: one row of tabs](issues/12-commercial-tab-depth.md) | M | Only with one of its three layouts |

S is about one small PR, M one full PR, L two or more.

## The top four, before and after

The "after" shots come from one quick prototype with all four changes, on the same solved projects. It is not product code: [`prototype.patch`](prototype.patch) is a reference for the builder, and each issue lists what it leaves out.

**1. Results open with the answer:** the first screen answers the question, and Guided and Expert stop disagreeing.

| Before | After |
|---|---|
| ![before](shots/01-expert-summary-dc-before.small.png) | ![after](shots/01-expert-summary-dc-after.small.png) |

**2. The ten Guided sections, named, in the sidebar:** the user always sees where they are and what is left.

| Before | After |
|---|---|
| ![before](shots/02-rail-before.small.png) | ![after](shots/02-rail-after.small.png) |

**3. One results header instead of six rows:** 123 px more chart on every Expert results page.

| Before | After |
|---|---|
| ![before](shots/03-header-before.small.png) | ![after](shots/03-header-after.small.png) |

**4. One colour per carrier in every chart:** a carrier is recognised at a glance from one chart to the next.

| Before | After |
|---|---|
| ![before](shots/04-colour-h2-dark-before.small.png) | ![after](shots/04-colour-h2-dark-after.small.png) |

More pairs for 1 (Guided data centre, Guided hydrogen in dark) and 4 (data centre, light) are in their issues.

## For the bug-hunting sessions

Seen on the way, not proposals:

- Capacity expansion › Build shows € 2.21 M of new-build capital, and below it "0 assets expanded". The study did build a 36.67 MW genset.
- Dispatch files grid import under "Thermal" (50.4 MW, 6 assets), because every non-renewable carrier counts as thermal.
- The Guided assets chart labels the site transformer "AC".

## What was covered

- Chromium at 1440x900, light and dark, both modes: Home, new project, the ten Guided sections, running a study, the Expert canvas and map, the main Expert panels and the results tabs.
- Site 3D was seen only in its empty state: neither project has a 3D site.
- The assistant was seen only without an API key; the chat walk already lists those issues.
- Not covered: the investment case after a run, AC power flow and grid-study results, failed and out-of-date states, the exported .docx, PDF and workbook files, and multi-period projects.
- Checked against the open UI issues and the 9 December walks; related tickets are named in each issue. I read the titles, not the full text, of most walk tickets.
