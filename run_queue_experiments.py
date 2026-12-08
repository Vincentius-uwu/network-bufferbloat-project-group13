"""
run_queue_experiments.py -- Experiments 1 and 2 (open-loop traffic, no TCP).

Experiment 1 (baseline and validation): Poisson traffic at three loads
(rho = 0.5, 0.9 and 1.2) while the buffer size K goes from 5 to 500 packets.
Packet sizes are exponential, so the simulated system is exactly an M/M/1/K
queue and every result can be compared with the formulas in theory.py.

Experiment 2 (bursty traffic): the SAME average load (rho = 0.8), but packets
arrive in bursts (ON/OFF source). During an ON period the source sends at twice
the link speed; during an OFF period it sends nothing. We compare plain Poisson
traffic with short, medium and long bursts, again for K from 5 to 500 packets.
Packet sizes are fixed at 1500 bytes here (more realistic).

Run:
    python run_queue_experiments.py           (full run, 10 seeds per point)
    python run_queue_experiments.py --quick   (fast check, 2 seeds, short runs)

Output files (in results/):
    exp1_poisson.csv          one row per (K, rho, seed), simulated values
    exp1_theory.csv           M/M/1/K theory on a fine grid of K (for smooth curves)
    exp2_bursty.csv           one row per (traffic type, K, seed)
    exp2_queue_trace_*.csv    queue length over time, one example run per traffic type
"""

import argparse
import csv
import os
import time

from simulator import Simulator, BottleneckLink, Packet, run_poisson, PoissonSource
from theory import mm1k

# Fixed link parameters (agreed by the group)
RATE_BPS = 10e6      # 10 Mbit/s bottleneck
PKT_SIZE = 1500      # bytes
PROP_DELAY = 0.010   # 10 ms one way, so base RTT is about 20 ms
MU = RATE_BPS / (PKT_SIZE * 8)   # link capacity in packets per second (~833)

BUFFER_SIZES = [5, 10, 20, 50, 100, 200, 500]
RESULTS_DIR = "results"

# Same column order as the other experiments, plus a few extra columns at the end
COLUMNS = ["experiment", "buffer_size", "load", "seed", "throughput_mbps", "utilization",
           "loss_rate", "mean_q_delay_ms", "p95_q_delay_ms", "mean_queue_pkts",
           "arrivals", "drops", "traffic", "mean_burst_ms"]


# ---------------------------------------------------------------------------
# ON/OFF source for Experiment 2
# ---------------------------------------------------------------------------
class OnOffSource:
    """Bursty traffic source.

    The source alternates between ON and OFF periods whose lengths are random
    (exponential). During ON it sends packets back to back at peak_rate_pps.
    During OFF it is silent. The OFF length is chosen so that the AVERAGE rate
    equals mean_rate_pps, which lets us compare it fairly with Poisson traffic
    of the same load.
    """

    def __init__(self, sim, link, mean_rate_pps, peak_rate_pps, mean_on_s,
                 pkt_size=PKT_SIZE, flow_id=0):
        if peak_rate_pps <= mean_rate_pps:
            raise ValueError("peak rate must be larger than mean rate")
        self.sim, self.link = sim, link
        self.peak_rate_pps = peak_rate_pps
        self.mean_on_s = mean_on_s
        # fraction of time ON = mean / peak, so mean OFF = mean ON x (peak/mean - 1)
        self.mean_off_s = mean_on_s * (peak_rate_pps / mean_rate_pps - 1)
        self.pkt_size, self.flow_id = pkt_size, flow_id
        self.seq = 0
        self.on_until = 0.0
        # start with a random OFF period so that runs with different seeds differ
        self.sim.schedule(self.sim.rng.expovariate(1 / self.mean_off_s), self._start_on)

    def _start_on(self):
        self.on_until = self.sim.now + self.sim.rng.expovariate(1 / self.mean_on_s)
        self._send()

    def _send(self):
        if self.sim.now >= self.on_until:
            # burst finished: go silent for a random OFF period
            self.sim.schedule(self.sim.rng.expovariate(1 / self.mean_off_s), self._start_on)
            return
        self.link.send(Packet(self.flow_id, self.seq, self.pkt_size, self.sim.now))
        self.seq += 1
        self.sim.schedule(1 / self.peak_rate_pps, self._send)


