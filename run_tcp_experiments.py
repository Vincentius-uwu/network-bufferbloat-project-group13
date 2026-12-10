"""
run_tcp_experiments.py (Experiments 3 & 4)

Runs all closed-loop TCP AIMD, mixed-traffic (VoIP/Ping), and mitigation
(BDP sizing vs. RED vs. CoDel) experiments using Dylan's `simulator.py` and
exports clean CSV files into `results/` for Chiara's plotting & analysis.

How to run:
    python run_tcp_experiments.py

Outputs written to `results/`:
  1. exp3_tcp_buffer_sweep.csv      : Buffer size K sweep for 1 and 4 TCP flows (multi-seed)
  2. exp3_timeseries.csv            : Queue occupancy & cwnd over time (K=17 vs K=200)
  3. exp4_mixed_traffic_sweep.csv   : TCP + Interactive VoIP/Ping across buffer sizes K
  4. exp4_mitigation_comparison.csv : Oversized DropTail vs BDP DropTail vs RED vs CoDel
  5. exp4_mitigation_timeseries.csv : Queue & Ping RTT over time across the 4 strategies
"""

import csv
import os

from simulator import Simulator, BottleneckLink
from traffic import (
    TCPSender,
    InteractiveProbe,
    REDBottleneckLink,
    CoDelBottleneckLink,
    jain_fairness,
)

# Fixed link parameters (identical to Dylan's test_simulator.py for consistency)
RATE_BPS = 10e6        # 10 Mbit/s bottleneck link
PKT_BYTES = 1500       # 1500-byte TCP data packets
PROP_DELAY = 0.010     # 10 ms forward + 10 ms return -> ~20 ms base RTT (BDP ~ 16.7 pkts)

BUFFER_SIZES = [5, 10, 17, 25, 40, 75, 125, 200, 350, 500]
RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")


def estimate_duration(buffer_size, min_duration=45.0):
    """Choose a measurement duration long enough to span multiple TCP sawtooth cycles.

    At 10 Mbps (833.3 pkt/s), one TCP sawtooth cycle for buffer K takes roughly
    (3/8) * (BDP + K)^2 / 833.3 seconds. Scaling duration with K prevents
    truncation bias at large buffer sizes.
    """
    w_max = 16.7 + buffer_size
    cycle_s = 0.375 * (w_max ** 2) / 833.33
    return max(min_duration, min(260.0, 2.5 * cycle_s))


def save_csv(filename, rows):
    os.makedirs(RESULTS_DIR, exist_ok=True)
    path = os.path.join(RESULTS_DIR, filename)
    if not rows:
        return path
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return path


def make_link(sim, policy, buffer_size, record_queue=False):
    if policy == "droptail":
        return BottleneckLink(
            sim, RATE_BPS, buffer_size, PROP_DELAY, record_queue=record_queue
        )
    if policy == "red":
        return REDBottleneckLink(
            sim, RATE_BPS, buffer_size, PROP_DELAY,
            min_th=10.0, max_th=30.0, max_p=0.10, w_q=0.02,
            record_queue=record_queue,
        )
    if policy == "codel":
        return CoDelBottleneckLink(
            sim, RATE_BPS, buffer_size, PROP_DELAY,
            target=0.005, interval=0.100,
            record_queue=record_queue,
        )
    raise ValueError(f"Unknown policy: {policy}")


# Exp 3: TCP AIMD Buffer Size Sweep (1 flow & 4 flows)

