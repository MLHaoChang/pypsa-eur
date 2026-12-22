* Fix(pypsa-gui): After a study with no dispatch solve, the FMECA and the COPT screening count the units the study built, as the cost figures do. When the network has changed since the study, both name the units they leave out, with their size.

* Fix(pypsa-gui): The results workbook's FMEA sheet lists the same failure modes as the FMEA tab after a study, link outages included.
