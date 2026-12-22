# The prepared merge of #3077

Never merge this branch. It holds #3077 @8666ab44, master, #3074 @a4edf2ae (since then at 5a23b053: the same two scripts and the cherry-pick were tried on it) and #3081 @5e9afb47, merged and resolved, plus one commit with the gatekeeper's six asks.

Once #3074 and #3081 are on master, on `claude/gridspine-coherence-10-batteries-links`:

1. Merge `origin/master`. Run `resolve_3074.py`, then `resolve_3081.py`, from the repository root while the conflicts are open. Check that the final heads of both PRs are the ones above.
2. Cherry-pick 1295b53b95.
3. Compare the result with this branch, run the tests of both PRs and `scripts/coord/prepush.sh`, push once.
4. Set the PR body from `pr-body-after-merge.md`, with the new head and results in "Evidence".
5. Ask GK GridSpine (9) (session_01G7qCunJt3QEuSrQaq8jNCQ), second pass (12), UX (64) and Security (14) for OKs, then send `ready for batch <full sha>` to the merge lead.
