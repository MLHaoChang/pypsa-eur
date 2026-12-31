# Assistant: new panel with all 23 functions of today

## Order (page lead, 31 December 2026; read on master afd1f0c6; shared rules in `../page-orders.md`)

The library part (LIBRARY-DESIGN-1, task 79) is not in this order.

**Files today:** `components/ChatPanel.tsx` (4,486 lines), `AssistantDock.tsx` (393), `CompanionLauncher.tsx` (317), `CompanionOutcome.tsx`, `ChatLaunchGreeting.tsx` (280), `ChatMarkdown.tsx`, `AssistantActivity.tsx`, `AssistantResultCard.tsx`, `ConfirmationCard.tsx` (693), `EditCard.tsx` (436), `ChangeSetCard.tsx`, `SweepCard.tsx`, `LiveFetchCards.tsx`, `CheckedAnswerControl.tsx`, `CheckedChart.tsx`, `CheckedEvidenceCard.tsx`, `DictationControls.tsx`, `liveWalk.ts`, `ChatAccess.tsx`, `ChatRestrictions.tsx`, `AssistantModelSettings.tsx` (902, goes to task 44), `UploadProgressToast.tsx`, `components/memory/` (7 files), `store/chatStore.ts` (751), `api/chat.ts` (763), hooks `useAudioDictation`, `useLiveSpeech`, `useSpeechToText`, `usePlanContinuation`, `useChatProfiles`. About 150 test files (`../tests-today/inputs-start-assistant.md`, the chat panel list). The server side (`harness/`) is not rebuilt here.

**Rule for this task:** the stream, queue, store, API client and hooks stay as they are, with their tests. Only what is drawn is replaced. `ChatPanel.tsx` is first split without a change in behaviour, then each part gets its new look.

**New in `assistant/`**

| Part | Props and data | Functions | Replaces, deleted in the same slice |
|---|---|---|---|
| `Panel` in `frame/AssistantPlace` | open, pinned, width; never covers values; folds while a result needs the room | H40 | `AssistantDock.tsx`, the dock code of `ChatPanel.tsx` |
| `Figure` | mood: waiting, listening, thinking, answering; still under reduced motion (ASSIST-LOOK-1) | - | `CompanionLauncher.tsx` look |
| `Suggestions` | the suggestions of the open step from `steps.ts` (task 23); one field "ask something else" | H42, H47 | `ChatLaunchGreeting.tsx`, the starter and workflow menu |
| `Conversation` | turns from `chatStore`; retry, edit, copy, new, clear, rewind; resume after reload; transcript export and import | H41, H45, H55, H56, H57 | the turn list of `ChatPanel.tsx`, `ChatMarkdown.tsx` |
| `ChangeCard` | what changes: name, old value, new value, unit, source; Apply and No; several rows with ticks; read-back after Apply; "cannot be undone" said before | H43, H65 | `ConfirmationCard.tsx`, `EditCard.tsx`, `ChangeSetCard.tsx`, `SweepCard.tsx` |
| `Mark` | the unit, value or bar the assistant speaks of gets the selection outline on the page (by id from task 23) | H60 | - (new) |
| `Outcome` | tool lines, progress of a job, charts, evidence, files; checked answers with evidence and why | A83, G12, H54, H58 | `AssistantActivity.tsx`, `AssistantResultCard.tsx`, `Checked*.tsx`, `LiveFetchCards.tsx`, `CompanionOutcome.tsx` |
| `GoalStrip` | goal, round, pause, resume, stop | H46 | the goal strip of `ChatPanel.tsx` |
| `Files` | attach, paste a picture, list, download, delete | H49, H50 | the upload code of `ChatPanel.tsx`, `UploadProgressToast.tsx` |
| `Voice` | dictate; live conversation; spoken answers; mute | H61, H62 | `DictationControls.tsx`, `liveWalk.ts` wiring |
| `Memory` | proposed memory to accept or refuse; review of recent work | H63, H66 | `components/memory/` look (its logic stays) |
| `Access` | what the assistant may do; restrict it | H44 | `ChatAccess.tsx`, `ChatRestrictions.tsx` |

**States:** no key (the place says who can set it; pages, tours and local opening still work); model not ready (Send off with a hint); streaming; stopped; a card waiting while the panel is closed (shown beside the closed panel); view-only member (cards without Apply, with the reason); project changed under an open card (card blocked); job running in the background; phone (explains only, no change card, "Changes need a larger screen"); reduced motion; a turn that could not be read after reload (said).

**Tests** (`../tests-replaced.md` A1 to A6; each deleted chat test names its new one): all 23 functions once in the new panel, also with a second provider; a read-only member can change nothing; a malformed or incomplete card cannot be applied; Apply sends exactly the ticked rows; an uncertain write never reads as done; a job not done gets no tick; a prepared request is never sent by itself; Stop clears the queue; the microphone stops on every way out; nothing dictated is sent by itself; text of a card is never markup and links go only to the app; a late action never overrides the user's move; the panel never covers a value at 1024 × 700; without a key no request leaves. The snapshot `ChatPanel.sendRequest` is deleted with the tool rows it pins.

**Pictures:** panel open, folded and pinned in Guided and Expert, light and dark; the figure's four moods and its still version; a change card with one and with several rows; the mark on a unit and on a bar; each state; phone.

**Slices:** (0) `ChatPanel.tsx` split into the parts above with no change on screen and all tests green (a move; large, counted apart); (1) `Panel`, `Figure`, `Suggestions`, about 1,200; (2) `Conversation` and `GoalStrip`, about 1,400; (3) `ChangeCard` with read-back, about 1,500; (4) `Outcome` and checked answers, about 1,400; (5) `Files`, `Voice`, about 1,200; (6) `Memory`, `Access`, `Mark`, phone, about 1,300. Security reads slices 3, 5 and 6.

**Waits for:** task 23 (suggestions and marks by id), task 14 slice 1 (the place), task 13 (parts). Slice 0 can start with the owner's approval alone.

**Depends on the owner's approval of the redrawn pages:** the figure and its moods, the place and width of the panel, the look of the change card and of the suggestions. Slice 0, the stream, the queue and every guarantee in the tests do not.

**Checked against the redrawn pages (`prototype-v2` and `pictures-v2`, 31 December; not approved yet; the page wins over this order where they differ in look or words):** Assistant, LibraryAssistant. The panel narrows the page and covers nothing; head "New" and "Close"; an answer may carry "Show: <value>"; a proposal shows old → new with "Apply" and "No"; below, suggestions, the box "Ask, or say what to change", "Send", "Talk", "Add file". Open point: with a proposal open the pictures show two red buttons ("Apply" and the page's own); see order 79 for the rule this order follows.
