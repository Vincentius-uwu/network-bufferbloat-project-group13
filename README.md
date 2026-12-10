# The Bufferbloat Problem — Router Buffer Size & Network Performance

**Course:** MESIIN475226 — Computer Networks (ESILV)  
**Topic:** Topic 6 — The Bufferbloat Problem  
**Group 13:** Vincent Taichi NGUYEN TINH, Dylan YOUSSOUF, Carol Maud Chiara MOUANGA COMLAN

---

## Overview

This repository contains the complete, reproducible Python discrete-event simulator, raw experimental datasets (830 Python simulation runs across 10 seeds per configuration + 21 independent `Qsim.exe` cross-check measurements), and statistical analysis pipeline for our investigation of **bufferbloat**:

> **Research Question:** *Does increasing a router's buffer size always improve network performance, and under what traffic conditions does it only increase queueing delay?*

All four progressive experiments share the same controlled bottleneck link:
- **Bottleneck link capacity ($C$):** `10 Mbit/s` ($\mu \approx 833.3\text{ packets/s}$)
- **Nominal packet size ($L$):** `1,500 bytes` (`1.2 ms` transmission time)
- **Propagation delay:** `10 ms` forward + `10 ms` return (`20 ms` propagation RTT; `21.2 ms` empty-queue base RTT)
- **Bandwidth-Delay Product (BDP):** $\approx 16.7\text{ packets}$
- **Buffer capacity ($K$):** System capacity including the packet in transmission, swept from `K = 5` to `K = 500` packets

---

## Repository Structure

```text
network-bufferbloat-project-group13/
├── README.md                    # Main project overview & full reproduction guide
├── README_CHIARA.md             # Detailed statistical analysis & methodology notes
├── README_QSIM.md               # Notes on the independent Qsim.exe cross-check
├── requirements_analysis.txt    # Dependencies for statistical analysis & figures
├── simulator.py                 # Discrete-event engine, Packet, BottleneckLink (DropTail), PoissonSource
├── theory.py                    # Analytical M/M/1/K queueing formulas
├── test_simulator.py            # Verification checks (M/M/1/K + closed-loop ACK round trip)
├── run_queue_experiments.py     # Experiments 1 (Poisson) & 2 (Bursty ON/OFF)
├── traffic.py                   # TCPSender (AIMD), InteractiveProbe (VoIP/Ping), RED & CoDel routers
├── run_tcp_experiments.py       # Experiments 3 (TCP AIMD) & 4 (Mixed Traffic & Mitigation)
├── plot_results.py              # Multi-seed aggregation (mean, SD, 95% CI), tables, and figures 01–09
├── validate_qsim.py             # Independent Qsim vs. Python vs. M/M/1/K validation (figure 10)
├── results/                     # Raw per-run CSVs, time-series traces, and exp1_qsim.csv
└── analysis/
    ├── figures/                 # 10 high-resolution PNG figures (01_poisson_validation.png .. 10_qsim_validation.png)
    └── tables/                  # 9 summary CSV tables (exp1–exp4b summaries, validation, qsim_comparison, seed_audit)
```

---

## Requirements

- **Python 3.10+**
- **Running the simulations (`test_simulator.py`, `run_queue_experiments.py`, `run_tcp_experiments.py`):** uses **only Python 3 standard library modules** (`heapq`, `random`, `csv`, `math`, `dataclasses`, `argparse`). No external installation is required.
- **Running statistical analysis, Qsim comparison, and plotting (`plot_results.py`, `validate_qsim.py`):**
  ```bash
  python -m pip install -r requirements_analysis.txt
  ```
  (`numpy`, `pandas`, `scipy`, `matplotlib`)

---

## Reproducing All Results and Figures

Run the following five commands from the repository root:

