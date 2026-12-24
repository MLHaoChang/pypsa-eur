# 01 · Power from a battery is not counted as carbon-free

Status: ready-for-human
Rank: A (GK A2, 23 December: a target decides what gets built)

Do not build this before the owner has seen the figures below.

## What happens

The hourly carbon-free share (`services/results/cfe_score.py`) and its target (`services/solver/cfe_constraint.py`) count carbon-free supply only in the hour it is made. What a battery gives back counts as not carbon-free, even when only wind and sun charged it. The screen says so: "Electricity from a battery is not counted as carbon-free."

- The hydrogen hub reads 95.7 %, although only 2.5 % of the electricity it uses is bought.
- With a target on, a battery cannot help to reach it, so the plan builds more wind and sun instead. How much more is not measured.

## What would change, per template

The same solved plans as shipped, with the rule of the pull request that adds this file. "Traced" gives the battery's output the carbon-free share of what is in the store. Staged templates: 2027 / 2030 / 2035.

| Template | Today, % | Traced, % | Battery output, MWh a year | Bought, % of use |
|---|---|---|---|---|
| Data centre | 2.3 | 2.3 | 0 | 84.1 |
| Data centre, staged | 6.8 / 3.5 / 2.3 | 6.8 / 3.5 / 2.3 | 0 / 688 / 1,031 | 91.0 / 96.6 / 97.7 |
| Hydrogen hub | 95.7 | **97.5** | 12,222 | 2.5 |
| Hydrogen hub, staged | 91.2 / 84.5 / 85.2 | **94.3 / 86.6 / 86.9** | 14,983 / 13,572 / 13,093 | 3.7 / 13.4 / 13.1 |
| Microgrid | 61.9 | **81.0** | 10,708 | 0 |
| Microgrid, staged | 67.9 / 67.4 / 66.8 | **91.7 / 97.4 / 99.0** | 13,146 / 19,496 / 24,089 | 0 |
| Ammonia, staged | 97.7 / 97.6 / 96.8 | **99.7 / 99.4 / 98.3** | 10,775 / 12,985 / 11,772 | 0.3 / 0.6 / 1.7 |
| Concentrator, staged | 36.5 / 42.9 / 51.0 | **36.5 / 49.2 / 55.9** | 0 / 18,153 / 14,127 | 63.5 / 50.4 / 43.7 |
| Hybrid plant | no load, no share | no load, no share | | |

The microgrids gain most: they buy nothing, so what is left after tracing is their engines. The data centres gain nothing: their batteries charge while no carbon-free supply is left over.

**How it was traced**

1. In each hour the use takes the carbon-free supply first, as the share does today. A battery charges from what is left, carbon-free first.
2. The content is one mix. Charging losses, discharging losses and standing loss take both parts alike.
3. What comes out carries the mix of that moment. It counts up to the use not yet matched in that hour.
4. The store starts with the mix it ends with.

**If the battery takes a proportional part of each hour's supply instead of the leftovers** (step 1), the concentrator, staged, would read 36.5 / 49.7 / 56.4 % instead of 36.5 / 49.2 / 55.9 %. The other three calculated (hydrogen hub, hydrogen hub staged, microgrid) stay the same to a tenth of a point: their batteries charge almost only while all supply is carbon-free.

## What the standards say

- **EnergyTag, Granular Certificate Scheme Standard, version 2.** A storage system gets charge records and discharge records. Annex 3 (p. 52, informative) lists ways to assign charge to discharge: first in first out, the operator decides, or a weighted average of what is in the store. The trace above is the weighted average. An efficiency factor carries the round-trip losses. EnergyTag has not settled on one method and asks each user to publish the one they use. https://energytag.org/wp-content/uploads/2024/12/EnergyTag_Granular-Certificate-Scheme-Standard-V2.pdf
- **Association of Issuing Bodies, EECS Rules Fact Sheet 23, release 2.2 (28 August 2026).** European certificates issued after storage carry a storage tag. It names the method (first in first out, last in first out, weighted average, operator decides) and how the losses were found. https://www.aib-net.org/sites/default/files/assets/eecs/facts-sheets/AIB-2026-EECSFS-23%20EECS%20Rules%20Fact%20Sheet%2023%20-%20Storage%20and%20Conversion%20Tracking%20Release%202.2.pdf
- **US hydrogen tax credit, 26 CFR 1.45V-4(d)(3)(ii)(C).** Stored electricity counts in the hour it is discharged. The storage must be in the same region as the generator and the hydrogen plant, and the volume "must account for storage-related efficiency losses". https://www.ecfr.gov/current/title-26/section-1.45V-4
- **EU renewable hydrogen, Delegated Regulation (EU) 2023/1184, Article 6.** From 2030 hydrogen may be made from renewable electricity out of a new storage asset, behind the same grid connection point as the electrolyser or the renewable plant, if it was charged in the same hour the renewable electricity was produced. Article 6 itself says nothing about losses. https://eur-lex.europa.eu/eli/reg_del/2023/1184/oj (read in the Spanish official text and in an English copy on another site; later amendments not checked)
- **Google, 24/7 Carbon-Free Energy: Methodologies and Metrics (February 2021), p. 9.** Surplus in an hour does not count towards the score, but "could also potentially be stored" and shifted to an hour with too little. The paper gives no rule for losses. https://www.gstatic.com/gumdrop/sustainability/24x7-carbon-free-energy-methodologies-metrics.pdf
- **GHG Protocol, Scope 2.** Hourly matching is a proposal, not a rule. In the feedback summary of 25 August 2026 (p. 20), a few respondents say hourly matching may not fully account for storage. No storage rule was found in that summary or in the consultation text of October 2025; both were searched by keyword, not read in full. https://ghgprotocol.org/sites/default/files/2026-08/S2-PublicConsultationSummaryofFeedback-2026.08.25.pdf

The two hydrogen rules and both certificate schemes accept stored carbon-free power. Where they say more, they count it in the hour it comes out, after losses.

## Open questions before anything is built

1. **The method.** Weighted average or first in first out. Recommended: weighted average, since it is physical and needs no list of charges.
2. **What charges the battery.** The surplus first, or a proportional part of the hour's supply. On the four templates calculated both ways this moves the share by at most 0.5 points.
3. **The target.** A mix in a store is a product of two unknowns, which the linear optimisation cannot hold. One way out: a second, separate content per battery for the carbon-free part, with its own charge and discharge. The target could then choose which part to discharge, so a rule is needed that keeps the reported share at or above the target.
4. **Fuel cells.** The share takes off what a fuel cell gives back, as for a battery today. If batteries are traced, hydrogen storage needs the same rule.
5. **Old plans.** Those made with a target need a new version of the rule in `services/solver/solve_rules.py`.
