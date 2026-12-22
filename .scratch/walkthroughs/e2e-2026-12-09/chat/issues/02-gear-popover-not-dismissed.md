# Chat ⚙ popover ignores Escape and outside click

Status: done (#2434; rechecked on f11b1555, 2026-12-22)
Severity: minor
Area: chat (walkthrough e2e-2026-12-09)

## What

Step 7. After opening the gear popover, Escape, a tab switch (Activity, Chat), a mode switch (Guided to Expert) and opening the account menu all leave it open; it then floats over the account menu (shots 16, 17).

## Suggested fix

Close on Escape and on pointerdown outside it, return focus to the gear. Same PR as 01.
