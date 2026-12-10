# Member 3 — Statistical analysis and visualization

Copy `plot_results.py`, `requirements_analysis.txt` and this README into the existing repository root (next to `simulator.py`). The original simulation code and CSV inputs are unchanged.

```bash
python -m pip install -r requirements_analysis.txt
python plot_results.py
```

Optional: `python plot_results.py --results results --output analysis`.
The script creates nine PNG figures and eight CSV tables in `analysis/`. The supplied outputs were generated from the uploaded repository snapshot (699a9a40aff54ae7b89ef25640d06cf4ff1ff995).

## Statistical method
Each unique configuration is grouped independently. Duplicate configuration/seed rows, missing/nonfinite metrics and invalid negative values are rejected. The script calculates arithmetic means, sample SD (ddof=1), and approximate two-sided 95% Student-t intervals across runs. The intervals assume independent runs and are descriptive for these simulations; TCP seeds mainly vary start times. Error bars in plots represent one SD, not confidence intervals. The mean of per-run p95 values is not the pooled packet-level p95. Rates in CSV files remain fractions; plotted rates are percentages. Trace figures represent illustrative seed 0 only. K and the occupancy metric include the packet being served. The throughput metric is aggregate link throughput, not TCP application goodput. Qsim validation is not included because no Qsim outputs were supplied.

## Main observations
- Exp 1: the mean absolute simulation/theory delay error across the seven K values is 0.00485, 0.16545 and 0.25842 ms for rho=0.5, 0.9 and 1.2 respectively. Under overload, increasing K from 5 to 500 raises throughput from 8.988 to 10 Mbps and mean queueing delay from 2.825 to 591.993 ms. Throughput plateaus, not strictly constant across every K.
- Exp 2: for 200 ms bursts, K=5 to 500 reduces loss from 48.80% to 8.59% but increases mean waiting from 4.59 to 284.69 ms. Poisson traffic at K=500 has mean waiting 2.43 ms. The nominal offered load is 0.8; actual realized loads can differ because of the finite ON/OFF runs and scheduling.
- Exp 3: one TCP flow, K=17 to 500: mean waiting 10.6721 to 453.2222 ms with aggregate throughput approximately 10 Mbps. For a chosen threshold of 95% of the 10 Mbps link capacity, the smallest tested K is 10 for one flow and 5 for four flows; these are not universal optima and do not constrain loss. K=17 is the first tested one-flow point at approximately full capacity.
- Exp 4b: mean run-level probe p95 RTT drops from 579.6687 ms (oversized DropTail) to 34.1887 ms (simplified CoDel), approximately 94.1%, with aggregate throughput near 10 Mbps. Also compare loss before recommending a policy. Measurement durations differ (180 s oversized DropTail, 60 s others), and the AQM implementations are simplified.

## Integration
The output files are reproducible; regenerate them after any updated simulation CSVs. The trade-off plot uses mean queueing delay and throughput; the 95% threshold is an analyst-defined criterion, not a requirement from the instructor. No raw packet-level samples are available to compute a pooled p95.