def run_tcp_trial(buffer_size, n_flows, seed, policy="droptail",
                  with_probe=False, warmup=8.0, duration=None,
                  record_traces=False):
    if duration is None:
        duration = estimate_duration(buffer_size)

    sim = Simulator(seed=seed)
    link = make_link(sim, policy, buffer_size, record_queue=record_traces)

    # Stagger flow start times slightly using sim.rng for realistic multi-seed variance
    senders = []
    for i in range(n_flows):
        start_t = sim.rng.uniform(0.0, 0.04) if (seed > 0 or n_flows > 1) else 0.0
        senders.append(
            TCPSender(
                sim,
                link,
                flow_id=i + 1,
                pkt_size=PKT_BYTES,
                start_time=start_t,
                record_cwnd=(record_traces and i == 0),
            )
        )

    probe = None
    if with_probe:
        probe = InteractiveProbe(
            sim,
            link,
            flow_id=99,
            interval=0.020,
            pkt_size=100,
            start_time=sim.rng.uniform(0.0, 0.020),
            record_trace=record_traces,
        )

    def reset_all():
        link.reset_stats()
        for s in senders:
            s.reset_stats()
        if probe is not None:
            probe.reset_stats()

    sim.schedule(warmup, reset_all)
    sim.run(until=warmup + duration)

    link_s = link.summary()
    sender_summaries = [s.summary() for s in senders]
    flow_tputs = [s["flow_throughput_mbps"] for s in sender_summaries]
    all_rtts = sorted(r * 1000.0 for s in senders for r in s.rtts)
    p95_rtt = all_rtts[min(len(all_rtts) - 1, int(0.95 * len(all_rtts)))] if all_rtts else 0.0
    mean_rtt = (sum(all_rtts) / len(all_rtts)) if all_rtts else 0.0

    row = {
        "policy": policy,
        "n_flows": n_flows,
        "buffer_size": buffer_size,
        "bdp_pkts": round(link.bdp_packets(PKT_BYTES), 2),
        "seed": seed,
        "duration_s": round(duration, 1),
        "throughput_mbps": round(link_s["throughput_mbps"], 4),
        "utilization": round(link_s["utilization"], 4),
        "loss_rate": round(link_s["loss_rate"], 6),
        "mean_q_delay_ms": round(link_s["mean_q_delay_ms"], 3),
        "p95_q_delay_ms": round(link_s["p95_q_delay_ms"], 3),
        "mean_queue_pkts": round(link_s["mean_queue_pkts"], 3),
        "mean_rtt_ms": round(mean_rtt, 3),
        "p95_rtt_ms": round(p95_rtt, 3),
        "jain_fairness": round(jain_fairness(flow_tputs), 4),
        "arrivals": link_s["arrivals"],
        "drops": link_s["drops"],
    }

    if probe is not None:
        ps = probe.summary()
        row.update({
            "probe_mean_rtt_ms": round(ps["probe_mean_rtt_ms"], 3),
            "probe_p95_rtt_ms": round(ps["probe_p95_rtt_ms"], 3),
            "probe_max_rtt_ms": round(ps["probe_max_rtt_ms"], 3),
            "probe_mean_q_delay_ms": round(ps["probe_mean_q_delay_ms"], 3),
            "probe_p95_q_delay_ms": round(ps["probe_p95_q_delay_ms"], 3),
            "probe_loss_rate": round(ps["probe_loss_rate"], 6),
        })

    return row, link, senders, probe


def sample_timeseries(trace, t_start, t_end, step=0.05):
    """Downsample a step-function trace [(t, val), ...] onto a regular grid."""
    out = []
    idx = 0
    val = trace[0][1] if trace else 0.0
    t = t_start
    while t <= t_end + 1e-9:
        while idx < len(trace) and trace[idx][0] <= t:
            val = trace[idx][1]
            idx += 1
        out.append((round(t - t_start, 3), round(val, 3)))
        t += step
    return out


def run_exp3(seeds=tuple(range(10))):
    print("=== Running Experiment 3: TCP AIMD Buffer Size Sweep (1 & 4 flows) ===")
    rows = []
    for n_flows in (1, 4):
        for K in BUFFER_SIZES:
            k_rows = []
            for seed in seeds:
                row, _, _, _ = run_tcp_trial(K, n_flows=n_flows, seed=seed, policy="droptail")
                row = {"experiment": f"exp3_tcp_{n_flows}flow", **row}
                rows.append(row)
                k_rows.append(row)
            avg = lambda col: sum(r[col] for r in k_rows) / len(k_rows)
            print(
                f"  flows={n_flows} K={K:>3} | "
                f"tput={avg('throughput_mbps'):5.2f} Mb/s | "
                f"util={avg('utilization'):.3f} | "
                f"q_delay={avg('mean_q_delay_ms'):6.1f} ms (p95={avg('p95_q_delay_ms'):6.1f}) | "
                f"loss={avg('loss_rate'):.4f} | "
                f"fair={avg('jain_fairness'):.3f}"
            )
    path = save_csv("exp3_tcp_buffer_sweep.csv", rows)
    print(f"  -> Saved {path} ({len(rows)} rows)\n")

    # Save time-series traces for K=17 (BDP) vs K=200 (Bufferbloat) for sawtooth plot
    print("=== Recording Experiment 3 Time-Series (K=17 vs K=200) ===")
    ts_rows = []
    for K in (17, 200):
        _, link, senders, _ = run_tcp_trial(
            K, n_flows=1, seed=0, policy="droptail",
            warmup=5.0, duration=40.0, record_traces=True
        )
        q_grid = sample_timeseries(link.queue_trace, 5.0, 45.0, step=0.05)
        w_grid = sample_timeseries(senders[0].cwnd_trace, 5.0, 45.0, step=0.05)
        for (t_s, q_val), (_, w_val) in zip(q_grid, w_grid):
            ts_rows.append({
                "buffer_size": K,
                "time_s": t_s,
                "queue_pkts": q_val,
                "cwnd_pkts": w_val,
            })
    ts_path = save_csv("exp3_timeseries.csv", ts_rows)
    print(f"  -> Saved {ts_path} ({len(ts_rows)} rows)\n")

