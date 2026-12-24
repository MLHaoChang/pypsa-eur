<!-- SPDX-FileCopyrightText: Contributors to PyPSA-Eur <https://github.com/pypsa/pypsa-eur> -->
<!-- SPDX-License-Identifier: CC-BY-4.0 -->

Status: needs-triage

# The hub study picks the side with the most load without saying so

Without a critical bus, `archetypes.hub_boundary_copy` takes the side of a grid link with the largest load as the site. It does this whichever way the link is drawn, and the result doesn't say it. A site with a small load next to a large town is then studied as if the town were the site.

The reliability run and the planning loops now name the side they assumed, and say when the hub study takes the other one (E4-14, `eh_stages._link_sides`). The hub study itself stays silent.

To decide: should both use one rule, and should the hub study show the same note and buttons (`SiteAssumedNote`)?
