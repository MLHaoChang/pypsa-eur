# OLD-PRS-1: where this stands (paused for the usage limit)

Builder: session_01G7qCumYoufiqBgrLn9fHvu. All work is pushed. This branch holds only this note; do not merge it.

- #3429 (tests, `claude/tests-from-old-prs`, head e3860175911fa5703dbe9ac7d8c907ed349df035): review asked from the app gatekeeper, no verdict seen. CI not seen finished.
- #3426 (documents, `claude/research-from-old-prs`, head 41a83cf382afd5d9eaab0df82731a216859932c8): the gatekeeper's one ask (on 7525c8ecc) is done in this head; re-check asked, no verdict seen. CI was green on 7525c8ecc; not seen on this head.

Next, for each PR: wait for CI (`scripts/coord/ciwait.sh`), get "GK OK @<head>", run `scripts/coord/premerge.sh <pr>`, send its `premerge ok` line to the merge lead. Merge only when the merge lead names it.

After both merge, one message to the coordinator: "PR n is covered" for #301 #331 #355 #368 #375 #424 #522 #608 #664 #710 #379 (by #3429) and #360 #491 #524 #558 #567 (by #3426), plus what was left out: everything on those five branches that no document on master cites (code, scripts, evidence files and the other notes). Close none. #428 and #437 belong to others.
