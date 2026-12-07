"""
traffic.py (TCP AIMD, Interactive VoIP/Ping Probe, and AQM Routers)

Builds directly on Dylan's `simulator.py` without modifying it.
Provides:
  1. TCPSender          : Closed-loop TCP Reno-style AIMD sender (Slow Start,
                          Additive Increase, once-per-RTT Multiplicative Decrease).
  2. InteractiveProbe   : Low-rate periodic VoIP/Ping traffic to measure the
                          latency impact of bufferbloat on real-time apps.
  3. REDBottleneckLink  : Subclass of BottleneckLink implementing Random Early
                          Detection (RED) active queue management.
  4. CoDelBottleneckLink: Subclass of BottleneckLink implementing delay-based
                          Controlled Delay (CoDel) active queue management.
"""

import math
from simulator import BottleneckLink, Packet


# 1) Closed-Loop TCP AIMD Sender (Reno / NewReno-style)

class TCPSender:
    """Closed-loop bulk TCP sender using AIMD congestion control.

    Behavior:
      - Maintains a congestion window `cwnd` (packets allowed in flight).
      - Slow Start (cwnd < ssthresh): cwnd += 1 on each ACK.
      - Congestion Avoidance (cwnd >= ssthresh): cwnd += 1 / cwnd on each ACK.
      - Loss reaction (on_drop): cuts cwnd in half ONCE per congestion episode
        (NewReno-style recovery using `recover_seq` so a burst of drops from
        the same window does not collapse cwnd repeatedly).
    """

    def __init__(
        self,
        sim,
        link,
        flow_id=1,
        pkt_size=1500,
        init_cwnd=2.0,
        init_ssthresh=float("inf"),
        start_time=0.0,
        record_cwnd=False,
    ):
        self.sim = sim
        self.link = link
        self.flow_id = flow_id
        self.pkt_size = pkt_size
        self.cwnd = float(init_cwnd)
        self.ssthresh = float(init_ssthresh)
        self.record_cwnd = record_cwnd

        self.in_flight = 0
        self.next_seq = 0
        self.recover_seq = -1  # highest seq sent when last MD cut happened

        self.cwnd_trace = []   # (time_s, cwnd)
        self.reset_stats()

        self.link.register_flow(
            flow_id,
            on_ack=self.on_ack,
            on_drop=self.on_drop,
        )

        if start_time > 0.0:
            self.sim.schedule(start_time, self._start)
        else:
            self._start()

    def _start(self):
        self._record_cwnd()
        self._try_send()

    def _record_cwnd(self):
        if self.record_cwnd:
            self.cwnd_trace.append((self.sim.now, self.cwnd))

    def _try_send(self):
        """Send new packets while in_flight < floor(cwnd)."""
        while self.in_flight < max(1, int(self.cwnd)):
            pkt = Packet(
                flow_id=self.flow_id,
                seq=self.next_seq,
                size_bytes=self.pkt_size,
                sent_time=self.sim.now,
            )
            self.next_seq += 1
            self.in_flight += 1
            # Note: even if link.send() returns False (dropped), BottleneckLink
            # schedules on_drop() after loss_feedback_delay, where in_flight is
            # decremented. So we do NOT decrement in_flight here.
            self.link.send(pkt)

    def on_ack(self, pkt):
        """Called when the ACK for `pkt` returns to the sender."""
        self.in_flight = max(0, self.in_flight - 1)

        if self.sim.now >= self.stats_start:
            self.acked_bytes += pkt.size_bytes
            self.acked_pkts += 1
            if pkt.rtt is not None:
                self.rtts.append(pkt.rtt)

        # AIMD increase
        if self.cwnd < self.ssthresh:
            self.cwnd += 1.0                 # Slow Start
        else:
            self.cwnd += 1.0 / self.cwnd     # Congestion Avoidance (+1 per RTT)

        self._record_cwnd()
        self._try_send()

    def on_drop(self, pkt):
        """Called after loss_feedback_delay when `pkt` was dropped at the router."""
        self.in_flight = max(0, self.in_flight - 1)

        if self.sim.now >= self.stats_start:
            self.drops_seen += 1

        # Multiplicative Decrease: cut cwnd once per congestion episode
        if pkt.seq > self.recover_seq:
            self.ssthresh = max(2.0, self.cwnd * 0.5)
            self.cwnd = self.ssthresh
            self.recover_seq = self.next_seq - 1
            if self.sim.now >= self.stats_start:
                self.md_cuts += 1
            self._record_cwnd()

        self._try_send()

    def reset_stats(self):
        """Reset post-warmup statistics (call at the same time as link.reset_stats)."""
        self.stats_start = self.sim.now
        self.acked_bytes = 0.0
        self.acked_pkts = 0
        self.drops_seen = 0
        self.md_cuts = 0
        self.rtts = []

    def summary(self):
        """Per-flow performance summary since reset_stats()."""
        duration = self.sim.now - self.stats_start
        r = sorted(self.rtts)
        p95 = r[min(len(r) - 1, int(math.ceil(0.95 * len(r))) - 1)] if r else 0.0
        return {
            "flow_throughput_mbps": (self.acked_bytes * 8 / duration / 1e6) if duration > 0 else 0.0,
            "mean_rtt_ms": (1000.0 * sum(r) / len(r)) if r else 0.0,
            "p95_rtt_ms": 1000.0 * p95,
            "acked_pkts": self.acked_pkts,
            "drops_seen": self.drops_seen,
            "md_cuts": self.md_cuts,
        }


