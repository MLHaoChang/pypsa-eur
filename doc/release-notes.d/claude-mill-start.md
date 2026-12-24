* Fix(gridspine, pypsa-gui): The concentrator template's 6 MW mill motors start on a variable-speed drive instead of direct on line, chosen for the weak grid connection from cited mill-drive literature (one manufacturer). The estimated voltage change per start goes from 29.6 % to 1.6 % against an assumed limit of 3 %, on an assumed fault level of 150 MVA. The template's motor start and restart gates read "not evaluated" instead of "fail", because the crusher and flotation have no motor data.

* Feat(gridspine, pypsa-gui): A motor start above the voltage-change limit names its remedy: the estimated change for direct on line, soft starter and variable-speed drive, and the assumed data behind the result.

* Fix(pypsa-gui): The run monitor shows a check that could not be judged as "not evaluated" instead of "fail". For the motor start it also names the units with no motor data and the starts that were calculated.
