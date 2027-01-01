Grid-code editions can now be compared as pure library evidence, without changing
stored profiles. Comparison preserves missing values, assumptions, clauses, file
pages, edition labels and unconfirmed extraction states. Voltage bands use their
nominal-voltage intervals; curve points use time and harmonics use order. Percent
and per-unit voltage bands normalize for comparison. Only unambiguous voltage
withstand widening and harmonic reductions receive a tighter/looser direction.
Split nominal-voltage bands appear as removed and added intervals for review.

Deterministic page extraction proposes clause-bearing frequency/time,
voltage/time, power-factor and distortion lines as `to_check`; unsupported lines
remain in `left_out`. Draft edition text remains draft. These are review
candidates and library comparisons, never project compliance decisions.

Validation: focused regression coverage includes all four shipped profiles
against themselves and each other, immutability, zero versus absence, reordered
bands, split bands, curve insertion, percent/pu equivalence, harmonic tightening,
assumptions, missing clauses, file provenance and adversarial document text.