# ---------------------------------------------------------------------------
# 2) Interactive Probe Flow (VoIP / Gaming / Ping)
# ---------------------------------------------------------------------------

class InteractiveProbe:
    """Low-rate periodic probe simulating VoIP, online gaming, or ICMP ping.

    Default: 100-byte packets every 20 ms (50 pkt/s = 40 kbps, negligible load
    compared to a 10 Mbps bottleneck) to measure latency-under-load.
    """

    def __init__(
        self,
        sim,
        link,
        flow_id=99,
        interval=0.020,
        pkt_size=100,
        start_time=0.0,
        record_trace=False,
    ):
        self.sim = sim
        self.link = link
        self.flow_id = flow_id
        self.interval = float(interval)
        self.pkt_size = pkt_size
        self.record_trace = record_trace

        self.seq = 0
        self.rtt_trace = []    # (time_s, rtt_ms)
        self.reset_stats()

        self.link.register_flow(
            flow_id,
            on_ack=self.on_ack,
            on_drop=self.on_drop,
        )
        self.sim.schedule(max(0.0, start_time), self._send_probe)

    def _send_probe(self):
        pkt = Packet(
            flow_id=self.flow_id,
            seq=self.seq,
            size_bytes=self.pkt_size,
            sent_time=self.sim.now,
        )
        self.seq += 1
        if self.sim.now >= self.stats_start:
            self.sent_pkts += 1
        self.link.send(pkt)
        self.sim.schedule(self.interval, self._send_probe)

    def on_ack(self, pkt):
        if pkt.rtt is None:
            return
        rtt_ms = pkt.rtt * 1000.0
        if self.record_trace:
            self.rtt_trace.append((self.sim.now, rtt_ms))
        if pkt.sent_time >= self.stats_start:
            self.acked_pkts += 1
            self.rtts_ms.append(rtt_ms)
            if pkt.queue_delay is not None:
                self.q_delays_ms.append(pkt.queue_delay * 1000.0)

    def on_drop(self, pkt):
        if pkt.sent_time >= self.stats_start:
            self.dropped_pkts += 1

    def reset_stats(self):
        self.stats_start = self.sim.now
        self.sent_pkts = 0
        self.acked_pkts = 0
        self.dropped_pkts = 0
        self.rtts_ms = []
        self.q_delays_ms = []

    def summary(self):
        r = sorted(self.rtts_ms)
        q = sorted(self.q_delays_ms)
        p95_rtt = r[min(len(r) - 1, int(math.ceil(0.95 * len(r))) - 1)] if r else 0.0
        p95_q = q[min(len(q) - 1, int(math.ceil(0.95 * len(q))) - 1)] if q else 0.0
        total = self.acked_pkts + self.dropped_pkts
        return {
            "probe_mean_rtt_ms": (sum(r) / len(r)) if r else 0.0,
            "probe_p95_rtt_ms": p95_rtt,
            "probe_max_rtt_ms": r[-1] if r else 0.0,
            "probe_mean_q_delay_ms": (sum(q) / len(q)) if q else 0.0,
            "probe_p95_q_delay_ms": p95_q,
            "probe_loss_rate": (self.dropped_pkts / total) if total > 0 else 0.0,
            "probe_acked": self.acked_pkts,
            "probe_dropped": self.dropped_pkts,
        }


# ---------------------------------------------------------------------------
# 3) Active Queue Management (AQM) Router Subclasses
# ---------------------------------------------------------------------------

