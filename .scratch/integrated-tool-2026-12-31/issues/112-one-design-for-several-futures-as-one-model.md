# One design for several futures, as one model: check and prototype

Status: ready-for-agent
Blocked by: 104; for the look at stages: 25
Size: 1 PR, about 500 lines (prototype and note, no product code)
Can start before the new pages: yes

Owner, 31 December 2026: quick scenarios, a tree, all calculated together, compared. Facts: `../scenarios-together.md` (master 20b89ef806). Builder track: **Scenarios together**. Led by: planning lead. Reviewed by: GK A2, SP18, Finance.

## What

A different thing from running scenarios together (`../scenarios-together.md`, section 4): one model holds all futures, the sizes are decided once for all of them, the running per future. The installed PyPSA (1.1.2) offers it (`n.set_scenarios`, and a preference against bad outcomes); the app doesn't use it and refuses such a network in three places.

A throwaway prototype outside the product, on two templates and the long case, answers:
1. Does it give the expected design? Three futures with equal weights against the three separate runs: the one design lies between them and its cost in each future is stated.
2. Size: memory and time for 2, 3 and 5 futures, on sample weeks and on the full year, against the separate runs side by side.
3. What it can't be combined with today: several years, whole units, the app's own rules (reserve, island, yearly limits, N-1), the commercial rules that refuse it (`commercial/lp_bindings.py:1910`).
4. What the user would see: one design, its cost and missed load in every future, and what it costs more than the best design of each future alone.

## Done when

`../research/one-model-for-several-futures.md` answers the four points with numbers and ends with a proposal: offer it (then with which limits, and the tasks for it), or not yet. To the owner as a question.

## Not in it

Any product code, any page.
