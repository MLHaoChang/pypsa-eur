# Open changes and where they go

31 December 2026, 02:45Z. The merge lead keeps the landing order inside a group. A change of waves 1 to 4 that has not landed when its files are rebuilt is folded in by the package's builder, with its tests (plan.md, rule 3).

## Batches in test: nothing to do

| PR | What | Note |
|---|---|---|
| #3595 | Merge batch 83: #3593 #3470 #3484 #3579 | batch 83 |
| #3593 | make the long-run lease test independent of machine speed | 83 |
| #3470 | the sizing loops and the tab's run count the feeders and the grid's outages (E4-13, part 1) | 83 |
| #3484 | sizing loops draw the project's shared outages and maintenance windows | 83 |
| #3579 | weekly and monthly time steps weigh their real hours | 83 |
| #3485 | the battery more likely to be no help in a failure covers the planned use first (E4-60) | batch 84 (#3596) |
| #3583 | the check before an integrated design names everything that is missing at once | 84 |

## Next batches, before the new packages touch their files

| PR | What | Note |
|---|---|---|
| #3560 | E5-21: charge the ageing of solar and wind from aged solves | 85; new figures once more to the owner if one moves |
| #3468 | say when a design rests on old frequency cuts, and offer a new search (E8-35) | 85, then #3352 |
| #3352 | the size of the site's fuel tank as an input (FUEL-TANK-1) | after #3468; 85. One test file is shared with #3560 |
| #3594 | the campus study checks that the site lasts the outage asked (issue 50) | after #3352 (issue 50) |
| #3314 | The reliability simulation counts interruptions per year (integrated design, issue 04, part 1) | after #3295; then #3328, #3331, #3343 |
| #3328 | The count of interruptions covers grid areas and feeders in closed form (integrated design, issue 04, part 2) |  |
| #3331 | a range for the interruptions a year, and the count against a goal |  |
| #3385 | generators can fail to start in the outage simulation (E4-40) | out of the queue (a fault was found, 06:45Z 31 Dec) |
| #3404 | the outage simulation counts the losses inside a site (E4-41) | out of the queue, stands on #3385 |
| #3383 | the campus study has each cable and transformer in its years of service only | 85 |
| #3295 | sourced failure data for all nine templates, with a good and a bad case | first in `services/adequacy` after batch 84: it also repairs a slowdown that is on master since #3368; then #3314 |
| #3556 | the island against oemof.solph and OpenDSS (OUTSIDE-CHECK-1, package 2) | GK A2 reads the rest |
| #3276 | judge a relay on a transformer on the side where it measures (E2-24) | after #3497; engine revision 19 |
| #3231 | the investment case charges only the size a project adds, and the hubs buy their fuel cell (E1-14, HUB-FC-1) | second reading |
| #3157 | Reliability results say what they leave out: no load flow is run for the outages | merge lead |

## Wave 1: they change templates, stages or the solver; on master before task 25 (one calculation path)

| PR | What | Note |
|---|---|---|
| #3186 | a data centre's critical bus carries the IT load with its losses |  |
| #3317 | the planning loops count the feeder a must-stay-on load depends on (E4-49) | after #3295; then #3390 |
| #3335 | the bad end of each assumed balance-of-plant row, with its source |  |
| #3390 | the gas supply line can fail in the reliability runs, and gas that may be cut is no backup | after #3317; then #3437 |
| #3416 | process units are planned with real starts and stops (E1-30, part 2) | four faults to fix first |
| #3437 | A buried cable's failure data follow its length, and two cables may fail together | after #3390 |
| #3343 | run until the goal for interruptions a year is decided (integrated design 04, part 3b) |  |

## Wave 2: reliability; on master before task 29 (reliability base)

