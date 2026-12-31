E4-09, batteries that fail: plan for your review (nothing built yet; no merge before the owner has read the night rule at 02:00Z). It starts after #3136 and the grid connection PR.

ENGINE (`mc.py`, `mc_zonal.py`)
1. `StorageSpec` gets `mttr_hours`, from the same `resolve_outage_params` row as `q`. `block_store_arrays` loses `_avail`: full power and energy.
2. Each store is one two-state chain with the units' own code (`transition_probs`, step lengths, start of each period in the long-run state). While it is out: no charge, no discharge, its energy stays.
3. Streams: `rng.spawn(len(storage))` as the LAST spawn, after the units' and the common causes', from the same area generator. One child per store by its position in the full list. So existing unit paths stay bit for bit; `exclude_storage` (capacity credit) draws and discards; a store not built in a period, or with q = 0, still has its position. A store with q = 0 or without data gives today's result bit for bit.
4. Pocket stores (UPS): the same path, whether the pocket is connected or cut off; one path per store, never two.
5. A usable rate above 0 without a positive finite repair time refuses, naming the stores, next to the existing rate refusal. No outage data stays as today: never fails, with the existing warning.

RARE-OUTAGE RULE (#3136)
6. A store with a low rate can itself be too rare for the runs, so stores with q > 0 join the list, with the chance from `first_outage_chances`. The default (2 %, 24 h) is about 7.4 outages a year.
7. QUESTION: the shared all-forced run rests on `_stores_alike`: one more outage never shortens a shortfall. With stores that fail one by one, alike stores can hold different energy, so I don't trust that any more. My proposal: allow that run only with no store, or with one; otherwise each outage alone with the later lines on top, as today for unlike stores. Do you agree, or do you see a proof for several?

DATA
8. 2 % and 24 h are in the library as "utility-scale BESS availability surveys (sparse public data)", with no publication named. I look for a source for each; what I don't find is marked assumed. I change no value without your OK.

TEXT
9. The Monte Carlo's text says that a battery fails as a whole (assumed). The reserve margin's says that it still counts the battery at (1 − rate). Exact words to UX. I file the issue for a block count (containers).

OLDER STUDIES
10. The next `ENGINE_REVISION`. Marked: a study whose network has a store with a rate above 0; unreadable = marked.

TESTS FIRST
11. The finding's table (10, 10.3 and 20 MW: 43.8 h by hand) inside the 95 % range; energy held through an outage; bit-for-bit digests without failing stores; unit paths unchanged with them; the capacity credit's common draws; the refusal; one area against two areas; a UPS out while its pocket is cut off; steps other than one hour.
12. Before and after for all nine templates: verdict, range, capacity credit.

NOT IN IT: partial outages of a battery, common causes that include a battery, planned maintenance.

ALSO, for #3136: #3126 already uses `ENGINE_REVISION` 3 for its battery rule, and I built 3 for "older passes are marked". Proposal: whoever lands second takes 4, and each rule keeps its own condition. Question 1 from my last message (mark older passes: yes or no) is still open and holds up my push.
