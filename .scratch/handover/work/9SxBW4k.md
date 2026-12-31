# Project access and Save As groundwork (session_01G7qCunD43jRFfER9SxBW4k), closing note, 31 December 2026

Takes over: session_01G7qCunEoU4EQ21Nzw9RPkd (everything else).

## Landed
#3148, #3220, #3222, #3236, #3375 (25 December, 08:01Z), #3398 (25 December, 00:14Z). No PR of this session is open.

## Open: Save As groundwork, no PR yet
- Branch `claude/project-context-use-wip` @ `e79b71dac09a132c4ce8ed0c20aa6559bd8572d2`: 16 commits on master `f3af7ee1f` with #3375 merged in.
- Checks on that head: pre-push check PASS (mapped backend, mapped frontend and random-order steps cut at 45 s without a failure), 572 related backend tests and 35 related frontend tests pass. No verdict stands on this head.
- Merging with master `20b89ef80` conflicts in six files: `backend/services/project_write_gate.py`, `backend/services/pypsa_service.py`, `frontend/src/api/client.ts`, `frontend/src/api/projects.ts`, `frontend/src/components/StatusBar.tsx`, `frontend/src/layout/Sidebar.tsx`. Not resolved.

### Next steps
1. New branch `claude/project-context-use` from the wip branch, merge master, resolve the six files. The PR text's picture link uses this branch name.
2. Rerun the related tests and mutants of what the merge changed, then the pre-push check.
3. Open the PR with the text below. Title: "Refactor(pypsa-gui): Record who edited an open project and who is using it".
4. Ask Security, GK, the second pass and UX (four pictures in `.scratch/project-context-use/`). The hand merge of the refusal order (sign-in 401, project lookup, replaced project 409, other gates) goes to GK.
5. The second Save As PR follows after it. Its plan goes to GK and Security before any code. The conditions are with the coordinator.

### PR text (words agreed with Security on 23 December; update the numbers)

Preparation for Save As.

- The app records which users changed an open project since memory and disk last agreed. A change nobody can be named for counts as unknown. The record is kept in memory only and is in no answer, log or file.
- Each request, chat turn, run and save is noted while it works on a project, until the work has really ended.
- A context can be marked as replaced. A marked context takes no edit, save, solve or study: the answer is a 409 with the kind `project_context_replaced`. Opening or creating another project, signing out and stopping a chat turn stay possible.
- A route that writes project files checks the mark before its first write.
- The app shows a banner with a Reload for that answer, also when the chat gets it, and autosave waits until the reload.

Nothing in the app sets the mark, and a test checks that, so no request answers differently. The records, notes and marks hold within one server process.

265 mutants of the changed backend lines: 256 are caught, 9 survive.

![The banner](https://raw.githubusercontent.com/MLHaoChang/pypsa-eur/claude/project-context-use/.scratch/project-context-use/banner-dark.small.png)

## Known limits
- The records, notes and marks of the groundwork hold within one server process.
- `test_harness_provider_parity.py` (package `requests`) and `test_workflow_provider_parity.py` (network) fail in this kind of container on master too.
- Two small follow-ups are with the coordinator.

## Local branches not pushed
`claude/project-context-use` (old local copy, same change as the wip branch) and `claude/assistant-tools-one-check` (replaced by #3398): nothing in them is missing elsewhere.
