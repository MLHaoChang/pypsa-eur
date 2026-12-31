# Scenarios that store only differences; compare more than two

Status: ready-for-agent
Blocked by: 11, 12

Package B6 of `../plan.md`, step 3 of its order. Builder track: **Scenarios**. Led by: planning lead. Reviewed by: GK app, SP17, Security.

## What

Branches instead of full copies, the bundle of futures for every template, more than two side by side. "Low prices" against "high prices" as a scenario from one setting (LIBRARY-YEARS-1).

## Done when

A change in the base case reaches its branches and marks them out of date.

## Takes in

SCENARIO-TREE-1

## Functions (7, `../../one-template-2026-12-30/functions.tsv`)

- C44: Use this design (write it into the project)
- C58: Browse scenario tree, delete with children
- C60: Run Three futures bundle and rank by lifecycle cost
- E54: Compare one party across scenarios and sensitivity runs
- G42: Compare two saved projects side by side
- G67: Compare button on a version (opens project compare, not that version)
- H13: Create a scenario branch of a project

## From the review of all templates (31 December 2026)

- [ ] The wind and solar template declares its ready cases and nothing runs them. A template can bring cases as scenarios; the user runs the set and compares it in one table.

Size: +1 PR.
