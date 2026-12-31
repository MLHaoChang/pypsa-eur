# H2 hub walk 11: expert bus coordinates zero after site set

Status: done (#2715); merged 2026-12-14, checked against master 2026-12-30
Severity: minor
Area: h2 (WALK-E2E-1, WALK-FIX-1: file)

## What was seen

After confirming latitude 51.95 and longitude 4.14, the Expert bus table still shows Longitude 0 and Latitude 0 for grid, hub and h2. The network legend also covers the top-left of the diagram.

## Why it matters

Site location and bus coordinates are separate; nothing says so.

## Suggested fix

Say in the site form that bus coordinates are separate, or copy the site point to buses that sit at 0,0.
