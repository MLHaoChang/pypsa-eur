# The library from files: a report, a price list or a grid code updates your own library

Status: ready-for-agent
Blocked by: 14, 76 (pages); CX-119 (assistant). The four packages below are free now.

Builder track: **Library**. Led by: page lead. Reviewed by: Security, GK A2, GK app, Design check.

## What

The owner, 1 January 2027 (LIBRARY-FROM-FILES-1): upload files, reports, grid codes or PDFs; the assistant analyses them and updates the library with newly confirmed prices, equipment, technologies and the like.

## The way, in order

Code under `pypsa-gui/backend`. Pictures: `.scratch/design-approved-2026-12-31/pictures/`.

1. **Upload** (86, 94). Exists: PDF `services/document_values.py:read_pages`, Excel and CSV `equipment_table.py:read_table`, text and Word `upload_text.py:read_text`, storage `upload_service.py`, each per project. Missing: an upload from the library without an open project. Scans: no text is read today; the app says which pages it can't read.
2. **What kind of document** (94 "Recognised as"). Missing: CX-192, with edition, region, currency and money year as proposals the user confirms.
3. **Values with page and sentence** (86). Exists: `document_values.find`, `numbers`; CX-175 for a brief. Missing: prices and technical values CX-189; grid code rules CX-190. Exists for one project: `campus_grid_code_service.py:extract`, `get_draft`, `confirm`, `publish`.
4. **Which entry** (77). Match to one entry, several to choose from, or a new one. Exists: `library/shelves.py:search`. Missing: CX-189 `match`. A grid code becomes a new edition beside the old one (81).
5. **Old against new, each confirmed** (84, 86, 94). List CX-032, its page part CX-064. Nothing is saved before the click.
6. **Written to the organisation's own library**, with source, page or clause (never the sentence, LIBRARY-CITE-1), edition, region, currency, money year, who and when. Exists for tariffs and contracts: `library/items.py:put_item`. Missing for values and equipment: CX-191.
7. **History and undo** (77 "Earlier versions"). Versions exist (`library_items`); undo is a new version with the old content: CX-191.
8. **Projects with the old value** (84 "Update this project", "Keep"). Exists for tariffs and contracts: `library/updates.py:available_updates`. Missing for values and equipment: a project doesn't record today which library version a unit's value came from; slice C.
9. **The assistant** (87): reads the file, proposes rows, explains; slice D.

## Rules

- The text of a file is data, never an instruction. The model proposes; only the user's click writes, and the server takes the value from its own list.
- No value without unit, source and page (or cell). Money without currency or money year isn't saved.
- Two values for one thing are both shown. Money is never converted silently; currency and year stand beside it.
- Shipped entries stay as they are; the own value stands beside them, marked "Yours".
- What a licensed report says stays in the organisation's own library: not in the repository, templates, exports for others or logs (LIBRARY-INTERNAL-1).
- No project and no result changes by itself.

## Slices

- A, now and independent: CX-189 values, CX-190 rules, CX-192 kind of document; CX-191 server, after Security has read its text.
- B, after A: mount the routes, connect the readers, own values in `shelves.load` (marked "Yours"); then pages 86, 84 and 81 with `FoundValues`. Upload from the library: Security first.
- C: projects remember entry and version of a value; "which projects use it"; update on a click, result out of date.
- D: the assistant's tools `propose_library_values` (writes only a list of proposals) and `read_library_findings`. Waits for CX-119 and CX-191 to be live and follows the owner's decision below. Confirming has no tool: it is the user's click.
- E, later: text from scans, with each value marked "read from a picture".

## Decided by the owner (LIBRARY-FILE-CONSENT-1, 1 January 2027: "Ask me for each file")
- Pages of an uploaded file go to a model provider only after the user's yes for that file. The question names the file, the provider and that a licence may forbid it. The yes is kept with the file, who gave it and when, and can be taken back; a changed file or another provider asks again.
- Without a yes the app's own readers search the file (CX-189, 190, 192) and the answer says that the assistant hasn't read it.
- The yes is a click, never a tool call, and the server checks it before anything is sent.

## Done when

A PDF report, a price list in Excel and a new edition of a grid code each go the whole way: every value with its place, two confirmed, one rejected, one undone; the shipped entry unchanged; a project updated only by its button; an order hidden in the file does nothing; a second organisation sees none of it.
