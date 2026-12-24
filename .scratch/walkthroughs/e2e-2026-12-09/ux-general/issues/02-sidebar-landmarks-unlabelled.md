# Project sidebar is an unlabelled landmark and the page has no navigation landmark

Status: done (#2451; the asides are labelled, no nav landmark was added; rechecked on f11b1555, 2026-12-22)
Severity: minor
Area: ux-general (walkthrough e2e-2026-12-09)

## What

Step 5 (keyboard and landmarks). The page has one main and one h1, but the sidebar is a bare `<aside>` (expanded and icon forms) and there is no `nav` anywhere, so a screen-reader landmark list shows an unnamed 'complementary' region.

## Suggested fix

Give both sidebar asides `aria-label="Project sidebar"`. Test: the landmark is found by its name in both modes.
