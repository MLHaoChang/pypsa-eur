* Feat(pypsa-gui): The properties panel marks a rating that the app assumed because the imported file states no limit (PSS/E, DGS, MATPOWER), until the user types one. The message after a MATPOWER import names up to five of these branches.

* Fix(pypsa-gui): An assumed rating of a transformer can no longer be set to 0. The impedance is stated on the rating, so a 0 in between lost it.
