* Fix(pypsa-gui): The design-intent comparison's cost now holds the transformer. Once the sizing loop fixed the transformer at a library size, its annual cost left the compared cost: on the 24 h test campus the table showed 68,090,177 EUR/yr for a plan that costs 80,590,177, and a dearer transformer could look cheaper. Compare again if you picked a design from an older comparison; a control-settings sheet picked from one now reads out of date where the new cost can differ.

* Fix(pypsa-gui): A capex budget now counts the transformer the sizing loop fixed. A plan at 123 % of its budget read "converged" before.

* Fix(pypsa-gui): The sizing loop chooses only transformer sizes the link's own limits allow and never resizes an existing transformer; the comparison shows its rating and says so. The transformer column is filled whatever the link is called, and the loop's notes no longer show as a grid-code warning.
