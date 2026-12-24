# Chat panel ⚙ popover is clipped at the right edge

Status: done (#2434; rechecked on f11b1555, 2026-12-22)
Severity: major
Area: chat (walkthrough e2e-2026-12-09)

## What

Step 7 (gear). The popover is `absolute left-0 w-64` under the gear, which sits near the left of the dock toolbar; in the default dock width it runs past the viewport and the toggle's description is cut off mid-sentence ("clear after each send s").

## Suggested fix

Anchor the popover to the right (`right-0`) so it stays inside the window. Test: popover class/anchor.
