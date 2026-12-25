* Fix(pypsa-gui): After a run, a part that is switched off no longer shows the results of an earlier run. Projects solved before keep the old values until they are solved again.

* Fix(pypsa-gui): Results no longer count switched-off parts: demand, losses, curtailment, energy flows, fixed cost, investment, the levelised cost of hydrogen and ammonia, and the Compare view.

* Fix(pypsa-gui): The investment case no longer charges a switched-off plant: no investment, fixed cost or replacement, and its build year no longer sets the start date. The case names each plant it leaves out. Other switched-off parts beside the plants, such as a load, a second supply or a gas engine, no longer change the case either. After a run, the size of a switched-off part the run could have sized is 0. A stored case with a switched-off plant, or with another switched-off part beside the plants, reads out of date and asks to be run again.
