* Fix(pypsa-gui): A switched-off line or transformer in a loop no longer makes Run infeasible, or "optimal" with wrong flows and costs. PyPSA kept such branches in its Kirchhoff loops.

* Fix(pypsa-gui): The AC power flow no longer counts switched-off shunts and links, and a switched-off generator no longer holds its bus voltage or acts as the slack. An island whose generators are all off and that still has something to serve is refused by name, and the results show the slack bus the flow used.
