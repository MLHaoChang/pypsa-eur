# Guided shows only the project NPV (+13 M); the equity NPV is -11 M

Status: ready-for-agent (owner FIN-10 (a): show the equity NPV beside the project NPV when the cost of equity differs from the WACC; after #2409 merges)
Severity: major
Area: finance (e2e walkthrough 2026-12-09)

## What I saw

Step 10 shows 'Project NPV at the WACC, after tax (unlevered): 13 m' and IRR 8.0 %. The Expert headline (shot 05) shows Equity NPV after tax at the cost of equity -11,189,722 and the same figure as 'Lifecycle-cost NPV'. An all-equity owner reads the Guided tile as 'worth building'; at their own cost of equity it is not.

## Why it matters

The headline answers 'is this plant worth building?' with the more favourable of two NPVs and no hint of the other.

## Suggested fix

Owner call: show the equity NPV beside it when the cost of equity differs from the WACC, or state that the tile is at the WACC. Touches the results headline (GR 11 / PG 14 files).
