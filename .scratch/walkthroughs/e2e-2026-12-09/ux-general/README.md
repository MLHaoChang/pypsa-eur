# End-to-end walkthrough: UX/UI general (2026-12-09)

Master 2410bb08. Backend (uvicorn) and Vite from `/root/.venv-pypsa-gui`, dev admin, Chromium 1440x900 and 1280x800, light and dark. Driven with Playwright; shots are `.small.png` only. No `ANTHROPIC_API_KEY`, so the chat dock was seen only in its no-key state (the Chat walkthrough owns it).

## Intended use

From `.scratch/ui-cohesion`, `ui-modern`, `ui-polish`, `theme-light`, `command-palette-a11y`, `ux-walkthrough-2026-11` and `pypsa-gui/CONTEXT.md`: one app shell where a user signs in, sees a calm Projects home, creates a project, works in Guided or Expert on the same project state, switches theme and mode from the sidebar, header or command palette, and meets clear empty and error states.

## Steps walked

1. **Sign-in and cold start.** Landing renders after the first compile; Projects home empty state ("No saved root projects yet. Start a new project...") is clear in light and dark. Clear.
2. **Projects home chrome.** Header actions (New project, Open admin, Sign out), four start tiles, Decision study greyed with "Desktop app only for now". No theme control here (07).
3. **New project dialog.** Name preselected, Create enabled, tabs for each start kind. Hint text uses an em dash (04).
4. **First open in Guided.** Hub design, tour popover, banner, sidebar. The popover covers the step heading (05).
5. **Theme, palette, mode.** Sidebar toggle switches `data-theme` and re-renders every surface. Ctrl K opens a combobox over a listbox of 18 options; Escape returns focus to the control that opened it. Mode switch to Expert from the header and the palette, persisted after reload. Subtitle casing (01). Landmarks (02). Focus lands on `<main>` at load by design.
6. **Expert shell at 1280 and 1440.** Header, sidebar, canvas, tabs; the empty-network card guides to Add a bus. The grouping toggle reads Grp / Each (06). Header search is no longer clipped at 1280.
7. **Error states.** Unknown route falls back to Projects home; a missing project id shows a banner and a toast over the stale project (03). Dark error banner and toast are dark (08).

## Findings

| id | step | severity | what | action |
|---|---|---|---|---|
| 01 | 5 | polish | Palette subtitles show raw lowercase values | fix-small |
| 02 | 5 | minor | Sidebar landmark unlabelled | fix-small |
| 03 | 7 | major | Missing project id: stale project stays editable, double error | file |
| 04 | 3 | polish | Em dash in new-project hint (#2444 files) | file, for Project setup |
| 05 | 4 | minor | Tour popover covers the step heading; hand-work line twice | file |
| 06 | 6 | polish | Canvas toggle 'Grp' / 'Each' | file |
| 07 | 2 | minor | No theme control on Projects home | file |
| 09 | 5 | minor | Tour card renders over the open command palette and hides its results | file |
| 08 | 7 | polish | theme-light 02 item 1 not reproduced; items 2 and 3 are in #2409's files | file |

Totals: 1 major, 4 minor, 4 polish (09 added after UX review of #2451). Not seen: the cold-start blank first paint exists only under the Vite dev server (first compile takes several seconds); the production build was not checked.

For other areas: the chat panel was seen no-key only (Chat); 04 (Project setup).

## Shots

- ![02-projects-light](shots/02-projects-light.small.png)
- ![02-projects-dark](shots/02-projects-dark.small.png)
- ![03-blank-click](shots/03-blank-click.small.png)
- ![04-new-project-light](shots/04-new-project-light.small.png)
- ![06b-palette-expert-dark](shots/06b-palette-expert-dark.small.png)
- ![07-expert-dark](shots/07-expert-dark.small.png)
- ![10-expert-light-1280](shots/10-expert-light-1280.small.png)
- ![12-badproject](shots/12-badproject.small.png)
- ![13-toast-dark](shots/13-toast-dark.small.png)
