* Fix(GridSpine): The investment and the equipment schedule of the campus grid study now count switchgear bays by one rule: one bay for each transformer, cable, unit, compensation bank and harmonic filter branch at a bus, and one for the grid connection. The runs of a parallel cable share a bay. The schedule left out the bay of the grid connection before, one 110 kV bay of 343,600 EUR in most templates.

* Feat(GridSpine): The library gives each switchgear bay a rated current (1250 A up to 36 kV, assumed; 3150 A at 110 and 132 kV). A feeder with a higher design current gets more bays. The design current is the largest load-flow current with the design margin; a load counts at least with its peak, and a unit with its rated current and without the margin. A capacitor bank and a harmonic filter branch count with 1.43 times their rated current (assumed), because voltage, harmonics and the capacitance tolerance raise it. In the two data centre templates the 11 kV IT board gets six bays more in the investment, for the IT load, the transformers and the UPS battery, and in the staged one the grid transformer gets one more at 33 kV: 241,800 and 310,800 EUR. A library without that value, and a load flow without a solution, say "bay current not checked". A note names a unit whose current at the lowest allowed voltage is above its bays.

* Fix(GridSpine): When the grid operator pays the bay of the grid connection, only that bay is left out. The site's own bays at the same bus are now bought and priced; before, they were missing.

* Fix(pypsa-gui): A campus study from before this rule reads out of date. Run it again to see the new count.

* Feat(pypsa-gui): "Rated current per switchgear bay (A)" is an input field, one for each voltage level: in Expert above the equipment library, in Guided under the grid checks. A new value is kept in the project's library as "Your value", and earlier results read out of date. The page says when the price per bay is still the library's. The equipment schedule lists the rated current with its source, and says "Bays not priced at 220 kV" where the library has no switchgear.

* Feat(pypsa-gui): The assistant can read and set the rated current per switchgear bay for one voltage level. A card shows the old and the new value first, and says that the price per bay stays as it is.

* Fix(pypsa-gui): The assumptions under the equipment schedule show where each value comes from. Before, every one read "Assumed", also a computed or a typed one.
