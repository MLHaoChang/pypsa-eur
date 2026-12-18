# E2E walkthrough: Chat assistant (2026-12-09)

Master 0c98f2b3. Backend and Vite from `/root/.venv-pypsa-gui` (pixi is not installed here). Signed in as the dev admin, blank project, 1440x900, light and dark.

**Limit:** `ANTHROPIC_API_KEY` is not set. Without a key I walked what renders (no-key gate, settings, memory, activity) and mocked `/chat/health` and `/chat/profiles` as ready, with `script` injected into POST `/chat/stream` for the scripted stub. The stub skips dispatch, guards and answer checks, so real tool use, memory proposals and Guided steps are not walked (C-09).

## Steps walked

1. Landing and sign-in, empty Projects page, dock with the no-key gate: gate banner, key form and 'Add an Anthropic API key' link render and the starter chips are hidden. Clear.
2. New blank project in Guided: hub design with the guide tour; the dock is a thin rail with a 'Chat here' companion popover (C-05).
3. Dock open (key mocked): greeting card, 7 starter chips, composer.
4. Ask about the project: scripted read tool, plain 'Done: use get network summary' line with Details. Clear.
5. Edit via chat, run a study, deny, refusal: write tier ran without a card (stub behaviour); execution tier showed 'Confirm / Run a full calculation of the network' with Approve and Deny and a 297 s timer; deny gave 'You declined. Nothing was changed.' (C-06); error banner (C-08).
6. Chip click: the opening request is collapsed under Details with the chip's title. Clear.
7. Gear popover (C-01, C-02), Activity tab (C-07), Expert mode (chips gone once a thread exists), account menu.
8. Memory dialog (empty state clear) and Settings > Assistant model (profiles, key rows, test, MCP servers).

## Findings

| id | severity | action | what |
|---|---|---|---|
| C-01 | major | fix-small | Chat panel ⚙ popover is clipped at the right edge |
| C-02 | minor | fix-small | Chat ⚙ popover ignores Escape and outside click |
| C-03 | minor | file | "Answer not checked" under every user message when checking is off |
| C-04 | polish | file | User and assistant messages differ only by a faint background |
| C-05 | minor | file | Opening the in-page companion with no key shows a 'Continuous speech is not enabled' error toast |
| C-06 | minor | file | '↓ Latest' button overlaps the last message line |
| C-07 | polish | file | Activity tab empty state is internal jargon |
| C-08 | polish | file | Chat error banner falls back to the raw snake_case kind |
| C-09 | major | file | Real-model conversations could not be walked (no ANTHROPIC_API_KEY) |

Fix in this walk: C-01 and C-02 (one PR). Everything else is filed `needs-triage`.

## Shots

- ![06-dark-dock-open.small.png](shots/06-dark-dock-open.small.png)
- ![06-light-dock-open.small.png](shots/06-light-dock-open.small.png)
- ![07-dark-ask.small.png](shots/07-dark-ask.small.png)
- ![07-light-ask.small.png](shots/07-light-ask.small.png)
- ![08-dark-edit-card.small.png](shots/08-dark-edit-card.small.png)
- ![08-light-edit-card.small.png](shots/08-light-edit-card.small.png)
- ![10-dark-run-card.small.png](shots/10-dark-run-card.small.png)
- ![10-light-run-card.small.png](shots/10-light-run-card.small.png)
- ![11-dark-run-denied.small.png](shots/11-dark-run-denied.small.png)
- ![11-light-run-denied.small.png](shots/11-light-run-denied.small.png)
- ![12-dark-refusal.small.png](shots/12-dark-refusal.small.png)
- ![12-light-refusal.small.png](shots/12-light-refusal.small.png)
- ![13-chip-clicked.small.png](shots/13-chip-clicked.small.png)
- ![14-gear.small.png](shots/14-gear.small.png)
- ![15-activity.small.png](shots/15-activity.small.png)
- ![16-expert.small.png](shots/16-expert.small.png)
- ![17-usermenu.small.png](shots/17-usermenu.small.png)
- ![18-memory.small.png](shots/18-memory.small.png)
- ![19-settings.small.png](shots/19-settings.small.png)
