# 08: The sizing leaves out contingency and construction timing

Status: ready-for-agent (after the owner has read rule A, and after issues 05 and 02)

The finance step adds a contingency and pays part of the first purchase before the start; the sizing does neither. At 17.5 MW this is 0.50 and 0.27 million EUR of the hybrid plant's battery (`table/wear.md`).

Rule A (coordinator, critic agreed with conditions):

1. Mirror the finance step exactly. Contingency on initial and staged purchases only, not on replacements, fixed upkeep or existing assets. Phasing on the first stage only; later stages use `stage_capex_lead_years`.
2. The higher yearly cost must not inflate the replacements.
3. Never write it into the stored asset costs, or the finance step adds it twice.
4. No finance case, or several: a named, editable default, or the words "not included".
5. A changed value makes the sizing out of date.
6. Every solve path alike; before and after for the nine examples.
