* Fix(gridspine): the minimum fault current counts each cable at the temperature the fault itself leaves it at, not at a fixed 80 °C. A cable starts at 90 °C and is heated by the current it carries for as long as the fault lasts, up to 250 °C. A relay is judged with its own operating time and the breaker's; one that does not see the fault does not clear it, so its cable counts at 250 °C. Grid strength and the other figures of normal operation take the cables at 90 °C. The results show both minima. A stored campus study with an island check from before this reads as out of date; one without an island check keeps its earlier minimum until it is run again.

* Fix(gridspine): one voltage factor for every fault calculation. A bus of exactly 1 kV counts as low voltage everywhere. The ledger says that the edition of IEC 60909 behind the factors is not verified.

* Fix(gridspine): where the island's short-circuit strength cannot be calculated, the check says so instead of passing over it.
