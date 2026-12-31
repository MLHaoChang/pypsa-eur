# Successor for #3629, #3650, #3631 (session_01G7qCumAsoPNYApRT7KxoCL)

Updated 2026-12-31 ~10:20 UTC. Replaces the next steps of `QD9oz9dA.md` and `A2hNvd.md`.

- #3629 @b44085b9: GK A2, second pass, Security, UX OK. Waiting: GK app, CI backend shards. Then merge master once (premerge: `models/schemas.py` code overlap without a test file; trial merge clean), merge the new head into #3650's branch.
- #3650 @fc898a2c: asked GK A2, GK app, second pass, Security, UX. No CI while its base is not master; it runs after #3629 lands and the base is master.
- #3631 @17174956: GK A2 OK current; second pass asked; no app files, so no GK app. Label `lands-in-batch`.
- Mining window (spec `.scratch/mining-default-window/spec.md`): measuring on master 20b89ef8 through `run_simulation`. Default window: 49 s, objective 185,374,833, 0 curtailed hours in it. Full year: running.
