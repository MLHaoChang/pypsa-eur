* Fix(pypsa-gui): A switched-off line or transformer in a loop no longer makes Run infeasible, or "optimal" with wrong flows and costs. PyPSA kept such branches in its Kirchhoff loops. A switched-off generator no longer takes the slack role from the user's own.

* Fix(pypsa-gui): The AC power flow no longer counts switched-off shunts and links, and a switched-off generator no longer holds its bus voltage or acts as the slack. An island whose generators are all off is refused by name when something on it would need them, and the results show the slack bus the flow used.
