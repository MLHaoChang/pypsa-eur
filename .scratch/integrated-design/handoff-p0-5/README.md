<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

# Hand-off of P0 (5), 22 December 2026, 14:10 UTC

- **PR #3098** still stands at eff145b4b0b3d51b4a31f55851acbda0660d733b (GK app OK there; GK A2 and second pass NOT OK there).
- **The code for its one push** is 98bac45499c12e1372aa4c1a8a9adaf8c7d76511 on `claude/integrated-design-records-wip`: both lists of asks, the critical-load rule and the reviewers' words. The commit after it adds only this folder; do not take that commit to the PR branch.
- **Waiting for** GK A2 (14), session_01G7qCukHXsgV2UEkGxhWdJd: seven points sent at 14:10 UTC (outage_cost, own lifetime cost of the confirmation, the two common-cause ids, exact figures, sized in every goal figure, not_counted, protection). They are in the message and in `contracts.py`.
- UX (67) may still answer on the two protection effects; a change of words changes no field.

## Then

1. Changes from GK A2, if any. Tests: `pytest tests/test_integrated_design_contracts.py` (split with `-k reading_fails` and `-k "not reading_fails"`, about 10 s and 30 s; `--noconftest` is faster).
2. `scripts/coord/prepush.sh`: **not run yet** on this code. vitest cannot run here without node_modules.
3. Fast-forward: `git push origin <sha>:claude/integrated-design-records`. PR body from `pr-body.md` (without its two licence lines), with the new Session line. Subscribe.
4. Ask with the full sha: GK A2 (14); GK app (9) session_01G7qCunYJvhGRMABTaQyFGh, with what changed in `contracts.py`; second pass (17) session_01G7qCujY1EzBBQPj3X8o9ft, not (16), one named test per ask (table in `p0-records.md`). Planning lead (6) session_01G7qCukW1hawXxkvn3ud7Yq gets the sha.
5. When GK A2 says "fields fixed": tell the planning lead and Generic engine (3), session_01G7qCujKhJyNruVNoRFeUQT, when it writes. The battery rule's builder, session_01G7qCujZiBEkeCEKka7LKRG, needs the names in `BATTERY_USES` and `BATTERY_CODES`: they replace what I proposed to it earlier.
6. PR 1b from `p0-records.md`, "Next". Also GK app (9)'s points 1 to 5 in `.scratch/handoffs-2026-12-22/p0-verdict-app.md` on `claude/coordinator-v104-1797911074`, and its four notes on #3098. Security is now (15), session_01G7qCujAQDSLirD9kF13t6G.
