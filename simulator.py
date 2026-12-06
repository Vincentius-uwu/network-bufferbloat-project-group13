"""
simulator.py, version 1

This file simulates a single router that sits between a sender and a receiver.
The router has a waiting line (a queue) that can hold a limited number of packets,
called K. When the queue is full, any new packet that arrives is thrown away.
This simple rule is called DropTail.

Packets leave the router one at a time over a link with a fixed speed. After
crossing the link, each packet takes some time to reach the receiver. The
receiver then sends back a confirmation, called an ACK, which also takes some
time to come back to the sender. The total time for this round trip is the RTT.

The file contains four main parts. The Simulator is the clock: it keeps track
of time and runs events in the right order. A Packet represents one packet and
remembers when it was sent, when it entered the queue, when it was delivered and
when its ACK came back. The BottleneckLink is the router itself: it manages the
queue, sends packets over the link, sends ACKs back, tells the sender when a
packet is acknowledged or dropped, records how full the queue is over time, and
computes the results (throughput, link usage, loss rate and waiting time).
Finally, the PoissonSource generates random traffic, which is used for
Experiment 1.

A few rules to keep in mind. K counts every packet in the router, including the
one currently being sent, which matches the M/M/1/K model from the lecture. If K
is set to None, the queue has no limit. The ACKs come back without waiting in
any queue. The waiting time we measure is only the time a packet spends in the
queue before it starts being sent.

To use it, you create a Simulator and a BottleneckLink, register your sender so
it gets notified of ACKs and drops, send packets with link.send(), run the
simulation with sim.run(), and read the results with link.summary().

Example:
    sim  = Simulator(seed=1)
    link = BottleneckLink(sim, rate_bps=10e6, buffer_size=50, prop_delay=0.010)
    link.register_flow(flow_id=1, on_ack=my_ack, on_drop=my_drop)
    link.send(Packet(flow_id=1, seq=0, size_bytes=1500, sent_time=sim.now))
    sim.run(until=30.0)
    print(link.summary())

"""

import heapq
import itertools
import math
import random
from dataclasses import dataclass, field


# 1) Discrete-event engine
class Simulator:
    """Clock + list of future events sorted by time.

    An event = (time, counter, function, arguments). The counter breaks ties between
    events scheduled at the same time (FIFO order) and avoids comparing functions.
    """

    def __init__(self, seed=None):
        self.now = 0.0
        self._events = []
        self._counter = itertools.count()
        self.rng = random.Random(seed)  # shared random generator (reproducible via seed)

    def schedule(self, delay, callback, *args):
        """Schedule callback(*args) to run `delay` seconds from now."""
        if delay < 0:
            raise ValueError("delay must be >= 0")
        heapq.heappush(self._events, (self.now + delay, next(self._counter), callback, args))

    def run(self, until):
        """Process events up to simulated time `until` (seconds)."""
        while self._events and self._events[0][0] <= until:
            t, _, callback, args = heapq.heappop(self._events)
            self.now = t
            callback(*args)
        self.now = until


# 2) Packet

@dataclass
class Packet:
    flow_id: int
    seq: int
    size_bytes: float
    sent_time: float                    # time the source emitted the packet
    enqueue_time: float = None          # time it reached the router
    tx_start_time: float = None         # time its transmission on the link started
    delivered_time: float = None        # time it reached the receiver
    ack_time: float = None              # time its ACK got back to the sender
    meta: dict = field(default_factory=dict)  # free field (e.g. retransmission count)

    @property
    def queue_delay(self):
        """Time spent waiting in the queue (s), known once transmission starts."""
        if self.tx_start_time is None:
            return None
        return self.tx_start_time - self.enqueue_time

    @property
    def rtt(self):
        """RTT measured by the sender (s), known once the ACK is received."""
        if self.ack_time is None:
            return None
        return self.ack_time - self.sent_time



# 3) Bottleneck router: DropTail queue + link + round trip

