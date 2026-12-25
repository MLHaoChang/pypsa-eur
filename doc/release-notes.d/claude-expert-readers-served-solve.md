* Fix(pypsa-gui): After a study with no dispatch solve, the FMECA and the COPT screening count the units the study built, as the cost figures do. When the network has changed since the study, both name the units they leave out, with their size. After a project is reopened, when the study's own solve is no longer loaded, they say that units the study sized may be missing.

* Fix(pypsa-gui): The results workbook's FMEA sheet lists the same failure modes as the FMEA tab after a study, link outages included.

* Fix(pypsa-gui): The report's reliability chapters say when their figures come from the study's solve and name the units left out. A maintenance window on a unit with no size is refused with the real reason.

* Fix(pypsa-gui): A contingency sweep run after a study with no dispatch solve measures the study's own solve, with the units it built. Rows of a sweep that measured another solve are left out of the failure modes, with a sentence that says so.

* Fix(pypsa-gui): In Expert, the failure-mode table on Stress & FMEA no longer shrinks to nothing when the page is longer than the window.

* Fix(pypsa-gui): A Monte Carlo run after a study with no dispatch solve samples the units the study built, and the capacity-credit list offers them. When the last run was made on another solve than the COPT screening shows, the Monte Carlo panel, the report and the assistant say so.
