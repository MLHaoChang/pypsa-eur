# Design rules (ONE-STYLE-1, SIMPLE-UI-1)

For every page of GridSpine: start, parameters, calculation, results, reports, assistant, sign-in, in Guided and in Expert. The clickable prototype is in `prototype/` (built by `flow.py`). These rules replace DENSITY-1 (dense 9 to 11 px text).

## Simple first

1. **One screen, one question.** The heading asks it or answers it ("How reliable must it be?", "This design keeps the port running"). Anything that doesn't help with that question is closed or somewhere else.
2. **Closed rows for details.** A row has a title, a short summary of its state on the right ("6 to confirm", "5 of 5 passed") and a plus. The user can tell from the summary whether to open it.
3. **Few words.** No explaining paragraphs. A label, a number with its unit, a picture or a chart. One line of help only where people would otherwise go wrong.
4. **At most three figures** at the top of a result; one chart per screen in view.
5. **One red button per screen**, the next step. Nothing else is red: not selection, tabs, headers, lines or chips.
6. **Never hidden:** a missed goal, a wrong or missing input, an outdated result, a failed check, and how many values are assumed. These stand beside the answer in plain words, and open the matching row.

## Guided and Expert

- The same pages, steps (Site, Goal, Calculate, Result), order, words and data. Switching keeps the place and changes no value.
- Expert adds: the section list on the left, the drawing of the site instead of the picture, rows opened that experts use most, extra rows (hardest year, ranges) and the source of each value. It uses the same parts, not another layout.
- Nothing can be reached only through the assistant or only through Expert if a Guided result depends on it.

## Look

- Text: Inter. Heading 36, section 22, row title 17, text 15 to 16, smallest 13. Large tables 14.
- Surfaces white; grey `#f0f0f0` for the selected item; lines `#e0e0e0`; text `#222`, second text `#4d4d4d`.
- Red `#d0021b` for the main button and the mark. Data in blue `#27466b`; energy types keep their carrier colours in charts with several types. Green, orange and red-brown only for passed, attention and failed, always with a word.
- Corners 8 (buttons, fields), 14 to 16 (pictures, choices). No shadows, no coloured header bands, no gradients, no emoji.
- Buttons and fields at least 44 px high; 52 px for the main step. Visible keyboard focus, contrast as in `theme.contrast.test.ts`. The dark theme gets the same parts.
- Pictures are ours (`pictures/`): on the start page, projects, site and result.

## How it gets into the code

1. Shared parts first, one PR: page frame with steps and mode switch, heading, closed row, choice cards, figure row, list with values, table, bars, chart frame, status word, buttons, fields. Values live as tokens in `index.css`; a page brings no colours or sizes of its own, and a test checks that.
2. Then page by page, each PR replacing the old page, never beside it: start and projects; site and growth; goal; calculate; result; Expert sections; reports, assistant, sign-in, settings.
3. Each PR shows Guided and Expert pictures and counts words and controls in view before and after. The UX reviewer rejects a page that breaks "Simple first", also when everything works.
4. Before the first page, list every existing function and where it goes. Nothing is dropped silently.