class BottleneckLink:
    def __init__(self, sim, rate_bps, buffer_size, prop_delay,
                 ack_delay=None, loss_feedback_delay=None, record_queue=True):
        """
        sim                 : the Simulator
        rate_bps            : bottleneck link rate (bit/s), e.g. 10e6
        buffer_size         : K = max system capacity in packets (None = infinite)
        prop_delay          : forward propagation delay (s)
        ack_delay           : return propagation delay for ACKs (s), default = prop_delay
        loss_feedback_delay : delay before the sender "learns" about a loss (s).
                              Default = prop_delay + ack_delay (~1 RTT, like TCP detecting
                              a loss through duplicate ACKs). Set to 0 for immediate
                              notification.
        record_queue        : record (time, number of packets) at every queue change
        """
        self.sim = sim
        self.rate_bps = float(rate_bps)
        self.buffer_size = buffer_size
        self.prop_delay = float(prop_delay)
        self.ack_delay = float(prop_delay if ack_delay is None else ack_delay)
        self.loss_feedback_delay = (self.prop_delay + self.ack_delay
                                    if loss_feedback_delay is None else float(loss_feedback_delay))
        self.record_queue = record_queue

        self.queue = []           # waiting packets (FIFO), excluding the one in transmission
        self.in_service = None    # packet currently being transmitted
        self.handlers = {}        # flow_id -> dict of callbacks
        self.queue_trace = []     # list of (time, number of packets in the system)

        self.reset_stats()
        self._record()

    # public API 
    def register_flow(self, flow_id, on_ack=None, on_drop=None, on_deliver=None):
        """Attach callbacks to a flow. Each one receives the Packet as its argument.

        on_deliver(pkt) : packet reaches the receiver (after forward propagation)
        on_ack(pkt)     : the packet's ACK gets back to the sender (after return propagation)
        on_drop(pkt)    : packet was dropped (queue full), notified after loss_feedback_delay
        """
        self.handlers[flow_id] = {"on_ack": on_ack, "on_drop": on_drop, "on_deliver": on_deliver}

    def send(self, pkt):
        """A packet arrives at the router. It is either queued or dropped (DropTail).
        Returns True if accepted, False if dropped."""
        pkt.enqueue_time = self.sim.now
        self.arrivals += 1

        if self.buffer_size is not None and self.n_in_system >= self.buffer_size:
            # Queue full -> drop the arriving packet (DropTail)
            self.drops += 1
            self._notify(pkt.flow_id, "on_drop", pkt, self.loss_feedback_delay)
            return False

        self._update_area()
        if self.in_service is None:
            self._start_tx(pkt)
        else:
            self.queue.append(pkt)
        self._record()
        return True

    @property
    def n_in_system(self):
        """Number of packets in the router (waiting + being transmitted)."""
        return len(self.queue) + (1 if self.in_service is not None else 0)

    @property
    def base_rtt(self):
        """RTT with an empty queue, for a 1500-byte packet."""
        return 1500 * 8 / self.rate_bps + self.prop_delay + self.ack_delay

    def bdp_packets(self, pkt_size=1500):
        """Bandwidth-Delay Product in packets = C x base RTT / packet size."""
        return self.rate_bps * (self.prop_delay + self.ack_delay) / (pkt_size * 8)

    # internal mechanics 
    def _start_tx(self, pkt):
        pkt.tx_start_time = self.sim.now
        if self.sim.now >= self.stats_start:
            self.queue_delays.append(pkt.queue_delay)
        self.in_service = pkt
        tx_time = pkt.size_bytes * 8 / self.rate_bps
        self.sim.schedule(tx_time, self._end_tx, pkt)

    def _end_tx(self, pkt):
        self._update_area()
        # Statistics: busy time and bytes sent (only what happens after stats_start counts)
        self.busy_time += self.sim.now - max(pkt.tx_start_time, self.stats_start)
        self.departures += 1
        self.delivered_bytes += pkt.size_bytes

        self.in_service = None
        if self.queue:
            self._start_tx(self.queue.pop(0))
        self._record()

        # Forward propagation -> delivery to receiver -> return propagation -> ACK
        self.sim.schedule(self.prop_delay, self._deliver, pkt)

    def _deliver(self, pkt):
        pkt.delivered_time = self.sim.now
        self._notify(pkt.flow_id, "on_deliver", pkt, 0.0)
        self.sim.schedule(self.ack_delay, self._ack, pkt)

    def _ack(self, pkt):
        pkt.ack_time = self.sim.now
        self._notify(pkt.flow_id, "on_ack", pkt, 0.0)

    def _notify(self, flow_id, kind, pkt, delay):
        callback = self.handlers.get(flow_id, {}).get(kind)
        if callback is None:
            return
        if delay > 0:
            self.sim.schedule(delay, callback, pkt)
        else:
            callback(pkt)

    def _record(self):
        if self.record_queue:
            self.queue_trace.append((self.sim.now, self.n_in_system))

    def _update_area(self):
        """Integrate (number of packets) x (time) to get the time-average queue length."""
        now = self.sim.now
        if now > self.stats_start:
            self.queue_area += self.n_in_system * (now - max(self._last_change, self.stats_start))
        self._last_change = now

    #statistics 
    def reset_stats(self):
        """Reset all counters (call this at the end of the warm-up period)."""
        self.stats_start = self.sim.now
        self.arrivals = 0
        self.drops = 0
        self.departures = 0
        self.delivered_bytes = 0.0
        self.busy_time = 0.0
        self.queue_delays = []
        self.queue_area = 0.0
        self._last_change = self.sim.now
        # (a packet currently in transmission only counts towards busy_time
        #  from this moment on: see _end_tx)

    def summary(self):
        """Statistics since the last reset_stats(). Keys = agreed CSV columns."""
        self._update_area()
        duration = self.sim.now - self.stats_start
        if duration <= 0:
            raise RuntimeError("Zero measurement duration: call sim.run() before summary().")
        d = sorted(self.queue_delays)
        p95 = d[min(len(d) - 1, int(math.ceil(0.95 * len(d))) - 1)] if d else 0.0
        return {
            "throughput_mbps": self.delivered_bytes * 8 / duration / 1e6,
            "utilization": self.busy_time / duration,
            "loss_rate": self.drops / self.arrivals if self.arrivals else 0.0,
            "mean_q_delay_ms": 1000 * sum(d) / len(d) if d else 0.0,
            "p95_q_delay_ms": 1000 * p95,
            "mean_queue_pkts": self.queue_area / duration,
            "arrivals": self.arrivals,
            "drops": self.drops,
        }


