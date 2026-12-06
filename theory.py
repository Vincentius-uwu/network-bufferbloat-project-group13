"""
theory.py = theoretical M/M/1/K formulas used to validate the simulator.

K = total system capacity (including the packet in service), rho = lambda / mu.
"""


def mm1k(rho, K, mu):
    """Return the theoretical metrics of an M/M/1/K queue.

    rho : offered load lambda/mu
    K   : system capacity (packets)
    mu  : service rate (packets/s) = C / mean packet size
    """
    lam = rho * mu
    if abs(rho - 1.0) < 1e-12:
        p = [1.0 / (K + 1)] * (K + 1)
    else:
        p0 = (1 - rho) / (1 - rho ** (K + 1))
        p = [p0 * rho ** n for n in range(K + 1)]

    p_block = p[K]                             # prob. an arrival finds the system full = loss rate
    L = sum(n * pn for n, pn in enumerate(p))  # mean number of packets in the system
    lam_eff = lam * (1 - p_block)              # rate actually served (packets/s)
    W = L / lam_eff                            # mean time in system (Little's law)
    Wq = W - 1 / mu                            # mean waiting time in the queue
    return {
        "loss_rate": p_block,
        "utilization": 1 - p[0],
        "throughput_pps": lam_eff,
        "mean_queue_pkts": L,
        "mean_q_delay_ms": 1000 * Wq,
    }