# Exp 4: Mixed Traffic (TCP + VoIP/Ping) & Mitigation Comparison

def run_exp4(sweep_seeds=tuple(range(10)), mitigation_seeds=tuple(range(10))):
    print("=== Running Experiment 4a: TCP + Interactive VoIP/Ping Sweep ===")
    sweep_rows = []
    for K in BUFFER_SIZES:
        k_rows = []
        for seed in sweep_seeds:
            row, _, _, _ = run_tcp_trial(
                K, n_flows=1, seed=seed, policy="droptail", with_probe=True
            )
            row = {"experiment": "exp4_mixed_droptail", **row}
            sweep_rows.append(row)
            k_rows.append(row)
        avg = lambda col: sum(r[col] for r in k_rows) / len(k_rows)
        print(
            f"  K={K:>3} | TCP tput={avg('throughput_mbps'):5.2f} Mb/s | "
            f"Ping mean={avg('probe_mean_rtt_ms'):6.1f} ms | "
            f"Ping p95={avg('probe_p95_rtt_ms'):6.1f} ms | "
            f"Ping loss={avg('probe_loss_rate'):.4f}"
        )
    p4a = save_csv("exp4_mixed_traffic_sweep.csv", sweep_rows)
    print(f"  -> Saved {p4a} ({len(sweep_rows)} rows)\n")

    print("=== Running Experiment 4b: Mitigation Comparison (DropTail vs BDP vs RED vs CoDel) ===")
    scenarios = [
        ("DropTail_Oversized_K500", "droptail", 500, 180.0),
        ("DropTail_BDP_K20",        "droptail",  20,  60.0),
        ("AQM_RED_K500",            "red",      500,  60.0),
        ("AQM_CoDel_K500",          "codel",    500,  60.0),
    ]
    mit_rows = []
    for label, policy, K, dur in scenarios:
        s_rows = []
        for seed in mitigation_seeds:
            row, _, _, _ = run_tcp_trial(
                K, n_flows=2, seed=seed, policy=policy,
                with_probe=True, warmup=10.0, duration=dur
            )
            row = {"experiment": "exp4_mitigation", "scenario": label, **row}
            mit_rows.append(row)
            s_rows.append(row)
        avg = lambda col: sum(r[col] for r in s_rows) / len(s_rows)
        print(
            f"  {label:<24} | tput={avg('throughput_mbps'):5.2f} Mb/s | "
            f"util={avg('utilization'):.3f} | "
            f"q_delay={avg('mean_q_delay_ms'):6.1f} ms | "
            f"Ping mean={avg('probe_mean_rtt_ms'):6.1f} ms (p95={avg('probe_p95_rtt_ms'):6.1f}) | "
            f"loss={avg('loss_rate'):.4f}"
        )
    p4b = save_csv("exp4_mitigation_comparison.csv", mit_rows)
    print(f"  -> Saved {p4b} ({len(mit_rows)} rows)\n")

    # Save time-series of queue & ping RTT for all 4 scenarios (30 s window)
    print("=== Recording Experiment 4 Time-Series (4 Mitigation Scenarios) ===")
    mit_ts_rows = []
    for label, policy, K, _ in scenarios:
        _, link, _, probe = run_tcp_trial(
            K, n_flows=2, seed=0, policy=policy,
            with_probe=True, warmup=10.0, duration=30.0, record_traces=True
        )
        q_grid = sample_timeseries(link.queue_trace, 10.0, 40.0, step=0.10)
        p_grid = sample_timeseries(probe.rtt_trace, 10.0, 40.0, step=0.10)
        for (t_s, q_val), (_, prtt_val) in zip(q_grid, p_grid):
            mit_ts_rows.append({
                "scenario": label,
                "policy": policy,
                "buffer_size": K,
                "time_s": t_s,
                "queue_pkts": q_val,
                "probe_rtt_ms": prtt_val,
            })
    p4ts = save_csv("exp4_mitigation_timeseries.csv", mit_ts_rows)
    print(f"  -> Saved {p4ts} ({len(mit_ts_rows)} rows)\n")


if __name__ == "__main__":
    run_exp3()
    run_exp4()
    print("All Member 2 experiments completed successfully!")
