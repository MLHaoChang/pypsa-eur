# Design rules (ONE-STYLE-1, SIMPLE-UI-1, EXPERT-WORKBENCH-1, NOTHING-LEFT-OUT-1)

For every page of GridSpine: start, parameters, calculation, results, reports, assistant, sign-in, in Guided and in Expert. The clickable prototype is in `prototype/` (built by `flow.py`). These rules replace DENSITY-1 (dense 9 to 11 px text).

## Nothing that influences the result is left out (both modes)

Every input the engines read has a place on screen, in Guided too: in view, or in a closed row whose summary names the values that matter most. Each value shows its source (yours, source, template, assumed, calculated). A test compares the list of inputs the engines read with the inputs the pages show; a missing one fails. When a screen needs more to be understood, show more.

## Guided: simple first

1. **One screen, one question.** The heading asks it or answers it ("How reliable must it be?", "This design keeps the port running"). Anything that doesn't help with that question is closed or somewhere else.
2. **Closed rows for details.** A row has a title, a short summary of its state on the right ("6 to confirm", "5 of 5 passed") and a plus. The user can tell from the summary whether to open it.
3. **Few words.** No explaining paragraphs. A label, a number with its unit, a picture or a chart. One line of help only where people would otherwise go wrong.
4. **At most three figures** at the top of a result; one chart per screen in view.
5. **One red button per screen**, the next step. Nothing else is red: not selection, tabs, headers, lines or chips.
6. **Never hidden:** a missed goal, a wrong or missing input, an outdated result, a failed check, and how many values are assumed. These stand beside the answer in plain words, and open the matching row.

## Expert: an engineering workbench

It should feel familiar to people who use network calculation programs.

- **Fixed areas:** toolbar on top; project tree on the left; the network diagram in the middle; properties of the selected element on the right; element table and messages below; a status bar. Table and properties can be closed.
- **Free modelling:** add, connect, duplicate and delete any element or busbar; undo. The template is only the starting point. Selecting in the tree, the diagram or the table selects everywhere.
- **Every parameter editable:** properties in groups (General, Electrical, Failures, Cost, Stages), with unit and source. The table edits many elements quickly.
- **Studies** are chosen and set up one by one (reliability as first sized, sizing, outages with load flow, short circuit, grid code, faults and islanding, economics), with method and settings. Switching a study off never leaves a verdict that needs it.
- **Results** as tables per stage and as loadings on the diagram; messages name the element and open it.
- **Not crowded:** one main view at a time, compact but readable (13 px, rows 28 to 36 px), no explaining paragraphs, no coloured bands, no nested cards. Standard symbols for equipment.

## Both modes

One project, one set of data, the same steps, words, colours and pictures. Switching keeps the place and changes no value. If the network was changed in Expert beyond what Guided can show, Guided says so and lists it, and calculates with it.

## Look

- Text: Inter. Heading 36, section 22, row title 17, text 15 to 16, smallest 13. Large tables 14.
- Surfaces white; grey `#f0f0f0` for the selected item; lines `#e0e0e0`; text `#222`, second text `#4d4d4d`.
- Red `#d0021b` for the main button and the mark. Data in blue `#27466b`; energy types keep their carrier colours in charts with several types. Green, orange and red-brown only for passed, attention and failed, always with a word.
- Corners 8 (buttons, fields), 14 to 16 (pictures, choices). No shadows, no coloured header bands, no gradients, no emoji.
- Guided: buttons and fields at least 44 px high, 52 px for the main step. Expert: 30 px, corners 4. Visible keyboard focus, contrast as in `theme.contrast.test.ts`. The dark theme gets the same parts.
- Pictures are ours (`pictures/`): on the start page, projects, site and result.

## How it gets into the code

1. Shared parts first, one PR: page frame with steps and mode switch, heading, closed row, choice cards, figure row, list with values, table, bars, chart frame, status word, buttons, fields. Values live as tokens in `index.css`; a page brings no colours or sizes of its own, and a test checks that.
2. Then page by page, each PR replacing the old page, never beside it: start and projects; site and growth; goal; calculate; result; the Expert workbench area by area; reports, assistant, sign-in, settings.
3. Each PR shows Guided and Expert pictures and counts words and controls in view before and after. The UX reviewer rejects a Guided page that breaks "simple first" and any page that leaves out an input that influences the result, also when everything works.
4. Before the first page, list every existing function and where it goes. Nothing is dropped silently.
