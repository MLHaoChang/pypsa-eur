* Feat(pypsa-gui): The grid study's investment table has a row for every cable and every switchgear board it does not cost, with the reason: nothing to buy because the loading or the stated rating is enough, no price in the equipment library at that voltage, or a bay the grid operator pays. Their cost is empty, never €0. The study page, the results workbook, the investment case with its Excel file, the report and the assistant say how many items the costs leave out. No cost changes. A result from before this says that it did not record them; run the study again to see them.

* Fix(pypsa-gui): An existing cable without a library entry was left out of the investment table without a word, and so was compensation the campus file lists without one. The cable has a row now that says its replacement has no price. The compensation has one that says the file does not tell whether it exists, and so have an earthing transformer and a series capacitor, which the equipment library does not hold. Existing equipment without a price shows an empty cost instead of €0, and so does a need that nothing in the library meets. The count includes both.

* Fix(pypsa-gui): When the investment case cannot read a grid study's purchases, the study page still opens, says why, and the study can be run again.

* Feat(pypsa-gui): Where a board's bays are explained, the table names an earthing transformer at that board that has no bay in the count.

* Fix(pypsa-gui): A unit of the campus with the name "grid connection" was taken for the grid's own switchgear bay. Each has its own bay now.
