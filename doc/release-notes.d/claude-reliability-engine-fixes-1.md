* Fix(pypsa-gui): The Monte Carlo reliability calculation counted an hour as short where the running units exactly covered the load, because it added capacities in 32 bit. It now adds them in 64 bit. Expected shortfalls can fall, most on plans whose sizes a solve chose.

* Fix(pypsa-gui): On a network with time steps that are not one hour, the Monte Carlo let batteries charge and discharge for one hour per step and counted repair times in steps. Both now follow the real step length, and within a step only the time without supply counts as lost load. The results name the step length. A stop now also takes effect inside a batch of draws, and the stopped batch is dropped. Results on hourly steps change only through the fix above.

* Feat(pypsa-gui): An energy hub study from before these corrections is marked out of date with its cause, an app update, unless its network shows that its figures cannot have changed. Run the study again to refresh it.
