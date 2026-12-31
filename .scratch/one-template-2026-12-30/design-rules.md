# Design rules (ONE-STYLE-1, SIMPLE-UI-1, EXPERT-WORKBENCH-1, NOTHING-LEFT-OUT-1, TIME-SERIES-1, END-TO-END-1, GUIDED-PATH-1)

For every page of GridSpine: start, parameters, calculation, results, reports, assistant, sign-in, in Guided and in Expert. The clickable prototype's source is in `prototype/` on branch `claude/merge-batches-list` (this folder there; not on master) (`flow.py`, `ext.py`, `ext.js`; test `fchk.sh`); the owner holds the page itself. `functions.tsv` gives every function its place (binding; `feature-map.md` is an old draft). These rules replace DENSITY-1 (dense 9 to 11 px text).

## Nothing that influences the result is left out (both modes)

Every input the engines read has a place on screen, in Guided too: in view, or in a closed row whose summary names the values that matter most. Each value shows its source (yours, source, template, assumed, calculated). A test compares the list of inputs the engines read with the inputs the pages show; a missing one fails. When a screen needs more to be understood, show more.

## End to end

The design covers sign-in, projects, scenarios, versions, inputs, calculation, results, reports, assistant, library and settings, not only the path through a template. `functions.tsv` is binding: no function disappears without the owner's yes.

- **Header on every page:** project and open scenario (opens the project pages), saved state (opens the versions), assistant, Guided or Expert.
- **Project pages:** overview, scenario tree (branch, rename, delete, compare, calculate all), versions, calculations, reports, files, people, settings.
- **Assistant on every page:** knows the open page, explains, and changes values only through a card with Apply and No; text, speech and files. It never computes a figure or a verdict.

## Guided: one path, no step missed

Place, years, needs and products, growth, hour by hour, equipment, prices; reliability, outages and maintenance, technical limits, CO2, budget; check, calculate, result. The step list shows what has been looked at. In both modes only missing or wrong inputs block Calculate. The check page lists each step with its value and unseen steps with "Accept template values"; the result carries the count of assumed values. CO2 limits and the budget can differ per year. A new energy type or product runs through all later steps by itself.

## Time series

One editor in both modes, for every need and product, vehicles, wind, solar, temperature, heat pumps, inflow, all prices, and outages with maintenance per kind of equipment. Each series: chart by year, week, average day and all hours; origin (generated, market data, own file, library, fixed value); its generator's own parameters with source; all years or from one stage on; single hours by hand; scale; back to the template. It must offer at least what today's generators, uploads, refinements and comparisons offer.

## Guided: simple first

1. **One screen, one question.** The heading asks it or answers it ("How reliable must it be?", "This design keeps the port running"). Anything that doesn't help with that question is closed or somewhere else.
2. **Closed rows for details.** A row has a title, a short summary of its state on the right ("6 to confirm", "5 of 5 passed") and a plus. The user can tell from the summary whether to open it: it names the main value and how many values are assumed, never only "nothing changed".
3. **Few words.** No explaining paragraphs. A label, a number with its unit, a picture or a chart. One line of help only where people would otherwise go wrong.
4. **At most three figures** at the top of a result, the picture of the site beside the answer; one chart per screen in view.
5. **One red button per screen**, the next step. Nothing else is red: not selection, tabs, headers, lines or chips. Selected: dark blue outline with a white edge. Fault: red-brown, with a word. Lines: neutral or by voltage.
6. **Never hidden:** a missed goal, a wrong or missing input, an outdated result, a failed check, and how many values are assumed. These stand beside the answer in plain words, and open the matching row.

## Expert: an engineering workbench

It should feel familiar to people who use network calculation programs.

- **Fixed areas:** toolbar on top; project tree on the left; the network diagram in the middle; properties of the selected element on the right; element table and messages below; a status bar. Table and properties can be closed.
- **Free modelling:** add, connect, duplicate and delete any element or busbar; undo. The template is only the starting point. Selecting in the tree, the diagram or the table selects everywhere.
- **Every parameter editable:** properties in groups (General, Technical, Failures, Cost, Years, Space, Time series; electrical values stand under Technical), with unit and source. The table edits many elements quickly.
- **Studies** are chosen and set up one by one (reliability as first sized, sizing, outages with load flow, short circuit, grid code, faults and islanding, economics), with method and settings. Switching a study off never leaves a verdict that needs it.
- **Results** as tables per stage and as loadings on the diagram; messages name the element and open it.
- **Not crowded:** one main view at a time, compact but readable (13 px, rows 28 to 36 px), no explaining paragraphs, no coloured bands, no nested cards. Standard symbols for equipment.

## Both modes

One project, one set of data, the same steps, words, colours and pictures; Expert adds the technical term in brackets (EXPERT-TERMS-1). Switching keeps the place and changes no value. If the network was changed in Expert beyond what Guided can show, Guided says so and lists it, and calculates with it.

## Look

- Text: Inter. Heading 36, section 22, row title 17, text 15 to 16, smallest 13. Large tables 14.
- Surfaces white; grey `#f0f0f0` for the selected item in lists, tabs and switches; in diagram, map, plan, 3D and on choice cards a dark blue outline with a white edge; lines `#e0e0e0`; text `#222`, second text `#4d4d4d`.
- Red `#d0021b` for the main button and the mark. Data in blue `#27466b`; energy types keep their carrier colours in charts with several types. Green, orange and red-brown only for passed, attention and failed, always with a word. One exception: units added by the calculation have a thin green outline and the word "New" in their name. If such a unit is selected, the blue outline stands around the green one.
- Corners 8 (buttons, fields), 14 to 16 (pictures, choices). No shadows, no coloured header bands, no gradients, no emoji.
- Guided: buttons and fields at least 44 px high, 52 px for the main step. Expert: 30 px, corners 4. Visible keyboard focus, contrast as in `theme.contrast.test.ts`. The dark theme gets the same parts.
- Pictures are ours (`pictures/`, same branch): on the start page, projects, site and result.