| PR | What | Note |
|---|---|---|
| #3170 | Reliability loops: test the user's plan first, search both sides and prove "unreachable" |  |
| #3273 | the reactive readiness row reads what the site exchanges, from the campus study (E6-01) |  |
| #3279 | Give each machine its own random stream in the reliability simulation |  |
| #3301 | a load named like a bus no longer decides whether that bus is electric | 86, on batch 84; engine revision 17 |
| #3304 | the analytic loss of load and the firm credit are right for small sites (E8-36, E4-44) | after #3276; engine revision 20 |
| #3324 | the reliability simulation can follow a fuel tank that runs empty (E4-43, part 1) | after #3352 and #3331 |
| #3391 | rare outages get simulated years of their own | after #3343; no reviews before 4 January |
| #3401 | what stands behind a switched-off or later feeder is not the site's own |  |
| #3430 | The outage ranking counts what the solve built, and lost production comes from the plan |  |
| #3473 | a missing repair time stops the reliability simulation, and a short one counts as entered (E4-12) | after #3331, before #3385 (nine shared files with #3295) |
| #3497 | Count outages of a site's lines, transformers and links against the reliability goal (E4-13, part 2) | after #3473; engine revision 18 |
| #3508 | Work out the capacity credits on the site that the Monte Carlo run simulates (E4-13, part 3) | after #3497; no reviews before 4 January |
| #3547 | which units go on which section of a switchboard, and a board fault during a grid outage | issue 37, first slice |

## Wave 3: grid studies; after task 2 where they share a file

| PR | What | Note |
|---|---|---|
| #3224 | One rule for switchgear bays, with an editable rated current (E6-10) | conflicts in 10 files; then #3256, #3272, #3336 |
| #3256 | The price per switchgear bay can be changed beside the rated current (E6-10) |  |
| #3272 | Campus study: say which equipment has no cost, and why (E6-09, step B) |  |
| #3336 | Campus study: charge a standing board only for the bays the design adds (after #3272) |  |
| #3238 | Fault levels count running motors, with a low and a high end (E2-06) |  |
| #3243 | a grid loss takes out every grid connection at once (E4-15) | after task 2 |
| #3269 | a generating plant is not judged by the reactive limit for demand sites |  |
| #3296 | no frequency event passes at an hour without an island load flow | after task 2 |
| #3306 | keep every generator within its reactive power limits in the outage studies |  |
| #3392 | A switchgear pass on an assumed highest grid fault level says so (E6-24) |  |
| #3408 | the island's ride-through follows the site's own links and lines |  |
| #3439 | Island frequency check: the loss of a whole board section (E7) | after task 2 |
| #3448 | the campus run can write system-event cases into its PSS/E packs | after task 2 |
| #3455 | the grid study counts a unit without a build year from the first period, as the plan does | after #3383 |

## Wave 4: money and the rest; on master before task 38 (money)

| PR | What | Note |
|---|---|---|
| #3315 | a sampled year pays its monthly demand charge for twelve months |  |
| #3327 | the investment case counts the monthly demand charge as the optimisation does |  |
| #3447 | an edit that waits for a run to end is not overwritten by it |  |

## Old pull requests, on the list "check, then close" (tests and documents)

| PR | What | Note |
|---|---|---|
| #301 | generic site refuses non-numbers, a half battery, a short horizon, and no UPS |  |
| #331 | islanded FMEA drops the commercial PoC only when that link was closed |  |
| #355 | Cover multi-case comparison, lagged child receipts, and currency refusals |  |
| #360 | spec + plan — coordinate-driven renewable profile generator |  |
| #368 | Test expired project locks and a chat owned by someone else |  |
| #375 | Test campus study publish recovery and symlink removal |  |
| #379 | record report completion order and reviewer usage |  |
| #424 | Test unknown load-flow fingerprints and mid-turn project switches |  |
| #437 | add GridSpine companion modes and dimensional animations |  |
| #491 | publish GridSpine integration and data-library research |  |
| #522 | Test closed-project load profiles and leap-year source energy |  |
| #524 | plan six North American Library additions with source research |  |
| #558 | plan complete project management redesign and chatbot integration |  |
| #567 | define AI and harness implementation specs |  |
| #608 | retired ride-through batteries shave only in-service periods |  |
| #664 | damaged solver settings and profile bus-move bound |  |
| #710 | wrap a 330° angle shift and keep bus pairs raw |  |

## After the new design is live

- **Less code:** the repository holds about 2 million lines, about half of them tests. Find duplicate code and tests that repeat each other, old pages and routes the new design replaces, and remove them step by step with a gatekeeper. No check is lost: each removed test names the test that covers it.
