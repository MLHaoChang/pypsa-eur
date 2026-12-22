# Stop result charts re-rendering while nothing changes

Status: needs-triage
Type: task

With a solved data centre open on Capacity expansion › Operation and nobody touching it, the page renders about 29,000 components a minute. The Summary tab renders about 1,900.

## Measured

- `Label` and `DirectLabel` (`frontend/src/components/charts/chartTheme.tsx:137`) make up about 10,000 each.
- Opening the tab renders 6,800 components.

`directLabel()` returns a new component type on each call, which makes React rebuild the labels. That is a likely contributor, read in the code. What triggers the idle renders is not known. The time they cost was not measured.

## What to do

1. Find the trigger, starting with the polls in issue 11, and measure the time spent.
2. Give the label a stable component type.

## Done when

- An idle results tab renders fewer than 2,000 components a minute, and the charts look the same.

Size: M. Reviewer: UX.

Source: `.scratch/performance-2026-12-22/README.md`.
