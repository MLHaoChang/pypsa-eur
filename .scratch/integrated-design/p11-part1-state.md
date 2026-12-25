# Issue 16, part 1: where it stands (25 December 2026)

Paused to save usage; the coordinator says when to go on.

| Slice | PR | State |
|---|---|---|
| Reading, hourly plan | #3294, #3310 | approved, in batch 41 |
| Range | #3312 @c4ea464dd3 | waits for the owner's yes in GK A2's session, then GK A2's OK and the renewal by second pass (18) |
| Result | #3320 @821ed97c6b | approved; lands after #3312 |
| Units with a minimum load (ammonia) | #3422 @9be806d656 | both reviews asked, neither begun |
| Bought-in product | branch `claude/product-bought-in`, no PR | code, tests and release note done; all product tests pass |

## Next, on `claude/product-bought-in`

1. Mutants on the lines changed since #3422 in `product_system.py` and `product_reliability.py`, each against its own test file. Begun, no result.
2. The ammonia template, 2035, 40 years: what is lost for good, bought in and paid. Begun, no result. The design's price for 2035 is 143.46 EUR/MWh.
3. `prepush.sh` against #3422, then the tests that scan the code, with nothing else running: two of them have a limit of 10 s.
4. PR with base master, stacked on #3422. Reviews: GK A2, second pass.

It also holds GK A2's rule from #3294: heat, cooling and a bus with an unknown carrier have no make-up period until their delivery terms say so.
Not counted yet: a supplier with a limit for the year. It is left out and named.

## Then

Concentrator (several machines in a row, irregular shipments), hybrid plant (needs #3120), then part 2, the verdict. "Not decided", with the reason, when:

- a goal is missed and part of the loss is an amount that ran out while another product was made up;
- a goal rests on a range with `NOTE_SHARED`, or a common cause is not counted (`NOTE_NOT_SHARED`);
- a goal is missed by less than the held-back hours could bring; name those hours;
- a period has `not_decided`.

Part 2 also names the draws it needs and a missing capacity of the delivery connection, says wherever "reached" is said that the minimum load and ramps of generators are left out, and passes `diagram_names`.