```bash
# 1. Verify the discrete-event simulator against M/M/1/K theory & closed-loop ACKs (~5 seconds)
python test_simulator.py

# 2. Run Experiments 1 (Poisson / M/M/1/K) & 2 (Bursty ON/OFF), 10 seeds each (~2 minutes)
#    (Add --quick for a fast 2-seed sanity check)
python run_queue_experiments.py

# 3. Run Experiments 3 (TCP AIMD 1 & 4 flows) & 4 (VoIP/Ping + DropTail/BDP/RED/CoDel), 10 seeds (~3-5 minutes)
python run_tcp_experiments.py

# 4. Regenerate all statistical tables and figures 01–09 in analysis/
python plot_results.py

# 5. Regenerate the independent Qsim cross-check table and figure 10 in analysis/
python validate_qsim.py
```

All Python simulations use fixed random seeds (`0..9`), reproducing identical CSV outputs and figures. See [README_CHIARA.md](README_CHIARA.md) for statistical conventions and [README_QSIM.md](README_QSIM.md) for `Qsim.exe` measurement details (note: `Qsim.exe` itself is intentionally excluded from the repository).

---

## Summary of Main Findings (10 Seeds per Configuration)

| Experiment | Setup | Key Quantitative Result |
| :--- | :--- | :--- |
| **Exp 1 — Poisson ($M/M/1/K$) & Qsim** | $\rho \in \{0.5, 0.9, 1.2\}$, $K \in [5, 500]$ | Python matches $M/M/1/K$ theory within `0.005–0.26 ms` MAE (independently cross-checked with `Qsim.exe`). Under overload ($\rho = 1.2$), throughput plateaus at `10.00 Mbit/s` while mean queueing delay grows from `2.8 ms` (`K=5`) to `592.0 ms` (`K=500`). |
| **Exp 2 — Bursty ON/OFF** | $\rho = 0.8$, bursts `10 / 50 / 200 ms` | For `200 ms` bursts, increasing `K` from `5` to `500` lowers packet loss from `48.8%` to `8.6%`, but raises mean queueing delay from `4.6 ms` to `284.7 ms` (p95 `598.5 ms`), vs. `2.4 ms` for smooth Poisson traffic. |
| **Exp 3 — TCP AIMD** | 1 & 4 flows, $K \in [5, 500]$ | One flow reaches `10.00 Mbit/s` (`100%` utilization) at the BDP (`K = 17`, `10.7 ms` delay). Increasing `K` to `500` yields **0 extra throughput** while multiplying mean delay **42.5×** (`453.2 ms`, p95 `586.0 ms`). Four flows saturate by `K = 10` ($\text{BDP}/\sqrt{N}$), reaching `544.9 ms` delay and `0.938` fairness at `K = 500`. |
| **Exp 4 — VoIP/Ping & Mitigations** | 2 TCP flows + `100 B / 20 ms` probe | Oversized `DropTail (K=500)` hits `501.0 ms` mean ping (p95 `579.7 ms`). `DropTail BDP (K=20)` cuts ping to `34.8 ms` (`÷14`) but incurs `5.31%` probe loss. `RED (K=500)` achieves `33.6 ms` (`0.96%` probe loss), and `CoDel (K=500)` achieves the lowest latency (`29.8 ms`, p95 `34.2 ms`, `-94.1%`) with `10.00 Mbit/s` throughput and `0.94%` probe loss. |

---

## Team Contributions

- **Dylan YOUSSOUF(Member 1):** Core discrete-event simulator (`simulator.py`), $M/M/1/K$ analytical model (`theory.py`), verification checks (`test_simulator.py`), Experiments 1 & 2 (`run_queue_experiments.py`), Report Sections 3–4.
- **Vincent Taichi NGUYEN TINH(Member 2):** Closed-loop TCP AIMD sender, interactive VoIP/Ping probe, RED & CoDel AQM routers (`traffic.py`), Experiments 3 & 4 (`run_tcp_experiments.py`), main `README.md`, Report Sections 1–2.
- **Carol Maud Chiara MOUANGA COMLAN (Member 3):** Reproducible statistical aggregation and visualization pipeline (`plot_results.py`, `analysis/`), independent `Qsim.exe` validation (`validate_qsim.py`), Report Sections 5–7.
