# Replacing a lost coordinator

Only when the coordinator session cannot go on, or the owner asks for a new one. A long context is not a reason: see "Compaction" in [`SKILL.md`](SKILL.md). When the old session cannot do its steps, the successor starts from the last uploaded state file (the board's `state/coordinator` doc).

1. **Brief.** Write a coordinator brief at the top of the state file (`## Coordinator brief`, with [Time](SKILL.md#time)'s stamp). It holds live state only; the standing rules are in this skill, which the new coordinator reads:
   - the master SHA, from `git rev-parse origin/master` as you write;
   - pending PRs, each with its head SHA and the gatekeeper's OK for that SHA;
   - live sessions, each with its id and package;
   - owner decisions not yet in `docs/agents/owner-decisions.md`, in the owner's words;
   - open owner questions;
   - each dashboard's link and its datasets' last `ArtifactData` `if_version`, and the routine's trigger id.
2. **Upload the state.** Refresh the board ([Dashboard](SKILL.md#dashboard)), so the published `board.json` holds every local edit. Upload `coordinator-state.md` and `~/.claude-coordinator-now.md` too (Artifact `publish`, `asset: true`, `url` the board) and record their ids in the board's `ArtifactData` doc `state/coordinator` (`{state_asset, now_asset, at, by}`). The successor downloads all three files rather than retyping the brief or replaying board edits.
3. **Create.** `create_session` the new coordinator on this session's model, with a prompt that carries both asset ids, the open owner questions and this text: "You are the coordinator for MLHaoChang/pypsa-eur. Read `.claude/skills/coordinator/SKILL.md`. First, download the state file (Artifact `read`, `url` the board, `path` the state asset id) to `coordinator-state.md` in your scratchpad, the notes asset to `~/.claude-coordinator-now.md` and `board/board.json` from `datasets/board`'s `source.url`, put your own id (`get_session`) in `docs/agents/coordinator.md` through a PR of its own that changes that one file only (never bundled with status or issue edits), opened and merged in the same sweep: docs-only PRs skip the backend shards, so it lands in minutes while every other session still messages the dead id, and `send_message` me when the files are saved."
   The new coordinator takes the title `★ Coordinator` and writes its session branch to `~/.claude-coordinator` (see the top of this skill).
   The new coordinator also runs Artifact `open` on each dashboard in [Dashboard](SKILL.md#dashboard). The app lists only the artifacts a session has published or opened, so without it the owner's panel shows no dashboard after a rotation.
4. **Hand over the routines.** The new coordinator recreates and rebinds both routines (the sweep and the dashboard refresh) itself, with no owner step (owner decision ROUTINE-AUTO-1): `get_trigger` each old one, `create_trigger` a copy with the same name, cron and prompt (`initiation: human_request`), then `update_trigger` the old one to `enabled: false`. If a `create_trigger` is refused, tell the owner which routine still points at the old session.
5. **Tell the sessions.** `send_message` the new id to every live session, builders and reviewers included, not only those that send you work. A reviewer's rotation is the same one-file `docs/agents/coordinator.md` PR, merged in the same sweep, before its new id is sent. When a reviewer or builder rotates, send its new id to the sessions that send it work. Status sweeps go in a separate docs PR.
6. **Archive** this session once the new coordinator confirms the brief is saved and the id PR is merged, not before. Until then it stays live and relays anything that reaches it to the new coordinator.

When this coordinator's children would hit the session-chain depth limit, the owner starts the successor at depth 0 (owner decision ROTATE-DEPTH).

Done when the routine fires into the new session, every live session has the new id, `docs/agents/coordinator.md` on master holds it and the old coordinator is archived.
