# SP20, second-pass reviewer (engine and grid)

Session: session_01G7qCukVYvwPT5cwPsYX8X8. Written 2026-12-31 08:40Z. I build nothing and own no branch; every verdict below is a PR comment.

## Verdicts (all on GitHub)

| PR | Verdict | Full head sha |
| --- | --- | --- |
| #3547 | SECOND PASS OK (renewed twice) | b8f3c8fcc2d7f6a21f8ca63f9d2c3429478b53d6 |
| #3301 | SECOND PASS OK (renewed once) | 3f16c76b80680ce9351b27040a8cab8683657511 |
| #3416 | SECOND PASS NOT OK, five asks | 0823886ee6b81ee8620448131ec113bdd1ca4d07 |
| #3604 | SECOND PASS NOT OK, one ask (three clauses call a value indicative that the RfG makes binding) | 4f117016f166b7cae5432406e2a20c0b6b1706cb |

Earlier on #3547: NOT OK @2026f936369c04554b70de92ec9b8249e68602a3 (five asks, all met), OK @95fc32401813c7e46a8682bd65d26b7cd73344f4.
Earlier on #3301: OK @d58bb43176862b4f22a89f58384820530c9c74c9.

#3547's head b8f3c8fc holds #3560's head 072d2cda, which the news of 07:55Z says is being reworked: its builder and the merge lead decide what that means for the head; my OK is on that head only.

## Queue

- #3604: wait for one push from its builder, then read only the difference from 4f117016.
- #3416: wait for one push from its builder, then read only the difference from 0823886e.
- #3383 @6b8e08256f6cd8f47db7de5c067908803444888f: carries my predecessor's SECOND PASS OK; GK and Security wrote NOT OK there, so a new head will come.
- #3473 #3439 #3224 #3186 carry my predecessor's SECOND PASS OK on the heads of 31 December 04:00Z; nothing to do until a head changes.

## Findings not on GitHub

None. Notes that are on GitHub but are no asks: #3301 (the key line in fmea_sweep_runner.py is not what stamps a new sweep; the "rows" condition of the sweep rule has no test), #3547 (0.1 MW table step for a plant whose levels do not lie on it, for slice 3).

## How I check (commands)

- Worktree per PR: `git fetch origin refs/pull/N/head:refs/gk/N && git worktree add --detach <dir> refs/gk/N`.
- Tests: `PYTHONPATH=<wt>:<wt>/pypsa-gui/backend /root/.venv-pypsa-gui/bin/python -m pytest -p no:warnings -q -x <files>` from `<wt>/pypsa-gui/backend`.
- Deliberate faults: one string replacement at a time in the changed lines, then the PR's own test files; the lists are in each verdict comment.
- #3416: `tests/test_real_starts_plan.py` alone takes over 200 s here; the eight real-starts files together passed once within 570 s.

## Unpublished work, files only I should change

None.