def run_bursty(traffic, mean_burst_ms, rho, buffer_size, seed, duration, warmup,
               keep_trace=False):
    """One run of Experiment 2. traffic is "poisson" or "onoff"."""
    sim = Simulator(seed=seed)
    link = BottleneckLink(sim, RATE_BPS, buffer_size, PROP_DELAY, record_queue=keep_trace)
    if traffic == "poisson":
        PoissonSource(sim, link, rate_pps=rho * MU, pkt_size=PKT_SIZE, size_dist="fixed")
    else:
        OnOffSource(sim, link, mean_rate_pps=rho * MU, peak_rate_pps=2 * MU,
                    mean_on_s=mean_burst_ms / 1000)
    sim.schedule(warmup, link.reset_stats)
    sim.run(until=warmup + duration)
    row = {"experiment": "exp2_bursty", "buffer_size": buffer_size, "load": rho,
           "seed": seed, "traffic": traffic, "mean_burst_ms": mean_burst_ms}
    row.update(link.summary())
    return row, link.queue_trace


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def write_csv(path, rows, columns):
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"  saved {path} ({len(rows)} rows)")


def write_trace(path, trace, t_start, t_end):
    """Save the queue length over a time window (only the changes are stored)."""
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["time_s", "queue_pkts"])
        for t, n in trace:
            if t_start <= t <= t_end:
                writer.writerow([round(t - t_start, 6), n])
    print(f"  saved {path}")


# ---------------------------------------------------------------------------
# Experiment 1
# ---------------------------------------------------------------------------
def experiment_1(seeds, duration, warmup):
    print("\nExperiment 1: Poisson traffic vs M/M/1/K theory")
    rows = []
    for rho in (0.5, 0.9, 1.2):
        for K in BUFFER_SIZES:
            for seed in seeds:
                row = run_poisson(rho, K, seed, rate_bps=RATE_BPS, pkt_size=PKT_SIZE,
                                  size_dist="exp", duration=duration, warmup=warmup,
                                  prop_delay=PROP_DELAY)
                row["traffic"] = "poisson_exp_sizes"
                row["mean_burst_ms"] = ""
                rows.append(row)
            print(f"  rho={rho} K={K} done")
    write_csv(os.path.join(RESULTS_DIR, "exp1_poisson.csv"), rows, COLUMNS)

    # Theory on every integer K from 1 to 500, so the plots get smooth curves
    theory_rows = []
    for rho in (0.5, 0.9, 1.2):
        for K in range(1, 501):
            th = mm1k(rho, K, MU)
            theory_rows.append({
                "load": rho, "buffer_size": K,
                "throughput_mbps": th["throughput_pps"] * PKT_SIZE * 8 / 1e6,
                "utilization": th["utilization"], "loss_rate": th["loss_rate"],
                "mean_q_delay_ms": th["mean_q_delay_ms"],
                "mean_queue_pkts": th["mean_queue_pkts"],
            })
    write_csv(os.path.join(RESULTS_DIR, "exp1_theory.csv"), theory_rows,
              ["load", "buffer_size", "throughput_mbps", "utilization", "loss_rate",
               "mean_q_delay_ms", "mean_queue_pkts"])


# ---------------------------------------------------------------------------
# Experiment 2
# ---------------------------------------------------------------------------
def experiment_2(seeds, duration, warmup):
    print("\nExperiment 2: same average load (rho = 0.8), Poisson vs bursty ON/OFF")
    rho = 0.8
    scenarios = [("poisson", 0), ("onoff", 10), ("onoff", 50), ("onoff", 200)]
    rows = []
    for traffic, burst_ms in scenarios:
        for K in BUFFER_SIZES:
            for seed in seeds:
                row, _ = run_bursty(traffic, burst_ms, rho, K, seed, duration, warmup)
                rows.append(row)
            print(f"  {traffic} (burst {burst_ms} ms) K={K} done")
    write_csv(os.path.join(RESULTS_DIR, "exp2_bursty.csv"), rows, COLUMNS)

    # One example queue trace per traffic type, with a large buffer (K = 500),
    # over 5 seconds, to show how the queue fills during bursts
    for traffic, burst_ms in scenarios:
        _, trace = run_bursty(traffic, burst_ms, rho, 500, seed=0,
                              duration=10.0, warmup=warmup, keep_trace=True)
        name = "poisson" if traffic == "poisson" else f"onoff_{burst_ms}ms"
        write_trace(os.path.join(RESULTS_DIR, f"exp2_queue_trace_{name}.csv"),
                    trace, warmup, warmup + 5.0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="fast check with fewer seeds")
    args = parser.parse_args()

    if args.quick:
        seeds, duration, warmup = range(2), 10.0, 2.0
    else:
        seeds, duration, warmup = range(10), 60.0, 5.0

    os.makedirs(RESULTS_DIR, exist_ok=True)
    start = time.time()
    experiment_1(seeds, duration, warmup)
    experiment_2(seeds, 2 * duration, warmup)   # longer runs: bursts need more time to average out
    print(f"\nAll done in {time.time() - start:.0f} s")
