* Feat(pypsa-gui): The price per switchgear bay is an input field beside the rated current, one for each short-circuit rating the equipment library has at a voltage level: in Expert above the equipment library, in Guided under the grid checks. A new price is kept in the project's library as "Your value", the next run counts with it, and earlier results read out of date. Prices are in the library's own currency, from 1,000 to 10,000,000, and may be typed with commas, such as 60,000. When only the rated current was changed, the page names the prices that are still the library's, and one click keeps them as yours.

* Feat(pypsa-gui): The equipment schedule and its Excel file list the price per switchgear bay with its source under the assumptions.

* Feat(pypsa-gui): The assistant can set the price per switchgear bay, too. A card shows the old and the new price first.
