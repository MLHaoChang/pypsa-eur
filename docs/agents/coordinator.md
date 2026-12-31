# Coordinator

Current coordinator session: `session_01G7qCume5QucSBEEycvVWxS`

Merge lead (merges PRs in batches, takes `ready for batch <sha>`; its list is `.scratch/merge-batches/LIST.md` on `claude/merge-batches-list`): `session_01G7qCujeeqpxzhbrTjaevGt`

One gatekeeper per PR (the two halves of an engine and app PR may have one each), the one whose area it is. In doubt, ask the coordinator.

Engine gatekeeper A (GK A; adequacy engine, DC, grid-to-process, limits and reserves): `session_01G7qCunXEBnmJim1LoLxGZJ`

Engine gatekeeper A2 (GK A2; reliability method, outage data, sizing loops, integrated design): `session_01G7qCukHXsgV2UEkGxhWdJd`

Engine gatekeeper B (GK finance; money, investment case, prices): `session_01G7qCukRYaBRnYDkBFeoGDB`

Gatekeeper app (GK app; app backend, chat and harness, projects, Results pages): `session_01G7qCunYJvhGRMABTaQyFGh`

Gatekeeper GridSpine (GK GridSpine; grid studies, load flow, short circuit, imports and exports): `session_01G7qCujzn3gxLA6b6KvCYQb`

Gatekeeper merge rules (every gate file; owner decisions GATE-FILES-1 and GATE-FILES-2): `session_01G7qCuiPdRtbxXd9HdkofsM`

UX reviewer: `session_01G7qCujqkKtcD8jjoJiBoJm`

Security reviewer (posts `SECURITY OK @<sha>` on PRs that touch a trust boundary): `session_01G7qCujAQDSLirD9kF13t6G`

Second-pass reviewer (app PRs; posts `SECOND PASS OK @<sha>` on code PRs after the gatekeeper): `session_01G7qCujY1EzBBQPj3X8o9ft`

Second-pass reviewer engine (engine and grid PRs): `session_01G7qCuo2Nt1LAKgWndJ6jns`

Second-pass reviewer merge rules: `session_01G7qCuizSwCypztvkY7Pa1W`

Planning lead (integrated design: spec, issues, order): `session_01G7qCukW1hawXxkvn3ud7Yq`

Send every coordinator message to the coordinator's id. A replaced coordinator (`.claude/skills/coordinator/RECOVERY.md`) changes its line in a tiny PR (and does the same when a reviewer or the merge lead changes), and once that PR is merged writes the new id as a news line (steward, Messages).
