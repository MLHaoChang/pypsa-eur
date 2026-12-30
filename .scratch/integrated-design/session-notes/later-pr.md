
# Small points for a later PR (after #3365, #3384, #3397, #3495; 30 Dec)
- UX: `normal_operation.plain_reason` gives two reasons that open with "Island requirements: ..." (through `guided_refusal`), while the page says "settings for running without the grid". One name for both.
- GK app: `plain_reason` writes a shortfall from 1000 on with an exponent (`:.3g`); use `words._plain`.
- The two sentences on the storage's start (UX on #3450) come from #3450's builder, in the same batch as #3450.

# After #3564 (merged 30 Dec); the first two points above are done in it
- UX: `candidates.py`, several names: "“a” and “b” convert power behind it", not "converts".
- Second pass: two more "import Link ..." sentences in `services/adequacy/link_supply.py`.
- Security: a project where none of the four own values can be read counts as busy, so it is read about 50 times in the second (`inputs.was_busy`).
