# Reliability loop, goal 2 h a year, at most 3 solves, 500 draws, seed 0
Before = master 05ac647b, after = this branch at 981d0011. Hours are over the example's horizon (1 or 18 years); each bracket: cap, mean hours, upper end of the interval.

```text
eh_microgrid before met goal 2.0 [(100.0, 0, 0.0)] None
eh_microgrid after met goal 2.0 [(100.0, 0, 0.0)] None
eh_datacenter before not_confident goal 2.0 [(100.0, 1.25, 3.7), (0.01, 1.25, 3.7)] None
eh_datacenter after not_confident goal 2.0 [(100.0, 1.25, 3.7), (0.01, 1.25, 3.7)] None
eh_h2_hub before met goal 2.0 [(100.0, 1.46, 2.8)] None
eh_h2_hub after met goal 2.0 [(100.0, 1.25, 2.5)] None
eh_ipp_hybrid before 422 {"detail":"Value of Lost Load (VOLL): must be above 0 to run the reliability-targeted planning loop. Set it in Solver settings."}
eh_ipp_hybrid after 422 {"detail":"Value of Lost Load (VOLL): must be above 0 to run the reliability-targeted planning loop. Set it in Solver settings."}
eh_microgrid_staged before met goal 36.0 [(100.0, 0, 0.0)] None
eh_microgrid_staged after met goal 36.0 [(100.0, 0, 0.0)] None
eh_datacenter_staged before met goal 36.0 [(100.0, 2.09, 6.2)] None
eh_datacenter_staged after met goal 36.0 [(100.0, 2.09, 6.2)] None
eh_h2_hub_staged before unreachable goal 36.0 [(100.0, 36.19, 57.3), (0.01, 36.19, 57.3)] None
eh_h2_hub_staged after not_confident goal 36.0 [(100.0, 32.02, 51.8), (0.01, 32.02, 51.8)] None
eh_ammonia_staged before met goal 36.0 [(100.0, 6.67, 11.9)] None
eh_ammonia_staged after met goal 36.0 [(100.0, 6.67, 11.9)] None
eh_concentrator_staged before met goal 36.0 [(100.0, 21.94, 28.7)] None
eh_concentrator_staged after met goal 36.0 [(100.0, 21.94, 28.7)] None
```
