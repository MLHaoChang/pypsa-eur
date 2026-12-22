* Fix(gridspine): A torsional band no longer reads as judged when a series-resonance row says neither where the resonance is nor that there is none. It now reads "resonance not read".

* Fix(pypsa-gui): The sizing comparison takes the smoothing floors and the torsional rows from one read of the smoothing run, and the load card judges and describes one run. The shaping setting accepts only true or false, and the API names a stored setting that is not valid, with its value, when it refuses to generate the load profile.
