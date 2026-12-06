"""
test_simulator.py = A test file used to check that simulator.py v1 works correctly.

How to run it: Open a terminal in the project folder and type `python test_simulator.py`.

Test 1: Poisson traffic vs. M/M/1/K theory 
Checks that the simulator produces results consistent with the theoretical model.

Test 2: FIXED-window sender in a closed loop  
Checks that packet sending, ACK reception and round-trip communication work correctly.

Also it Shows how to use callbacks with the TCP AIMD sender.
"""
from simulator import Simulator, BottleneckLink, Packet, run_poisson
from theory import mm1k

RATE = 10e6       # 10 Mbit/s
PKT = 1500        # bytes
PROP = 0.010      # 10 ms forward (+ 10 ms return -> base RTT ~20 ms)


def test_poisson_vs_theory():
    print("=== Test 1: Poisson (exponential sizes) vs M/M/1/K ===")
    mu = RATE / (PKT * 8)
    print(f"{'rho':>4} {'K':>4} | {'loss sim':>9} {'theory':>7} | {'delay sim ms':>12} {'theory':>7} | {'util sim':>8} {'theory':>6}")
    for rho in (0.5, 0.9, 1.2):
        for K in (5, 20, 100):
            runs = [run_poisson(rho, K, seed=s, duration=30.0) for s in range(3)]
            avg = lambda key: sum(r[key] for r in runs) / len(runs)
            th = mm1k(rho, K, mu)
            print(f"{rho:>4} {K:>4} | {avg('loss_rate'):>9.4f} {th['loss_rate']:>7.4f} | "
                  f"{avg('mean_q_delay_ms'):>12.2f} {th['mean_q_delay_ms']:>7.2f} | "
                  f"{avg('utilization'):>8.3f} {th['utilization']:>6.3f}")


class FixedWindowSender:
    """Very simple sender: always keeps W packets "in flight".
    Each ACK -> send one new packet. Each loss -> resend one packet.
    (To be replaced by an AIMD congestion window for TCP.)"""

    def __init__(self, sim, link, window, flow_id=1):
        self.sim, self.link, self.W, self.flow_id = sim, link, window, flow_id
        self.seq = 0
        self.rtts = []
        link.register_flow(flow_id, on_ack=self.on_ack, on_drop=self.on_drop)
        for _ in range(window):
            self.send_one()

    def send_one(self):
        self.link.send(Packet(self.flow_id, self.seq, PKT, self.sim.now))
        self.seq += 1

    def on_ack(self, pkt):
        self.rtts.append(pkt.rtt)
        self.send_one()

    def on_drop(self, pkt):
        self.send_one()


def test_closed_loop():
    print("\n=== Test 2: closed loop, fixed window, K = 100 ===")
    for W in (10, 17, 67, 117):
        sim = Simulator(seed=0)
        link = BottleneckLink(sim, RATE, buffer_size=100, prop_delay=PROP)
        sender = FixedWindowSender(sim, link, W)
        sim.schedule(2.0, link.reset_stats)
        sim.run(until=12.0)
        s = link.summary()
        rtt = 1000 * sum(sender.rtts[-500:]) / len(sender.rtts[-500:])
        print(f"W={W:>3} (BDP={link.bdp_packets():.1f}) -> throughput {s['throughput_mbps']:.2f} Mb/s, "
              f"util {s['utilization']:.2f}, mean queue {s['mean_queue_pkts']:.1f} pkts, "
              f"mean RTT {rtt:.1f} ms, loss {s['loss_rate']:.3f}, "
              f"queue trace points: {len(link.queue_trace)}")


if __name__ == "__main__":
    test_poisson_vs_theory()
    test_closed_loop()