## Which pictures are approved

None yet: the owner sees the redrawn pages first (`../integrated-tool-2026-12-31/who.md`). Until then only these rules count, and no page is built. After the approval this section names the commit with the approved pictures.

## How it gets into the code

1. Shared parts first, one PR: page frame with the step list at the side (PROGRESS-1) and the mode switch, heading, closed row, choice cards, figure row, list with values, table, bars, chart frame, status word, buttons, fields. Values live as tokens in `index.css`; a page brings no colours or sizes of its own, and a test checks that.
2. Then page by page, each PR replacing the old page, never beside it: start and projects; site and growth; goal; calculate; result; the Expert workbench area by area; reports, assistant, sign-in, settings.
3. Each PR shows Guided and Expert pictures and counts words and controls in view before and after. The Design check rejects a Guided page that breaks "simple first" and any page that leaves out an input that influences the result, also when everything works.
4. Before the first page, list every existing function and where it goes. Nothing is dropped silently.

## Review first (REVIEW-FIRST-1, 30 Dec 2026)

- `feature-map.md` was sorted by file names. It is a draft until the end-to-end review of all functions is in; places are decided after that, with the owner.
- EXISTING-SITE-1: every template can start from the existing site as a single line diagram (grid connection, line, transformer, busbars, lines to parts of the site, existing generation, battery, diesel). The plan expands, replaces or converts from there, as scenarios.
- IMPORT-1: a workbook or a grid code (PDF or template) fills the inputs directly; every value found is shown with its place in the file and confirmed before use.
- STEP-1: every time series can be entered hourly, daily, weekly, monthly, yearly or flat, with or without keeping the hourly shape.
- MODES-CHECK-1: every function is in Guided and in Expert, in the right section, from the same stored value.

## After the five reviews of 31 December 2026

Where this section differs from an older part of this file or from the template spec, this section holds.

- **New elements only if they make the whole design better**: more beautiful, easier to understand or more appealing (DESIGN-ADD-1). The proposal names what it replaces if a screen gets full.
- **Site step:** "What is on your site?". Template, own diagram or "build it myself" is asked once before the picture opens, later in a menu. One row above a large picture (view, year, add, undo, and one menu "Show" for names, load, ground and models). A unit's values only on its card. Busbars and "old and new" closed. Tools for lines and corners only while editing.
- **Years on the picture:** one slider from today to the last year (it stops only at today and the expansion years, never at values in between; each stop shows its year and can be clicked or reached by keyboard; if the headline names a year inside a stage, the site shows the units in service in that year, with the year written on the picture), in all four views and on the result; new units appear, retired ones go. It replaces the row of year buttons and the stage cards. Still version for people who switched motion off.
- **Result:** the answer and the realistic site stand side by side, new units marked; below it the bar against the goal. The headline names the worst year and need ("2.7 h, worst in 2034, cranes"). Three figures: investment, carbon-free share, grid checks. Below: one picture of the energy flow over the year. Equipment by year is one table, closed. "As first sized" is reworded in plain words.
- **Expert:** one row of controls above the picture; no card while the properties are open; the assistant has its own reserved place and never covers values; Calculate is always there; the tree in five groups (Network, Inputs, Limits, Studies, Results); lines drawn as lines, their loading on the diagram.
- **Diagram:** one style and one set of symbols everywhere, names never crossed by lines; only electrical things hang on an electrical busbar; tested with five busbars.
- **Card and properties have the same groups:** General, Technical, Failures, Cost, Years, Space, Time series.
- **Small pictures of units** from our own 3D models in "What may be built", in "Add a unit" and on the card.
- **The assistant shows what it means:** it marks the unit, value or bar it speaks of; a proposed change appears as old and new value with Apply or No.
- **One way to more values** per page. **Long forms** show the four or five values that matter; "Random number" is never among them in Guided.
- **Charts:** figures name their period; no line for a thing without a value; axes at least 13 px. Controls in Guided at least 44 px high, also in the views.
- **Figures come from one source:** the count of assumed values is the same everywhere; a step with assumed values shows "3 assumed", not only a tick.
- **Changing an input from the result** asks once: here or in a new scenario; the old figures stay beside the new ones.
- **"Keep in my plan"** fixes the unit's size and marks the result out of date.
- **"Share" bars** are scaled to the whole investment.
- Library, settings and data upload do not mark a step as current.

### Owner's answers, 31 December

- EXPERT-TERMS-1: Expert shows the plain word with the technical term in brackets, "Hours without supply (LOLE)", "Loss of one unit (N-1)"; Guided only the plain word.
- PHONE-1: on a phone, projects, site, results and the assistant can be read and used; setting up and editing needs a tablet or computer.
- PROGRESS-1: Guided shows progress once: the list of steps at the side, finished groups folded. No steps at the top, no "Step 3 of 14". Where the list does not fit, it folds into one button with the name of the current step.
- GOAL-CURVE-1: after a first run, a button beside the goal calculates what a stricter or looser goal costs. Only calculated points, never a guess.
- LANGUAGE-1: English; all texts in one place so that a language can be added.
