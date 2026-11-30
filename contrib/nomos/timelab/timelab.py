#!/usr/bin/env python3
"""Nomos Time Lab: a private Nomos network whose clock runs faster than real time.

It starts a few nomosd nodes on the private regtest chain with
  -timeaccel=<n>   every node's clock runs n times faster than real time
  -retarget        difficulty is retuned every block with the mainnet LWMA rule
so 15-second blocks, difficulty swings, the 100-block coinbase maturity and
peer timeouts all play out in minutes instead of days. Each node gets a CPU
miner, the wallets pay each other now and then, and Nomos Network Watch shows
the lab live. Mainnet and testnet consensus rules are untouched: nomosd refuses
-timeaccel on any chain except regtest.

    python3 timelab.py                       # 2 nodes, 60x clock, steady miners, dashboard on :8650
    python3 timelab.py --accel 240 --for 1d  # one day of chain time, then a report
    python3 timelab.py --scenario surge      # a big miner joins, then leaves: watch difficulty follow

Press Ctrl+C to stop. The lab keeps its chain in --datadir; --fresh starts over.
"""

import argparse
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "launcher"))
from nomos_rpc import RPC, RPCError  # noqa: E402

EXE = ".exe" if sys.platform == "win32" else ""
DASHBOARD = os.path.join(HERE, "..", "dashboard", "nomos_dashboard.py")
LAUNCHER = os.path.join(HERE, "..", "launcher", "nomos_launcher.py")
TARGET = 15           # seconds per block on every Nomos network
MATURITY = 100        # blocks before a coinbase can be spent
WARMUP = 120          # LWMA window: difficulty sits at the floor until this height


def parse_duration(text):
    """'90s', '45m', '6h', '2d' or plain seconds -> seconds."""
    m = re.fullmatch(r"\s*([\d.]+)\s*([smhd]?)\s*", str(text))
    if not m:
        raise argparse.ArgumentTypeError(f"not a duration: {text!r} (try 30m, 6h or 2d)")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def fmt_span(s):
    s = int(max(0, s))
    if s < 120:
        return f"{s}s"
    if s < 7200:
        return f"{s // 60}m{s % 60:02d}s"
    if s < 172800:
        return f"{s // 3600}h{(s % 3600) // 60:02d}m"
    return f"{s // 86400}d{(s % 86400) // 3600:02d}h"


def find_nomosd(explicit):
    if explicit:
        return explicit
    for cand in (os.path.join(REPO, "src", "nomosd" + EXE), os.path.join(HERE, "nomosd" + EXE)):
        if os.path.exists(cand):
            return cand
    found = shutil.which("nomosd")
    if not found:
        sys.exit("nomosd was not found. Build Nomos first (see doc/build-unix.md) or pass --nomosd PATH.")
    return found


