# Second pass (17), state for the handover, 31 Dec 08:15Z. I don't push the note myself: my commission says I push nothing. Please file this text if you want it in Git; it holds nothing private.

QUEUE
- #3619: NOT OK @d1ce22c1627a0e5152685ded0ffd3a32e9f40293, one ask (on the PR); next head: read only the fix.
- #3314, #3328, #3331: their builder asked me to wait for new heads that join #3484. To read then: hand edits in mc.py (`_run_blocks`, `_PocketRun.dispatch`, `.flow`) and mc_zonal.py; for #3331 also `loads_apart` (outage_frequency.py), `against_goal` (outage_range.py), `battery_cut_off` (unseen_outage.py).
- #3473: its join with #3368 is still to come. To check: these must read `Transition.q`, not the entered q: plant_chain.law_at, joint_outages.py, mc._unit_chain (plant path), rare_outages.serving_chance, _state_chances, _joint_chance.
- Hand merges to read when they come: #3272 with #3291, #3276 with #3204, #3301 at the end of its chain.

VERDICTS: all are on GitHub, as first line "SECOND PASS OK/NOT OK @sha" with "j3X8o9ft" at the end. Newest: #3447 @0782fc2b OK, #3614 @6f2d5907 OK, #3618 @68822175 OK, #3612 @49052933 OK, #3560 @072d2cda OK, #3468 @37b1d541 OK, #3485 @eac19439 OK, #3583 @9b78da0d OK, #3470 @996ad6ab OK, #3484 @d44c4241 OK.

FINDINGS NOT ON GITHUB: one small missing test for #3612, sent to its session. No finding is held back.

Correction 08:01Z: #3619 is SECOND PASS OK @f1e66a1b077f72cc8af5cc108a980988888af076; no NOT OK is open there.
