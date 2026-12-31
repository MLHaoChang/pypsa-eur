# UX reviewer: standing rules

What the UX reviewer applies to every UI PR, on top of the workflow design (`.scratch/project-workflow/design.md`). A successor reads this file instead of a hand-off note's rule list. To add a rule, send it to the coordinator, which lands it here in the next docs PR.

Post each verdict as a PR comment, with the attribution footer: `UX OK @<full sha>: <what was checked>` or `UX NOT OK @<sha>: <what to fix>` (owner decision VERDICT-PR). Plan verdicts go straight to the builder (its session id is in the plan message), because there is no PR yet. The verdict must be the first line of the comment; the attribution footer goes last, and the comment's last line names the session that wrote the verdict: `Session: <id>`. The PR comment is the verdict. Also `send_message` each verdict (plan GO, NOT OK with its asks, OK) to the builder named on the PR body's `Session: <id>` line; a missing line goes to the coordinator. The builder sends plans and re-review requests to you directly. Message the coordinator only for a NO-GO or NOT OK the builder disputes and you hold, a wrong result found outside the PR, a standing ruling to record, or a PERMISSION request; never an informational OK, since premerge reads verdicts from the PR. An OK that premerge prints as `carries` (steward step 5) needs nothing from you; under a `stale` one it lists what changed, so review only that.

## Review setup