# Hash power plans: (chain seconds from lab start, miner index, real hashes per second; 0 = off).
SCENARIOS = {
    "steady": lambda rate, n: [(0, i, rate) for i in range(n)],
    # After the difficulty has settled, the last miner gets 4x the power, then leaves.
    "surge": lambda rate, n: [(0, i, rate) for i in range(n)] + [(3 * 3600, n - 1, rate * 4), (6 * 3600, n - 1, 0)],
    # Half the miners go dark for two hours: blocks slow down, then difficulty eases.
    "dropout": lambda rate, n: [(0, i, rate) for i in range(n)]
    + [(t, i, r) for i in range(n // 2 or 1) for t, r in ((3 * 3600, 0), (5 * 3600, rate))],
}


class Node:
    def __init__(self, lab, index):
        self.lab, self.index = lab, index
        self.name = f"node{index + 1}"
        self.datadir = os.path.join(lab.args.datadir, self.name)
        self.port = lab.args.base_port + 2 * index
        self.rpcport = lab.args.base_port + 2 * index + 1
        self.rpc = RPC("regtest", port=self.rpcport, datadir=self.datadir, timeout=120)
        self.wallet = self.rpc.for_wallet("lab")
        self.proc = None
        self.address = None
        self.rate = 0            # real hashes per second the miner aims for (0 = off)
        self.hashes = 0
        self.blocks = 0

    def start(self):
        os.makedirs(self.datadir, exist_ok=True)
        a = self.lab.args
        cmd = [self.lab.nomosd, "-regtest", f"-datadir={self.datadir}", f"-port={self.port}",
               f"-rpcport={self.rpcport}", "-listen", "-server", "-txindex", "-fallbackfee=0.0001",
               f"-timeaccel={a.accel}", f"-timeaccelepoch={self.lab.epoch}", "-retarget",
               "-printtoconsole=0", "-debuglogfile=debug.log"]
        if a.maxreorgdepth is not None:
            cmd.append(f"-maxreorgdepth={a.maxreorgdepth}")
        for other in range(self.index):
            cmd.append(f"-connect=127.0.0.1:{a.base_port + 2 * other}")
        cmd += a.node_arg or []
        self.log = open(os.path.join(self.datadir, "nomosd-stdout.log"), "ab")
        self.proc = subprocess.Popen(cmd, stdout=self.log, stderr=subprocess.STDOUT)

    def wait_ready(self):
        deadline = time.time() + 120
        while True:
            if self.proc.poll() is not None:
                tail = open(os.path.join(self.datadir, "nomosd-stdout.log"), errors="replace").read()[-600:]
                sys.exit(f"{self.name}: nomosd exited ({self.proc.returncode}).\n{tail}")
            try:
                self.rpc("getblockcount")
                break
            except (ConnectionError, RPCError):
                if time.time() > deadline:
                    sys.exit(f"{self.name}: nomosd did not answer within 2 minutes")
                time.sleep(0.3)
        if "lab" not in self.rpc("listwallets"):
            try:
                self.rpc("loadwallet", "lab")
            except RPCError:
                self.rpc("createwallet", "lab")
        labels = self.wallet("getaddressesbylabel", "mining") if self._has_label("mining") else {}
        self.address = next(iter(labels), None) or self.wallet("getnewaddress", "mining")

    def _has_label(self, label):
        return label in self.wallet("listlabels")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.rpc("stop")
            except (ConnectionError, RPCError):
                self.proc.terminate()

    def mine_forever(self):
        """CPU-mine with generatetoaddress in short slices, holding the miner to its planned hash
        rate with a token bucket. A found block's nonce says exactly how many hashes it took
        (nomosd counts nonces up from 0), so the bucket is charged precisely."""
        # Each slice spans at least one chain second, so its block header (with a new timestamp)
        # differs from the previous slice's and no hash is repeated.
        slice_s = max(0.02, 1.2 / self.lab.args.accel)
        budget, last = 0.0, time.time()
        while not self.lab.stopping.is_set():
            rate = self.rate
            now = time.time()
            if rate <= 0:
                budget, last = 0.0, now
                time.sleep(slice_s)
                continue
            if rate == float("inf"):
                tries = 100_000
            else:
                budget = min(budget + rate * (now - last), rate * 1.0)  # at most 1 s of saved-up work
                last = now
                if budget < rate * slice_s / 2:
                    time.sleep(slice_s / 2)
                    continue
                tries = max(1, int(budget))
            try:
                found = self.rpc("generatetoaddress", 1, self.address, tries)
                used = self.rpc("getblockheader", found[0])["nonce"] + 1 if found else tries
            except (ConnectionError, RPCError):
                if self.lab.stopping.is_set():
                    return
                time.sleep(1)
                continue
            self.hashes += used
            self.blocks += len(found)
            if rate != float("inf"):
                budget -= used


class Lab:
    def __init__(self, args):
        self.args = args
        self.nomosd = find_nomosd(args.nomosd)
        self.stopping = threading.Event()
        self.nodes = []
        self.children = []
        self.samples = []      # (real, chain, height) for the report
        self.events = []       # human-readable timeline
        self.payments = 0
        self.start_height, self.start_real, self.start_chain = 0, time.time(), time.time()
        self.maturity = None   # first coinbase seen mature: {"height":..., "chain_time":..., "real":...}

    # ----------------------------------------------------------- setup

    def prepare(self):
        a = self.args
        if a.fresh and os.path.isdir(a.datadir):
            shutil.rmtree(a.datadir)
        os.makedirs(a.datadir, exist_ok=True)
        cfg_path = os.path.join(a.datadir, "timelab.json")
        cfg = {}
        if os.path.exists(cfg_path):
            with open(cfg_path) as f:
                cfg = json.load(f)
        # Every node shares one epoch, so their sped-up clocks agree with each other.
        # Changing the speed of an existing lab moves the epoch so chain time carries on smoothly.
        now = time.time()
        if cfg.get("epoch") and cfg.get("accel"):
            chain_now = cfg["epoch"] + (now - cfg["epoch"]) * cfg["accel"]
            if cfg["accel"] != a.accel:
                cfg["epoch"] = int((now * a.accel - chain_now) / (a.accel - 1)) if a.accel > 1 else int(now)
        else:
            cfg["epoch"] = int(now)
        cfg["accel"] = a.accel
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        self.epoch = cfg["epoch"]

    def chain_now(self):
        return self.epoch + (time.time() - self.epoch) * self.args.accel

    def start(self):
        a = self.args
        print(f"Nomos Time Lab: {a.nodes} node(s), clock {a.accel}x real time, data in {a.datadir}")
        print(f"  15 s blocks arrive about every {TARGET / a.accel:.2g} real seconds once difficulty settles;"
              f" one chain hour takes {fmt_span(3600 / a.accel)} real.")
        for i in range(a.nodes):
            n = Node(self, i)
            if n.rpc.alive():
                sys.exit(f"A Time Lab node is already answering on port {n.rpcport} ({n.datadir}). "
                         "Stop that lab first, or use another --datadir and --base-port.")
            n.start()
            self.nodes.append(n)
        for n in self.nodes:
            n.wait_ready()
        for n in self.nodes:
            info = n.rpc("getblockchaininfo")["nomos"]
            if int(info.get("time_acceleration", 1)) != a.accel:
                sys.exit(f"{n.name} is not running the Time Lab clock. Rebuild nomosd from this branch.")
            print(f"  {n.name}: p2p {n.port}, rpc {n.rpcport}, mining to {n.address}")
        self.start_height = self.nodes[0].rpc("getblockcount")
        self.start_real, self.start_chain = time.time(), self.chain_now()
        rate = float("inf") if a.hashrate <= 0 else a.hashrate
        self.plan = sorted(SCENARIOS[a.scenario](rate, a.nodes))
        self.apply_plan()
        for n in self.nodes:
            threading.Thread(target=n.mine_forever, daemon=True).start()
        if a.traffic:
            threading.Thread(target=self.traffic, daemon=True).start()
        if a.dashboard:
            self.start_dashboard()
        if a.launcher:
            self.start_launcher()

    def start_dashboard(self):
        a, n = self.args, self.nodes[0]
        cmd = [sys.executable, DASHBOARD, "--chain", "regtest", "--datadir", n.datadir,
               "--rpcport", str(n.rpcport), "--port", str(a.dashboard_port), "--bind", a.dashboard_bind,
               "--interval", "2", "--slow-interval", "10", "--no-browser"]
        log = open(os.path.join(a.datadir, "dashboard.log"), "ab")
        self.children.append(subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT))
        host = "127.0.0.1" if a.dashboard_bind in ("0.0.0.0", "::") else a.dashboard_bind
        print(f"  Network Watch: http://{host}:{a.dashboard_port}/")

    def start_launcher(self):
        n = self.nodes[0]
        cmd = [sys.executable, LAUNCHER, "--chain", "regtest", "--datadir", n.datadir,
               "--rpcport", str(n.rpcport), "--keep-node", "--no-browser"]
        log = open(os.path.join(self.args.datadir, "launcher.log"), "ab")
        self.children.append(subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT))
        print("  Nomos Sherpa (GPU miner) on node1: http://127.0.0.1:8640/  (needs an OpenCL GPU)")

    # ------------------------------------------------------------ running

    def apply_plan(self):
        elapsed = self.chain_now() - self.start_chain
        want = {}
        for t, i, r in self.plan:  # sorted by time: the latest step that has started wins
            if t <= elapsed:
                want[i] = (t, r)
        for i, (t, r) in want.items():
            if self.nodes[i].rate != r:
                if t:
                    what = "stops mining" if r == 0 else f"now hashes at {self.fmt_rate(r)}"
                    self.event(f"{self.nodes[i].name} {what}")
                self.nodes[i].rate = r

    @staticmethod
    def fmt_rate(r):
        if r == float("inf"):
            return "full CPU speed"
        for unit, div in (("MH/s", 1e6), ("kH/s", 1e3)):
            if r >= div:
                return f"{r / div:.3g} {unit}"
        return f"{r:.0f} H/s"

    def event(self, text):
        h = self.nodes[0].rpc("getblockcount") if self.nodes else 0
        line = f"[chain +{fmt_span(self.chain_now() - self.start_chain)}, height {h}] {text}"
        self.events.append(line)
        print("  >> " + line)

    def traffic(self):
        """Every few chain minutes a node with spendable coins pays another node."""
        rng = random.Random(7)
        next_at = self.chain_now() + 120
        while not self.stopping.wait(0.5):
            if self.chain_now() < next_at:
                continue
            next_at = self.chain_now() + rng.uniform(60, 300)
            src = rng.choice(self.nodes)
            dst = rng.choice([n for n in self.nodes if n is not src] or [src])
            try:
                bal = src.wallet("getbalances")["mine"]
                if bal["trusted"] < 2:
                    continue
                amount = round(min(bal["trusted"] / 4, rng.uniform(0.5, 25)), 6)
                to = dst.wallet("getnewaddress", "payments")
                src.wallet("sendtoaddress", to, amount)
                self.payments += 1
            except (ConnectionError, RPCError) as e:
                if not self.stopping.is_set():
                    print(f"  (payment skipped: {e})")

    def check_maturity(self, height):
        if self.maturity or height < MATURITY + 2 or self.start_height > MATURITY:
            return  # nothing to watch for, or this chain matured in an earlier run
        bal = self.nodes[0].wallet("getbalances")["mine"]
        if bal["trusted"] > 0:
            self.maturity = {"height": height, "chain_time": self.chain_now(), "real": time.time()}
            self.event(f"node1's first block rewards matured ({bal['trusted']:.6f} NMS spendable,"
                       f" {bal['immature']:.6f} still maturing)")

    def status(self):
        r = self.nodes[0].rpc
        bc = r("getblockchaininfo")
        h = bc["blocks"]
        self.samples.append((time.time(), self.chain_now(), h, bc["difficulty"]))
        self.check_maturity(h)
        lo = max(1, h - WARMUP)
        avg = None
        if h - lo >= 10:
            t_hi = r("getblockheader", bc["bestblockhash"])["time"]
            t_lo = r("getblockheader", r("getblockhash", lo))["time"]
            avg = (t_hi - t_lo) / (h - lo)
        heights = {n.name: n.rpc("getblockcount") for n in self.nodes}
        in_sync = len(set(heights.values())) == 1
        mem = r("getmempoolinfo")["size"]
        clock = time.strftime("%Y-%m-%d %H:%M", time.gmtime(self.chain_now()))
        avg_s = f"{avg:5.1f}s" if avg else "  -  "
        phase = " (warm-up: difficulty at its floor)" if h < WARMUP else ""
        print(f"{clock} UTC chain | +{fmt_span(self.chain_now() - self.start_chain):>7} in {fmt_span(time.time() - self.start_real):>6} real"
              f" | height {h:>6} | avg block {avg_s} (target {TARGET}s) | difficulty {bc['difficulty']:.4g}"
              f" | mempool {mem} | {'in sync' if in_sync else 'syncing ' + str(heights)}{phase}", flush=True)
        return h, avg

    def run(self):
        a = self.args
        last = 0
        try:
            while not self.stopping.is_set():
                self.apply_plan()
                if time.time() - last >= a.status_every:
                    last = time.time()
                    try:
                        self.status()
                    except (ConnectionError, RPCError) as e:
                        print(f"  (status unavailable: {e})")
                if a.duration and self.chain_now() - self.start_chain >= a.duration:
                    print(f"Reached {fmt_span(a.duration)} of chain time.")
                    break
                for n in self.nodes:
                    if n.proc.poll() is not None:
                        print(f"{n.name} stopped unexpectedly (exit {n.proc.returncode}); see {n.datadir}/regtest/debug.log")
                        self.stopping.set()
                time.sleep(0.25)
        except KeyboardInterrupt:
            print("\nStopping the lab...")
        finally:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)  # let the report and node shutdown finish
            self.report()

    # ------------------------------------------------------------ report

    def report(self):
        self.stopping.set()
        out = {"accel": self.args.accel, "scenario": self.args.scenario, "nodes": len(self.nodes), "events": self.events}
        try:
            r = self.nodes[0].rpc
            h = r("getblockcount")
            bc = r("getblockchaininfo")
            out.update(height=h, blocks_mined=h - self.start_height,
                       chain_elapsed=self.chain_now() - self.start_chain, real_elapsed=time.time() - self.start_real,
                       difficulty=bc["difficulty"], admin_address=bc["nomos"].get("admin_address"))
            # Settled block time: the last chain hour (240 blocks), once past the LWMA warm-up.
            lo = max(self.start_height, WARMUP, h - 240) + 1
            if h - lo >= 20:
                times = [r("getblockheader", r("getblockhash", x))["time"] for x in (lo, h)]
                out["avg_block_seconds_recent"] = (times[1] - times[0]) / (h - lo)
                out["avg_block_window"] = h - lo
            # 20% admin share: check the most recent blocks pay it.
            admin = bc["nomos"].get("admin_address")
            checked = ok = 0
            outs = qouts = qins = ins = 0
            for x in range(max(1, h - 20), h + 1):
                blk = r("getblock", r("getblockhash", x), 2)
                for t in blk["tx"]:
                    for v in t["vout"]:
                        kind = v.get("scriptPubKey", {}).get("type")
                        if kind != "nulldata":
                            outs += 1
                            qouts += kind == "witness_v2_mldsa"
                    for i in t["vin"]:
                        if "coinbase" not in i:
                            ins += 1
                            qins += len(i.get("txinwitness", [])) == 2 and len(i["txinwitness"][1]) == 2 * 1952
                cb = blk["tx"][0]
                total = sum(v["value"] for v in cb["vout"])
                paid = sum(v["value"] for v in cb["vout"] if v.get("scriptPubKey", {}).get("address") == admin
                           or admin in v.get("scriptPubKey", {}).get("addresses", []))
                checked += 1
                ok += total > 0 and abs(paid / total - 0.20) < 0.001
            out["admin_share_blocks_ok"] = f"{ok}/{checked}"
            # Quantum-safe (ML-DSA-65) use in the same blocks.
            out["quantum_safe_outputs"] = f"{qouts}/{outs}"
            out["quantum_safe_spends"] = f"{qins}/{ins}"
            out["mined_by"] = {n.name: n.blocks for n in self.nodes}
            out["payments"] = self.payments
            out["maturity"] = self.maturity
        except (ConnectionError, RPCError, IndexError) as e:
            out["error"] = str(e)
        for n in self.nodes:
            n.stop()
        for c in self.children:
            c.terminate()
        for n in self.nodes:
            if not n.proc:
                continue
            try:
                n.proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                n.proc.kill()
        path = os.path.join(self.args.datadir, "timelab-report.json")
        with open(path, "w") as f:
            json.dump(out, f, indent=2)
        print("\nTime Lab report")
        if "height" in out:
            print(f"  {out['blocks_mined']} blocks in {fmt_span(out['chain_elapsed'])} of chain time"
                  f" ({fmt_span(out['real_elapsed'])} real, clock {out['accel']}x)")
            if "avg_block_seconds_recent" in out:
                print(f"  Average block time over the last {out['avg_block_window']} blocks: "
                      f"{out['avg_block_seconds_recent']:.1f}s (target {TARGET}s)")
            print(f"  Payments sent between nodes: {self.payments}")
            print(f"  Blocks paying the 20% admin share: {out['admin_share_blocks_ok']} of the last checked")
            if "quantum_safe_outputs" in out:
                print(f"  Quantum-safe (ML-DSA-65) outputs in those blocks: {out['quantum_safe_outputs']} "
                      f"(the regtest admin address is a classic one), spends: {out['quantum_safe_spends']}")
            if self.maturity:
                print(f"  Coinbase maturity reached at height {self.maturity['height']}")
            print(f"  Blocks per miner: {out['mined_by']}")
        for e in self.events:
            print("  " + e)
        print(f"  Saved {path}")


