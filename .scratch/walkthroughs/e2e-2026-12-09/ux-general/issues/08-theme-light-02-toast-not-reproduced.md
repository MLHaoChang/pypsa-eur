# theme-light 02 item 1 (toasts stay light in dark mode) did not reproduce for the error banner and toasts

Status: done (#2606); merged 2026-12-11, checked against master 2026-12-30
Severity: polish
Area: ux-general (walkthrough e2e-2026-12-09)

## What

Step 7. In dark, the project-open error banner and the 'Project not found' toast are dark (`rgb(33,27,28)` on light text). Items 2 and 3 of that issue (all-zero heatmap, truncated load names) live in `pages/results/`, which PR #2409 owns, so they were not taken.

## Suggested fix

Re-check the success and crash toasts once #2409 lands; then close item 1 or name the toast.
