* Fix(pypsa-gui): A fault of a switched-off part, such as a missing size or cost, no longer stops the run. The run check names it in a note, so it can be corrected before the part is switched on. A missing bus still stops the run. With transmission losses, so does a line or transformer without a size.

* Fix(pypsa-gui): A power purchase agreement on a switched-off generator no longer stops the run.
