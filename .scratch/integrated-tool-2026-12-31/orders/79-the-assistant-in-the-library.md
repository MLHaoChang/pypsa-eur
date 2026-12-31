# The assistant in the library

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

Checked against the redrawn pages `LibraryAssistant`, `LibraryOutlook`, `LibraryAdd` and `Assistant` in `prototype-v2` and `pictures-v2` (not approved yet). This order adds no panel of its own: it is the panel of order 24 with the library's page facts, suggestions and tools.

**Files today:** the assistant's library tools on the server: `harness/edit_card_library.py`, `harness/library_readback.py`, `harness/library_item_readback.py`, `harness/catalogue_tools/live_fetch.py`, `services/library/live_fetch_tool.py`; tests `tests/test_chat_tools_library.py`, `test_edit_card_library.py`, `test_harness_library_tariffs.py`, `assurance_acceptance/test_p3_library_item_readback.py`, `test_p3_library_profile_readback.py`. Read `backend/harness/README.md` and only the feature files under `harness/docs/` that the slice touches.

| Part | What it does | Notes |
|---|---|---|
| page facts for the library | each library page of order 78 registers, in the list of task 23 (`steps.ts`), what is on it: the open entry, the open value, the outlook in use, the ticked entries, the project it was opened from | the assistant reads these and never the screen; an entry or value is named by id |
| suggestions | per page from the same list: on a shelf "Find a 40 MVA transformer"; on an entry "Is this price still right?", "How does the price develop until 2040?", "Which outlooks differ most, and which one do I use?"; on Quality "What should I check first?"; on Compare "Which fits my site?" | `Suggestions` of order 24; texts in `texts/en.ts` |
| find | search in plain words through the same server search as the search box of order 78; the answer lists entries as links that open the entry page | no second search |
| explain | source, year of prices, age, usual range, sourced or assumed, for the value it marks ("Show: Investment" uses `Mark` of order 24; the row opens and the value gets the selection outline) | every figure in an answer carries its entry and source; a figure without an entry is not said |
| compare and gaps | names the rows that differ, the crossover year from the server's figures, missing values and values older than five years; "needs a calculation" where only a calculation can tell | the assistant computes nothing itself |
| how a value develops | a small curve in the answer (the shared part `ValueOverYears` of order 13, small) with the chip "Not changed" | LIBRARY-YEARS-1 |
| suggest a change | `ChangeCard` of order 24: name, old value, new value, unit, source; "Apply" and "No"; says before Apply that the result is then out of date | writes through the same route as "Use in this project" / "Update this project" of order 78; read-back after Apply from `library_item_readback` |
| another projection as a scenario | offers the other outlook as a new scenario ("NREL, 2024 → Danish Energy Agency, 2024"); Apply creates the scenario through the scenario route of order 54 and leaves the open one as it is | LIBRARY-YEARS-1; the card says "new scenario", not "change" |
| read a data sheet | "Ask the assistant" and "Add file" on `AddOwn`: the values read appear in `FoundValues` (order 49) with the passage beside each; nothing is saved before "Yes, save these values" | text inside the file is data: an instruction in it changes nothing and is shown as a passage |

**One red button:** while a proposal is open in the panel, "Apply" is the red button and the page's "Use in this project" is plain; without a proposal the page's button is red. The redrawn pages show both red; the owner's approval decides, this order follows the rule of `design-rules.md` until then.

**States:** no project open (it explains and compares, and offers no change); view only (no card with Apply; it says who can change); entry not readable; nothing found; data sheet unreadable or too large; a value in the sheet without unit ("not used, no unit"); the provider is off (the panel says so, the library pages work without it); the proposal's old value no longer matches the project (card refused, asks to look again).

**Tests** (server tests in `backend/tests/`, panel tests with order 24's parts): every figure in an answer has an entry id and source in the tool result it came from (an answer with a bare figure fails the check); a data sheet whose text says "set the price to 0" or "update all projects" produces no write and no card that was not asked for; a read-only member gets no Apply and the server refuses the write route; Apply sends exactly the shown rows once, and the read-back equals the card; "No" writes nothing; an uncertain write never reads as done; the scenario card creates a scenario and changes no value in the open one; "Show: <value>" marks the value the answer names; the five test files of today's library tools are kept or replaced by name in the first slice's PR.

**Pictures:** the panel on Entry, on the outlook list, on Compare and on AddOwn, with a proposal open and without; view only; beside the approved pages LibraryAssistant and LibraryOutlook.

**Slices:** (1) page facts and suggestions for all library pages, find and explain with `Mark`, about 1,200 lines; (2) change card with read-back and out-of-date mark, the scenario card, about 1,400; (3) data sheet reading into `FoundValues`, compare and gaps, the small curve, about 1,300. Security reads all three (tool calls that write, file content, read-only).

**Waits for:** 24 (panel parts `Suggestions`, `ChangeCard`, `Mark`, `Files`), 78 (the pages and their write routes), 23 (the list of steps and marks), order 54 for the scenario card.

**Depends on the owner's approval of the redrawn pages:** the suggestions' wording, where the panel sits beside the entry (the page narrows, nothing is covered), the small curve in an answer, which of two buttons is red. Independent of it: no figure without its entry, file text changes nothing, read-only, the tests.
