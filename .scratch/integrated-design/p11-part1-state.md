# Issue 16, part 1: where it stands (29 December 2026)

| Slice | PR | State |
|---|---|---|
| Reading, hourly plan | #3294, #3310 | in master |
| Range | #3312 @c4ea464dd3 | both reviews done, with the merge lead |
| Result | #3320 @821ed97c6b | both reviews done, lands after #3312 |
| Units with a minimum load (ammonia) | #3422 @9be806d656 | both reviews done; needs one merge of master after batch 55, with the new solve calls in the `SOLVES` list of `tests/test_energization_extendable.py` |
| Bought-in product | #3500 @b439c853e9 | reviews asked; lands after #3422 |
| Concentrator | none | plan for a fresh builder: `p11-part1-concentrator.md` |
| Hybrid plant | none | needs #3120 |

Not counted yet: a supplier with a limit for the year. It is left out and named.

## Part 2, the verdict

"Not decided", with the reason, when:

- a goal is missed and part of the loss is an amount that ran out while another product was made up;
- a goal rests on a range with `NOTE_SHARED`, or a common cause is not counted (`NOTE_NOT_SHARED`);
- a goal is missed by less than the held-back hours could bring; name those hours;
- a period has `not_decided`.

Part 2 also

- names the draws it needs and a missing capacity of the delivery connection;
- says wherever "reached" is said that the minimum load and ramps of generators are left out;
- tells the user that a unit is kept running wherever it can be, even where a stop would lose less: 2.126 % against 2.014 % lost in the ammonia template (GK A2);
- passes `diagram_names`.