def main():
    ap = argparse.ArgumentParser(description="Nomos Time Lab: a private network with a sped-up clock",
                                 formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("--accel", type=int, default=int(os.environ.get("TIMELAB_ACCEL", 60)),
                    help="how many times faster than real time the clock runs (1-1000)")
    ap.add_argument("--nodes", type=int, default=int(os.environ.get("TIMELAB_NODES", 2)), help="number of nodes, each with a miner")
    ap.add_argument("--scenario", choices=sorted(SCENARIOS), default=os.environ.get("TIMELAB_SCENARIO", "steady"),
                    help="steady miners; 'surge': at chain hour 3 the last miner gets 4x power and leaves at hour 6; "
                         "'dropout': half the miners stop for chain hours 3-5")
    ap.add_argument("--hashrate", type=float, default=float(os.environ.get("TIMELAB_HASHRATE", 20000)),
                    help="real hashes per second for each CPU miner (0 = as fast as the CPU allows)")
    ap.add_argument("--for", dest="duration", type=parse_duration, default=os.environ.get("TIMELAB_FOR") or None,
                    help="stop after this much chain time (e.g. 6h, 2d) and print the report; default: run until Ctrl+C")
    ap.add_argument("--datadir", default=os.environ.get("TIMELAB_DATADIR", os.path.join(os.path.expanduser("~"), ".nomos-timelab")))
    ap.add_argument("--fresh", action="store_true", help="delete the lab's chain and start from genesis")
    ap.add_argument("--nomosd", help="path to nomosd (default: the repo's src/nomosd, then PATH)")
    ap.add_argument("--base-port", type=int, default=18500, help="node N uses p2p base+2(N-1) and rpc base+2(N-1)+1")
    ap.add_argument("--maxreorgdepth", type=int, help="finality limit in blocks for the lab (default: 240, as on mainnet)")
    ap.add_argument("--node-arg", action="append", help="extra nomosd option for every node")
    ap.add_argument("--no-traffic", dest="traffic", action="store_false", help="do not send payments between nodes")
    ap.add_argument("--no-dashboard", dest="dashboard", action="store_false", help="do not start Network Watch")
    ap.add_argument("--dashboard-port", type=int, default=8650)
    ap.add_argument("--dashboard-bind", default=os.environ.get("TIMELAB_DASHBOARD_BIND", "127.0.0.1"))
    ap.add_argument("--launcher", action="store_true", help="also start Nomos Sherpa (GPU miner) against node1")
    ap.add_argument("--status-every", type=float, default=5, help="real seconds between status lines")
    args = ap.parse_args()
    if not 1 <= args.accel <= 1000:
        ap.error("--accel must be between 1 and 1000")
    if args.nodes < 1:
        ap.error("--nodes must be at least 1")
    if args.duration is not None and not isinstance(args.duration, float):
        args.duration = parse_duration(args.duration)
    args.datadir = os.path.abspath(os.path.expanduser(args.datadir))

    lab = Lab(args)
    lab.prepare()

    def on_term(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, on_term)
    if hasattr(signal, "SIGHUP"):
        signal.signal(signal.SIGHUP, on_term)
    try:
        lab.start()
    except KeyboardInterrupt:
        lab.stopping.set()
    lab.run()


if __name__ == "__main__":
    main()
