<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# End-to-end review of the integrated design: which parameter appears where (PARAM-REVIEW-1)

Status: waiting (starts when the start condition below holds)

**The owner's words, 2026-12-24:** "once these hardcore implementation and engines are done, let's also take a review on the end-to-end integrated design of the different features. So the UX, UI specifically, what parameters in each node, expert and guided mode, should be present, and what should be hidden, and how to parameterize them, how to categorize these parameters in which sections, and so that it makes sense to adjust them."

**Start condition.** The full run of the integrated design (#3351 and what it needs), its goal page and its run page are live, and no open rank A engine finding changes an input. Earlier, the list would be out of date at once.

## Step 1: inventory (no code)

One row per parameter, for every node type (grid connection, transformer, line, switch, load, generator, turbine, battery, UPS, converter, tank, electrolyser, renewable, market, and the project itself), generated from the code where possible, so that it can be run again:

- name as shown, unit, default and where the default comes from (typed, sourced, calculated, assumed);
- which engine reads it (sizing, load flow, reliability, grid check, finance), and what moves when it changes: verdict, size, cost or nothing;
- where it is shown today (Guided step, Expert section, nowhere), and where it is shown twice;
- parameters an engine reads that no page offers, and fields no engine reads.

Also in the inventory (planning lead, 24 December): values that differ per stage in staged projects; values stored twice, in the network and in the campus file, and which one wins; parameters only the assistant's tools can set, which no page shows.

## Step 2: proposal

For each parameter: Guided, Expert, Expert "advanced", or hidden with its value listed among the assumptions. Rule of thumb to test, not to assume: Guided shows what the user knows about their own site and what decides the answer; Expert shows everything an engine reads; nothing an engine assumes is invisible (SOURCE-FLAG-1); a parameter hidden by default stays visible in a project where the user has changed it.
Sections follow the question a user has at that point (rating and connection, operation, failure and repair, cost and lifetime, grid check), in the same order for every node type. Each field: range that is refused, range that is warned about, unit, one plain line on what it changes.

## Step 3: walk through

Every template from goal to result in Guided and in Expert, as a user would: what is asked too early, twice, or without a reason; what changes the answer but is hard to find. With screenshots.

## Step 4: the owner decides, then it is built

One page with the proposal per node type, before and after, each open point as a choice with a recommendation. Then small changes per node type, generic for all templates (GENERIC-1), each with UX review.

**Who.** Inventory and walk through: Sonnet. Proposal and its review: the UX reviewer and the planning lead, on Opus.
