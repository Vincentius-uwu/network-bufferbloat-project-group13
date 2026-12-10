# Qsim independent cross-check

Actual terminal measurements: 21 configurations, one 60-second run each; three initial K=20 pilot runs stored separately, excluded from comparison. No controlled seed or warm-up exposed in the course command syntax. Some outputs repeat across capacities; independence is not established. Python reference uses ten seeds per configuration and a five-second warm-up. No Qsim error bars or confidence intervals are claimed for the single-run sweep.

Command: `Qsim.exe <lambda> p 10000000 12000 p <K> 60`. The course describes p as Poisson; the M/M/1/K reference assumes exponential interarrival and service times. Qsim queue length convention is not formally documented; matching the same K is supported by small-buffer loss observations but remains an assumption. Total delay is converted to estimated queueing delay by subtracting nominal mean service time 1.2 ms. Throughput proxy is utilization × 10 Mbps, not independently measured goodput. Qsim outputs are rounded. Large-buffer overload runs may exhibit startup bias. 

Copy these files into repository root, then run `python validate_qsim.py` (pandas and matplotlib). Outputs: `analysis/tables/qsim_comparison.csv` and `analysis/figures/10_qsim_validation.png`. Pilot measurements are preserved in `results/exp1_qsim_pilot.csv`. Do not commit the executable.
