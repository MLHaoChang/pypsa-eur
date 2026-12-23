* Fix(gridspine): The campus study's load flow, transformer, cable, voltage and compensation checks now judge every hour of the run. Before, they judged the hours ranked by MW, so a transformer, a cable or a capacitor could be sized without its worst hour, and a voltage outside its band could read as a pass. The study takes longer: about one more minute for a week of hours, and minutes for a year. The run shows the hours done and can be stopped between two hours.

* Feat(pypsa-gui): Each check of the PCC compliance table says in how many hours it fails and how many it judged. An hour without a load-flow solution is counted beside them and never reads as a pass. A step that still judges chosen hours only (the investment's re-check, the N-1 screen, the droop and the island checks) says so. The investment now also solves the worst hours the sizing found.

* Feat(pypsa-gui): A campus study from before this change reads as out of date, because it judged the chosen hours only. Run it again.