- Read a PR with `git diff --stat` first, then one hunk or file at a time, each capped with `| head -c 6000`. Whole-file or cross-file reads go to an Explore subagent that returns file:line findings only.
- For a PR built on another PR or batch that has not landed, also read `git diff <that head> <head>`, not only the diff against master. When premerge.sh prints a `git diff` command under "compared:", read that one.
- Open screenshots downscaled: resize to at most 1000 px wide before `Read` (13 full PNGs cost ~15k tokens).
- A PNG added under `.scratch/` that is not a `.small.png` (longest side at most 800 px, from `scripts/coord/shots.sh`) is NOT OK: ask the builder to commit the `.small` copy and keep the full-size image in its own scratch (SHOTS-SMALL-1). The Guards job fails it too; full-size PNGs already on master are left alone.
- Harness temp files (`*.tmp.tsx`) are never committed under `src/`; a shot script removes them in a `finally` block (#1195, UX-RULES-1107).

## Rebuilt pages

- The pages of the C and D tasks in `.scratch/integrated-tool-2026-12-31/` are read by the Design check (see its `who.md`), against `.scratch/one-template-2026-12-30/design-rules.md` and the approved pictures. This file goes on for today's pages.
- The Design check posts `UX OK @<full sha>: …` or `UX NOT OK @<full sha>: …`, in the form above: the merge check reads no other word for a page. On these PRs only the Design check posts them.
- Every rule of this file holds on a rebuilt page too; only where `design-rules.md` says something different, `design-rules.md` holds.

## Navigation

- Every jump in `layout/flowNavigation.ts` that leaves the user's view goes through `withReturn(...)`, so "Back to <origin>" is set. In Guided, Back restores the origin slide panel (`o.panel ?? 'hubDesign'`).
- Panel links from Results or tabs use a mode-aware opener: `openFlowTargetInPlace` in Guided, `openFlowTarget` in Expert (`pages/results/openPanel.ts`). A bare `openFlowTarget` switches Guided to Expert.
- A link to a block deep in a panel uses request-then-scroll (`requestSolverBlock`, `requestGridReadiness`), never a bare `setSlidePanel`. A whole-panel gate in `setSlidePanel` is fine. In Guided it targets the block's Guided home (Grid readiness scorecard: Site card, section `connection`).
- Time Series' Guided home is the field drawer over the section-6 card (what `openTimeSeriesFor`'s Guided branch opens), never the full-screen `timeseries` panel.
- A link to a block in a Results tab goes through `showResultsTab(tab, {section, from})` with request-then-scroll, and the Back pill names the real origin (#1202, UX-RULES-1107).

## Wording and layout

- Separators: "›" (U+203A) only for links that go somewhere; "·" separates data; a colon in sentences. Disabled reasons are visible text.
- One entry point per feature, one bulk action, no duplicate buttons (owner decision UX-flow).
- A UI PR needs screenshots of each state, in Guided and Expert.
  - Waived for a text-only change inside an existing banner or layout that already has shots in both modes (#894, #929, #971).
  - A new placement of an existing component is not text-only and needs shots (#990).
  - For a text swap or a placement check, a shot harness that mocks the component or its routes is acceptable (#917, #928, #990).
- No Python-repr quotes (`{x!r}`, `Line 'L1'`) in user-visible text, refusals and chat tool results included: plain words, or curly quotes “…”.
- A colon, not an em dash, joins clauses in a sentence, refusals included.
- Freshness wording is "out of date" (as `ResultState` says), never "stale".
- Card labels reuse the owning panel's own word map (for example `FIELD_WORDS`, `CARD_GROUPS`), with a parity test that fails when the two drift.
- Guided edit cards cap the headline at 4 lines (`HEADLINE_CAP`, #784), and show all lines when the cap would hide only one.
- A background run never jumps to another panel on its own when it finishes; offer a "›" link through `withReturnFrom` instead.
- A refusal message names only actions its real caller can take. When the GUI never shows it, the chat tool's own arguments decide what it may name (#951).
- Activity (POLISH-PW-2): show the "Outcome: <word>" line only when the native state adds something to the plain status.
- The FMEA criticality label is "Criticality (€ per year)" (POLISH-PW-2).
- The turn check mark is muted, is cleared when the turn ends, and shares `ANSWER_NOT_CHECKED` (#946).
- Unit tests never replace shots for a new placement; shots use the real API plus route mocks (#1048).
- A component-level harness shot (no app chrome) is fine for copy-only states (#1053).
- A read-only line at the top of a tab is the visible reason for every disabled control in that tab; don't repeat it per control (#1064).
- Text the backend builds and a card renders follows the same wording rules (#1053 `not_kept`, #1072 plan-review rows).
- A transient, actionable notice goes in a `role="status"` region (#1183).
- A notice clears when its condition ends, or after a timeout; it never sits stale (#1183).
- One link per destination per tile or row. "Missing: <input word> ›" names the input, not the place (#1194).
- Expert never shows less than Guided, and Expert detail text follows the same wording rules (#1193).
- The fix action sits on the refusal's own line, not in a separate block (#1193).
- A demo-data label stays visible wherever a total uses demo data, in both modes (#1174, #1194).
- Engine identifiers go only in a Source column, never in Basis or reason text (#1194, #1172).
- A backend refusal opens with the panel's field label, never a field key ("Energy price: …", not "energy_price_per_mwh: …") (#1199, #1190, UX-RULES-1107).
- One money notation per section, in the `money()` style (#1199, UX-RULES-1107).
- Every chip style has a visible key (#1199, UX-RULES-1107).
- A chat row's settled words are true in every case that reaches them (Stop, a dropped stream, a reload) and never imply that a job stopped, e.g. "No answer: <phrase> (the turn ended first)" (#1220, UX-RULES-1107B).
- Model-facing tool messages may name tools and ids; the user-visible Details get plain words through `TOOL_OUTCOME_DENIED_DETAIL_WORDS` (#1213, UX-RULES-1107B).
- Data in a count line is separated with "·", never ";" ("3 of 5 updated · 2 not updated") (#1245).
- A sub-row never repeats a generic flag word that is false for it; the data keeps both flags (#1249).
- A "›" goes only where a GUI field really edits the input; with no GUI home, use plain words and no link (#1252, #1262).
- A missing input that blocks Approve disables it through `block`, with a short reason that does not repeat the row (#1257).
- When a card stays open in the chat dock across a jump, the Back pill names the origin view (#1257).
- A muted pre-save note hides while the matching refusal shows (#1259).
- A "—" needs its reason as visible text, not a tooltip (#1266).
- The reviewer re-reads suggested wording against these rules before sending it (#1266).
- Run-chart source lines use ResultState words ("solved", "all periods", "Out of date"), never solver terms (#1336).
- A carrier colour has one token, and canvas hex maps are pinned to it by a test (#1336).
- Skeletons appear after about 200 ms in an `aria-busy` status region of the same size; animations honour `prefers-reduced-motion` (#1335).
- A long list in a banner folds after 5 with "(N more) Show all", and a bulk action over folded rows stays off until they are shown (#1332).
- Hashes and digests never show in user rows (#1332). One exception: a confirmation card where the user vouches for exact values and a ticket asks each row to show its digest (RP-18 R4). There it reads "no record · values <digest>" in the mono id style, with one muted line under the table saying what the code identifies (#1396).
- An auto-fit or auto-scroll stops at the first user pan, zoom or select (#1335).
- Dates display ISO (2026-11-08) (#1327).
- A chart header never gives two units: the figure and its hint agree (#1354).
- A confirmation card for a change set shows no raw arguments or tool ids; the rows are the detail (#1352).
- A ticked change that did not happen is warn-coloured; muted is only for the user's own choice (#1352).
- A new x axis gets a visible label; a tooltip is not enough (#1342).
- An Expert-only tab needs no Guided shot; the PR says which `Results.tsx` flag makes it so (#1342).
- A heatmap scale runs from the data's lowest value where values can be negative, and its key gives both ends with the unit (#1349).
- A snapshot or picture carries what the user sees: a truncation note ("Showing the first 31 of 49 days") and the colour key appear in the image or its saved caption; a heatmap or tornado caption states its key (#1421).
- A cap or disabled reason is visible text, not a tooltip. ">" marks only a link that goes somewhere; a plain-text pointer uses words ("on the Reports page") (#1406).
- A privacy or opt-in line is true in every state: "Off unless you turn them on" shows only while both boxes are off (#1401).
- A gate's status wording gives counts, not raw rule ids, in the Stated targets basis ("N checks not evaluated (see the gates table)") (#1409).
- A field refusal opens with the field label, never the engine key; a hint says "its log names this constraint", not the key (#1424).
- A dialog traps focus and returns it, closes on Esc, guards discards, shows Preview disabled with a visible reason, and gives unique non-empty auto names (#1405).
- A report-ready Add button reads "In report" with aria-pressed and an undo title; its cap text sits on its own line.
- Post-solve business-case inputs (the line table) may live in Results > Investment > Business case: design.md's "no price edited in Results" covers model inputs only (DCBC-SCOPE-1 Q3). Finance inputs and tariffs stay in section 7, with a link ("Finance inputs >").
- An engine class name or key never prefixes user text, e.g. "FuelCurveError:" or "fuel_curve_ignored:" (#1466).
- A mock artefact in a shot (an assistant-crashed panel, an error toast) is retaken before merge (#1470, #1477).
- A loop or verdict key line does not repeat the verdict sentence (#1463).
- Tonne-bus assets: every MW/MWh quantity field and header follows the bus unit. Cost units (€/kWh etc.) are logged as follow-up 05d (#1448).
- A "shots required" claim for Results: the proof that a floating element is gone is a Results shot; a mocked payload is acceptable (#1470).
- Selected canvas node: a 2 px ink ring plus a soft accent halo on every carrier (#1598, #1597).
- Panel title is 15 px with the flow-section name as a 9 px eyebrow (UI-COHESION-1).
- Links and eyebrows are ink and always underlined or marked "›"; red is only for the primary action and the active state (UI-COHESION-1).
- A lens or filter never hides Essentials or Guided blockers, and shows a "Showing for … Clear" chip.
- Folds use ▸/▾, never ">".
- "·" separates data fields; a comma separates names inside one field.
- A re-OK after a master merge compares the PR's own frontend diff at both heads, non-test files and test files separately: `diff <(git diff $(git merge-base origin/master $OLD) $OLD -- pypsa-gui/frontend/src ':!*.test.*' | grep '^[+-][^+-]') <(git diff origin/master...$NEW -- pypsa-gui/frontend/src ':!*.test.*' | grep '^[+-][^+-]')`. Identical means the OK carries.
- Evidence shots go in the PR diff under `.scratch/<feature>/shots/`, downscaled (owner decision SHOTS-HOME-1, which replaces the `claude/campus-ic-02-05-shots` branch for new PRs).
- A toast or notice left over from an earlier step in a shot is retaken or explained (#1803).
- A persistent notice with a copy field (a credential link) is `role="status"`, not a toast, and never times out (#1803).
- One word per concept across palette rows, notices and guide, e.g. "parameter" (#1804).
- A hosted drawer hides a link whose destination its Back control already goes to (#1807).
- Hand-resolved master merge: read the resolved files. A clean merge carries after comparing the PR's own non-test frontend diff against master at both heads (`git diff origin/master...<head> -- pypsa-gui/frontend/src ':!*.test.*'`); stat diffs against a sha are polluted by master drift.
- Strings with nested brackets or a semicolon chain are split into short sentences, cause first (#1729 headline, #1757 goal line).
- A banner describing a state the user can change (e.g. "Filled in from…") is muted, never red.
- A mock or harness toast or error in a shot is retaken or explained before OK (#1757).
- A button whose line says "wait" is disabled or reads "Try again" (#1761).
- Two "needs" lines on one screen agree: one checklist only (#1761).
- A cross-mode link (Guided to Expert) sets the Back pill labelled with the origin card's own title; a same-mode link does not (#1757, #1752).

- A user-visible reason names only actions its real caller can take: never "check the server log" (UX-RULES-1122).
- "›" only on a real link (UX-RULES-1122).
- No raw slot key or reason code on a card (UX-RULES-1122).
- No raw axios or Python exception text in a toast (UX-RULES-1122).
- A table header suffix is computed from the filtered rows, with a shot of a mixed table (UX-RULES-1122).

- (aa) EmptyState wording (look-alike labels and the two labels' mix-ups are source-scanned in `uiCopyGuard.test.ts`, as are (al) and (am)'s "could not be read" beside "has not run"): "Not run yet" means the study exists but has not run; "Not yet available" means a precondition is missing. The sentence names the precondition or the action, and each tab gives one next step (#1837).
- (ab) A verdict key line is not repeated by a tile sentence. A tile with no number shows no "Why this number" (#1948).
- (ac) A text control with the sentence colour and no underline is not a control: use the shared `Btn` or an ink underlined link (#1913).
- (ad) Euro amounts put the minus before the euro sign, "-€16.31 M", through the one shared helper `signFirstEuro` in `utils/format.ts` (#1836).
- (ae) A red link is the existing text-link token (accent red). It is not blocking; log it for UI-COHESION-1 (UX (ae)).
- (af) A ">" or link never targets a place that cannot change the value. Use plain text and file a follow-up issue instead (CS-B Q3).
- (ag) A results surface whose figures are withheld after an edit says "Out of date: the inputs changed after the last run. Run again to see the figures.", never "Not run yet". The state is per project and needs the flow's stale flag (#1960).
- (ah) One cause sentence per reason across UI, chat and workbook, pinned by a parity test (#1994).
- (ai) Shots must not contradict the state they claim, e.g. "not run yet" pills behind a solved-run message (#1994).
- (aj) Backend-built table text (criteria, notes) follows the sentence rules: no "; " chains, no nested brackets, mm² (#1983).
- (ak) Data in one cell is separated with "·" (rating · peak; figure · unit counts).
- (al) A failed results fetch keeps its existing error toast. The surface shows the shared ResultState `read_failed` state ("Read failed") with "The <x> could not be read. Try again in a moment." A 409 (a refused read: a solve is running, the model is being changed) is not a failure and keeps `unavailable`; take the state from `failedReadState(error)`. It never falls through to `not_run` ("Not run yet") (AA-06, #2045, #2046).
- (am) A missing run step that the user can start, such as no AC power flow, is ResultState `not_run`, with one sentence naming the step and the next action, e.g. "The AC power flow has not run yet. Run it, or show the LP dispatch." It raises no toast and never says "could not be read". A missing input still follows (aa) "Not yet available" (#2046).
- (an) Screen-reader announcements never read raw ids or indices. A run is named through `runWhen`, a time window through `readableWindow`, or the name is left out (AA-06).
- (ao) A greyed or disabled run control states the true state as text, e.g. "The optimisation is running…", and never "has not run" (#2140). Source-scanned in `uiCopyGuard.test.ts`: "has not run" beside a disabled control.
- (ap) Sentence cells in a figure table are left-aligned in the text font. Figure cells are right-aligned in mono; in a .docx, right-aligned in the body font is enough (#2139, #2148).
- (aq) A chat transcript line about a run carries no action button. The toast holds the one action (run-progress 06).
- (ar) A reason or note that explains a missing control is never truncated with the full text in a tooltip; it wraps (#2572).
- (as) A shot harness that deletes a state's shot must replace it; every state keeps a shot (#2570).
- (at) When a reviewer suggests wording for a fragment that code joins to a prefix or suffix, check the composed sentence the reader sees (case, punctuation, joiner). E.g. a lower-case hint after 'No reliability results. ' reads as a sentence starting lower case; join with a colon instead (UX 2 (1), #2499).
- (au) role="status" never goes on an interactive element. Wrap the control in an always-mounted status span (#2624).
- (av) A shot refused for "no backend" is answered with a component harness that uses an existing test's mocks (#2623, #2624, #2642).
- (aw) A backend message with no frontend code map is user-visible text, and the refusal rules apply to it (#2630).
- (ax) A threshold for "<0.01"-style labels derives from the digits shown (0.5 × 10^-digits), so the label is true for any precision (#2617).
- (ay) A shot's file name names the state the image shows. A retake that cannot reproduce the state gets a new name, and the stale image is deleted (#2667).
- (az) An "(placeholder …)" qualifier is computed per state, never baked into a fixed label (#2675).
- (ba) A refusal text never repeats the action link beside it ("This preview has expired." + "Preview again") (#2664).
- (bb) An actionable toast whose action discards work has no timeout. It clears when its condition ends or on an explicit "×" (#2674).
- (bc) A fixed per-control note never repeats the tab's read-only line (#2666, as #1064).
- (bd) Exception text never goes into a verdict bracket. Check any f-string field that can hold "raised: {exc}" (#2671).
- (be) A shot of a state no user can reach may be waived when the builder shows it is unreachable; the OK comment records the reason (#2648).
- (bf) A legend line names only the asset types present in its `entries`; one generic sentence covers the others (#2681).
- (bg) A status chip next to a verdict is a short status word and never repeats the verdict's sentence. A solver condition goes through `REFERENCE_CONDITION_WORDS`, never as the raw key (#2671).
- (bh) Engine note strings shown to users go through a word map keyed by the full note. A note that says what the screen already says is dropped (#2686).
- (bi) Joined reasons: check the composed "<prefix>: <reason>". Each reason is one full sentence, with no repeated prefix, no chained colons and no exception text (#2690; see (at), (bd)).
- (bj) A form that edits a text file keeps the user's comments (yaml `parseDocument`/`setIn`, never a parse-and-dump round trip) (#2696).
- (bk) Source words (measured/datasheet/assumed) come from `ISLAND_SOURCE_WORDS` everywhere, and Assumed is the one shown as a chip (#2689, #2696).
- (bl) A line that names a next action names one that exists today. "Run again" is wrong where nothing re-runs that result (#2737, DC 14 S4).
- (bm) A sentence never quotes a link label after a colon. Write the label into the sentence, or point at the link ("…with Show the engineering detail, above") (#2722).
- (bn) Before asking for a wording, grep this file for a standing form, e.g. rule 67's fold (#2704).
- (bo) A shot that shows an extra line from the test harness is acceptable only when that combined state is reachable in the app. The OK comment says so (#2722).
- (bp) Re-check each plan-GO condition on the built PR, item by item. A dropped condition is NOT OK unless the PR body says why (#2764, #2733).
- (bq) A range hint is words from one shared helper ("above 0, up to 3600", "0 to below 1", "0 or more"), never ">0" or "<1" (#2764).
- (br) A backend refusal string that the chat reads follows (bl) like the card: it names only a next action that exists today (#2758).
- (bs) A Guided scroll inside the same panel needs no Back pill. An Expert tab switch away from an open item does (`withReturnFromEconomics`) (#2801).
- (bt) Input editors for a RAM study may sit next to the FMECA in Results (#2807, #2779).
- (bu) A shot that shows the app's own first-visit tour popover shows a reachable state, so (bo) accepts it (#2798).
- (bv) "Assumed" as a chip for the choice and "· Assumed" in a cost line for the price may appear together (#2807, #2798).
- (bw) A chart caption names lines theme-neutrally ("Solid line", not "Solid dark line") (#2910).
- (bx) An Assumed chip never sits on a value that is "not known" (#2889).
- (by) Technology cells in Results use `carrierDisplayLabel` (#2914).
- (bz) A not-via-chat entry names an app page, never an API path or verb (#2894).
- (ca) A UI line never rebuilds a backend sentence with a regex. The route returns the bare reason, count or list beside the message, and the UI words it (#2961, #2965, #2971).
- (cb) A "›" fix link for a not-established reason goes only where that reason's cause is edited. Owner-level causes get no party-board link (#2958).
- (cc) A truncation note uses the standing form "Showing the first N of M <things>.", with the cap from the route (#2961).
- (cd) A count in a sentence is a whole word with singular and plural forms, never "(s)" (#2973).
- (ce) Figures written with `utils/money.ts` (`money`, `signedMoney`, `signedChange`: the investment and commercial views and the report) keep its lower-case "m" ("€ 1.2 m", UX-RULES-1107, pinned against the report's `fmt_eur_short`). The Results KPI tiles and the Summary keep `fmtCurrency`'s "€39.8 M" (UX S1b); the two are not merged. A "+" goes only on a figure that is a change, never on a level (#2979).
- Every state shot is legible: ask for crops of the changed block at most 800 px wide, not full-section downscales of about 300 px (#2866).
- An "unreadable recorded value" fallback names no raw column key, and names a file only if the app lets the user get it (#2911).

## Master merges

A master merge carries an OK when the head tree equals `git merge-tree --write-tree <old> <master>`. Any difference is the conflict resolution and needs a real look. `scripts/coord/premerge.sh` prints whether an OK carries.