# 4) Poisson source (open-loop traffic, Experiment 1)

class PoissonSource:
    """Poisson arrivals at rate_pps packets/s.

    size_dist="exp"   -> exponential packet sizes with mean pkt_size: exponential service
                         time, i.e. exactly the M/M/1/K model (used for validation).
    size_dist="fixed" -> every packet is pkt_size bytes (M/D/1/K, more realistic).
    """

    def __init__(self, sim, link, rate_pps, pkt_size=1500, size_dist="exp", flow_id=0):
        self.sim, self.link = sim, link
        self.rate_pps, self.pkt_size, self.size_dist = rate_pps, pkt_size, size_dist
        self.flow_id = flow_id
        self.seq = 0
        self.sim.schedule(self.sim.rng.expovariate(rate_pps), self._arrival)

    def _arrival(self):
        if self.size_dist == "exp":
            size = self.sim.rng.expovariate(1.0 / self.pkt_size)
        else:
            size = self.pkt_size
        self.link.send(Packet(self.flow_id, self.seq, size, self.sim.now))
        self.seq += 1
        self.sim.schedule(self.sim.rng.expovariate(self.rate_pps), self._arrival)


def run_poisson(rho, buffer_size, seed, rate_bps=10e6, pkt_size=1500,
                size_dist="exp", duration=60.0, warmup=5.0, prop_delay=0.010):
    """One complete Poisson simulation -> dict of results (one CSV row)."""
    sim = Simulator(seed=seed)
    link = BottleneckLink(sim, rate_bps, buffer_size, prop_delay, record_queue=False)
    mu = rate_bps / (pkt_size * 8)          # link capacity in packets/s
    PoissonSource(sim, link, rate_pps=rho * mu, pkt_size=pkt_size, size_dist=size_dist)
    sim.schedule(warmup, link.reset_stats)  # discard the transient (warm-up) period
    sim.run(until=warmup + duration)
    res = {"experiment": "exp1_poisson", "buffer_size": buffer_size, "load": rho, "seed": seed}
    res.update(link.summary())
    return res