class REDBottleneckLink(BottleneckLink):
    """Bottleneck router with Random Early Detection (RED).

    Tracks an exponentially weighted moving average (EWMA) of the queue size:
      - avg_q < min_th            : accept packet (unless physical buffer K full)
      - min_th <= avg_q < max_th  : drop linearly with probability 0..max_p
      - avg_q >= max_th           : drop packet early to signal congestion to TCP
    """

    def __init__(
        self,
        sim,
        rate_bps,
        buffer_size,
        prop_delay,
        min_th=10.0,
        max_th=30.0,
        max_p=0.10,
        w_q=0.02,
        **kwargs,
    ):
        super().__init__(sim, rate_bps, buffer_size, prop_delay, **kwargs)
        self.min_th = float(min_th)
        self.max_th = float(max_th)
        self.max_p = float(max_p)
        self.w_q = float(w_q)
        self.avg_q = 0.0

    def send(self, pkt):
        # Update EWMA queue length upon every arrival
        self.avg_q = (1.0 - self.w_q) * self.avg_q + self.w_q * len(self.queue)

        # If physical buffer is full, defer to DropTail behavior in parent
        if self.buffer_size is not None and self.n_in_system >= self.buffer_size:
            return super().send(pkt)

        # Compute RED early-drop probability
        drop_prob = 0.0
        if self.avg_q >= self.max_th:
            drop_prob = 1.0
        elif self.avg_q > self.min_th:
            drop_prob = self.max_p * (self.avg_q - self.min_th) / (self.max_th - self.min_th)

        if drop_prob > 0.0 and self.sim.rng.random() < drop_prob:
            pkt.enqueue_time = self.sim.now
            self.arrivals += 1
            self.drops += 1
            self._notify(pkt.flow_id, "on_drop", pkt, self.loss_feedback_delay)
            return False

        return super().send(pkt)


class CoDelBottleneckLink(BottleneckLink):
    """Bottleneck router with Controlled Delay (CoDel, Nichols & Jacobson 2012).

    Measures each packet's actual sojourn (queueing) delay upon dequeue:
      - If sojourn stays >= `target` (default 5 ms) for `interval` (default 100 ms),
        CoDel enters dropping state and drops packets at spacing interval / sqrt(count)
        until sojourn falls back below `target`.
    """

    def __init__(
        self,
        sim,
        rate_bps,
        buffer_size,
        prop_delay,
        target=0.005,
        interval=0.100,
        **kwargs,
    ):
        super().__init__(sim, rate_bps, buffer_size, prop_delay, **kwargs)
        self.target = float(target)
        self.interval = float(interval)
        self.first_above_time = None
        self.dropping = False
        self.drop_count = 0
        self.drop_next = 0.0

    def _ok_to_drop(self, pkt, now):
        sojourn = now - pkt.enqueue_time
        # Never drop if sojourn is below target or queue is nearly empty
        if sojourn < self.target or len(self.queue) == 0:
            self.first_above_time = None
            return False
        if self.first_above_time is None:
            self.first_above_time = now + self.interval
            return False
        return now >= self.first_above_time

    def _dequeue_codel(self):
        """Pop the next packet to transmit, dropping stale packets per CoDel."""
        now = self.sim.now
        while self.queue:
            pkt = self.queue.pop(0)
            ok = self._ok_to_drop(pkt, now)

            if self.dropping:
                if not ok:
                    self.dropping = False
                    return pkt
                if now >= self.drop_next:
                    # Drop this packet and schedule the next control drop
                    self.drops += 1
                    self._notify(pkt.flow_id, "on_drop", pkt, self.loss_feedback_delay)
                    self.drop_count += 1
                    self.drop_next = now + self.interval / math.sqrt(self.drop_count)
                    continue
                return pkt
            else:
                if ok:
                    # Enter dropping state and drop the first offending packet
                    self.dropping = True
                    self.drop_count = 1
                    self.drops += 1
                    self._notify(pkt.flow_id, "on_drop", pkt, self.loss_feedback_delay)
                    self.drop_next = now + self.interval / math.sqrt(self.drop_count)
                    continue
                return pkt
        return None

    def _end_tx(self, pkt):
        self._update_area()
        self.busy_time += self.sim.now - max(pkt.tx_start_time, self.stats_start)
        self.departures += 1
        self.delivered_bytes += pkt.size_bytes

        self.in_service = None
        nxt = self._dequeue_codel()
        if nxt is not None:
            self._start_tx(nxt)
        self._record()

        self.sim.schedule(self.prop_delay, self._deliver, pkt)


# ---------------------------------------------------------------------------
# 4) Helper Metric: Jain's Fairness Index
# ---------------------------------------------------------------------------

def jain_fairness(throughputs):
    """Compute Jain's Fairness Index in [1/N, 1.0]."""
    if not throughputs:
        return 1.0
    s = sum(throughputs)
    sq = sum(x * x for x in throughputs)
    if sq == 0:
        return 1.0
    return (s * s) / (len(throughputs) * sq)
