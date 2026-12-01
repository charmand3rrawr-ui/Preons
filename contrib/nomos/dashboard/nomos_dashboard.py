#!/usr/bin/env python3
"""Nomos Network Watch: KPI dashboard for the network administrator.

Reads a running nomosd over RPC and serves a live dashboard page:

    python3 nomos_dashboard.py                      # main network, http://127.0.0.1:8650
    python3 nomos_dashboard.py --chain test
    python3 nomos_dashboard.py --admin-address nms1q...   # until nomosd reports it itself
    python3 nomos_dashboard.py --bind 0.0.0.0 --password s3cret   # watch from another computer

KPIs: chain height and tip age, block time vs the 15 second target,
network hash rate and difficulty, throughput and fees, mempool backlog,
peers and traffic, coins issued vs the supply cap, the genesis (admin)
account's balance and 20% share, miner concentration, finality and
rejected reorgs, node health, and alerts that combine them.

Wallets: the administrator sees and manages exactly two wallets, the
Genesis wallet and the Admin wallet (made by launcher/nomos_admin_wallets.py).
Their balances and lock state are shown, and their passphrases can be
changed from this computer. No other wallet on the node can be opened from
this dashboard: wallet access goes through AdminWallets, which only knows
those two roles.

Standard library only.
"""

import argparse
import base64
import collections
import hmac
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from nomos_rpc import RPC, RPCError  # noqa: E402
sys.path.append(os.path.join(HERE, "..", "launcher"))
import nomos_wallet  # noqa: E402

UI_DIR = os.path.join(HERE, "ui")
WINDOW = 120            # recent blocks analysed in detail
ADMIN_KEYS = ("adminaddress", "admin_address", "genesisaddress", "genesis_address", "treasuryaddress")
CAP_KEYS = ("supplycap", "supply_cap", "maxsupply", "max_supply", "max_money")


def find_key(dicts, keys):
    """Look for a field that a newer nomosd may report, in any of the given RPC results."""
    for d in dicts:
        if not isinstance(d, dict):
            continue
        for k, v in d.items():
            if k.lower() in keys and v not in (None, ""):
                return v
            if isinstance(v, dict):
                hit = find_key([v], keys)
                if hit is not None:
                    return hit
    return None


MLDSA65_PUBKEY_BYTES = 1952


def is_quantum_safe(address):
    """Quantum-safe Nomos addresses are bech32m witness version 2: nms1z…, tnms1z…, rnms1z…"""
    hrp, sep, rest = (address or "").lower().rpartition("1")
    return bool(sep) and hrp in ("nms", "tnms", "rnms") and rest.startswith("z")


class Collector:
    def __init__(self, args):
        self.args = args
        self.rpc = RPC(args.chain, port=args.rpcport, user=args.rpcuser, password=args.rpcpassword,
                       datadir=args.datadir, timeout=120)
        self.blocks = collections.OrderedDict()   # hash -> summary, newest last
        self.slow = {"supply": None, "supply_t": 0, "admin": None, "admin_t": 0}
        self.snapshot = {"ok": False, "error": "Starting up…", "t": time.time()}
        self.lab_start = None  # (real, virtual) time when the dashboard first saw a Time Lab clock
        self.lock = threading.Lock()
        self.hash_history = collections.deque(maxlen=720)
        self.coin = 1_000_000   # base units per NMS (6 decimals); refreshed from nomosd

    # ---------------------------------------------------------- blocks

    def block_summary(self, height):
        h = self.rpc("getblockhash", height)
        if h in self.blocks:
            return self.blocks[h]
        st = self.rpc("getblockstats", height, ["height", "time", "txs", "totalfee", "subsidy", "total_size",
                                                   "avgfeerate", "total_out", "ins", "outs"])
        blk = self.rpc("getblock", h, 2)
        cb = blk["tx"][0]
        payouts = collections.Counter()
        for out in cb["vout"]:
            spk = out.get("scriptPubKey", {})
            addr = spk.get("address") or (spk.get("addresses") or [None])[0]
            if addr and out["value"] > 0:
                payouts[addr] += out["value"]
        # Quantum-safe (ML-DSA-65, witness v2) use: outputs created and coins spent with ML-DSA-65.
        pq = {"outs": 0, "q_outs": 0, "ins": 0, "q_ins": 0}
        for t in blk["tx"]:
            for out in t["vout"]:
                kind = out.get("scriptPubKey", {}).get("type")
                if kind != "nulldata":
                    pq["outs"] += 1
                    pq["q_outs"] += kind == "witness_v2_mldsa"
            for i in t["vin"]:
                if "coinbase" not in i:
                    pq["ins"] += 1
                    w = i.get("txinwitness") or []
                    pq["q_ins"] += len(w) == 2 and len(w[1]) == 2 * MLDSA65_PUBKEY_BYTES
        tag = bytes.fromhex(cb["vin"][0].get("coinbase", "")).decode("ascii", "ignore")
        tag = "".join(ch for ch in tag if ch.isprintable()).strip()
        summary = {"height": height, "hash": h, "time": blk["time"], "txs": st["txs"],
                   "fees": st["totalfee"] / self.coin, "subsidy": st["subsidy"] / self.coin, "size": blk["size"],
                   "feerate": st["avgfeerate"], "volume": st["total_out"] / self.coin, "difficulty": blk["difficulty"],
                   "payouts": dict(payouts), "tag": tag[-40:], "pq": pq}
        self.blocks[h] = summary
        while len(self.blocks) > WINDOW * 3:
            self.blocks.popitem(last=False)
        return summary

    # --------------------------------------------------------- collect

    def collect(self):
        r = self.rpc
        bc = r("getblockchaininfo")
        net = r("getnetworkinfo")
        mining = r("getmininginfo")
        mem = r("getmempoolinfo")
        peers = r("getpeerinfo")
        totals = r("getnettotals")
        tips = r("getchaintips")
        uptime = r("uptime")
        height = bc["blocks"]
        now = time.time()

        lo = max(1, height - WINDOW + 1)
        recent = [self.block_summary(h) for h in range(lo, height + 1)]
        tip_time = recent[-1]["time"] if recent else None
        intervals = [{"height": b["height"], "seconds": b["time"] - a["time"]} for a, b in zip(recent, recent[1:])]
        # Consensus parameters nomosd reports under getblockchaininfo["nomos"]; flags are the fallback.
        nomos = bc.get("nomos") or {}
        if nomos.get("max_supply") and nomos.get("max_supply_base_units"):
            # Both are exact enough for the ratio even though the base-unit figure exceeds 2^53.
            coin = round(float(nomos["max_supply_base_units"]) / float(nomos["max_supply"]))
            if coin in (10 ** k for k in range(13)) and coin != self.coin:
                self.coin = coin
                self.blocks.clear()
        spacing = float(nomos.get("target_block_seconds") or self.args.target_spacing)
        admin_share = float(nomos["admin_share_percent"]) / 100 if nomos.get("admin_share_percent") is not None else self.args.admin_share
        max_reorg = int(nomos.get("max_reorg_depth") or self.args.max_reorg)
        fee_rate = float(nomos["fee_percent"]) / 100 if nomos.get("fee_percent") is not None else self.args.fee_rate
        # Nomos Time Lab: a sped-up node reports its own clock; block ages use that clock.
        accel = int(nomos.get("time_acceleration") or 1)
        chain_now = float(nomos["node_time"]) if nomos.get("node_time") else now
        timelab = None
        if accel > 1:
            if self.lab_start is None:
                self.lab_start = (now, chain_now)
            timelab = {"factor": accel, "node_time": chain_now, "retargeting": nomos.get("difficulty_retargeting"),
                       "real_elapsed": now - self.lab_start[0], "virtual_elapsed": chain_now - self.lab_start[1]}
        avg_interval = (recent[-1]["time"] - recent[0]["time"]) / (len(recent) - 1) if len(recent) > 1 else None
        last_hour = [b for b in recent if b["time"] >= chain_now - 3600]

        nethash = r("getnetworkhashps", min(WINDOW, max(height, 1)))
        self.hash_history.append((now, nethash))
        hash_series = []
        if height > 1:
            step = max(1, len(recent) // 30)
            for b in recent[::step][-30:]:
                hash_series.append({"height": b["height"], "hashps": r("getnetworkhashps", min(30, b["height"]), b["height"])})

        # Admin / genesis account
        admin_addr = self.args.admin_address or nomos.get("admin_address") or find_key([bc, mining, net], ADMIN_KEYS)
        admin = None
        if admin_addr:
            earned = sum(b["payouts"].get(admin_addr, 0) for b in recent)
            rewards = sum(b["subsidy"] + b["fees"] for b in recent)
            if now - self.slow["admin_t"] > self.args.slow_interval or self.slow["admin"] is None:
                try:
                    scan = r("scantxoutset", "start", [f"addr({admin_addr})"])
                    self.slow["admin"] = {"balance": scan["total_amount"], "utxos": len(scan["unspents"]),
                                          "height": scan.get("height")}
                    self.slow["admin_t"] = now
                except RPCError as e:
                    self.slow["admin"] = self.slow["admin"] or {"error": e.message}
            admin = dict(self.slow["admin"] or {}, address=admin_addr, earned_window=earned,
                         share_window=(earned / rewards) if rewards else None,
                         expected_share=admin_share)

        # Supply
        if now - self.slow["supply_t"] > self.args.slow_interval * 5 or self.slow["supply"] is None:
            try:
                tx = r("gettxoutsetinfo")
                self.slow["supply"] = {"issued": tx["total_amount"], "utxos": tx["txouts"], "height": tx["height"],
                                       "disk": tx.get("disk_size")}
                self.slow["supply_t"] = now
            except RPCError as e:
                self.slow["supply"] = self.slow["supply"] or {"error": e.message}
        cap = nomos.get("max_supply") or find_key([bc, mining], CAP_KEYS) or self.args.supply_cap
        supply = dict(self.slow["supply"] or {}, cap=cap)
        if nomos.get("issued_supply") is not None:  # exact issuance from consensus, current at the tip
            supply.update(issued=nomos["issued_supply"], height=height)
        supply["subsidy"] = nomos.get("block_subsidy")

        # Miners (excluding the admin share, which every block pays)
        miners = collections.Counter()
        for b in recent:
            others = {a: v for a, v in b["payouts"].items() if a != admin_addr}
            if others:
                miners[max(others, key=others.get)] += 1
        n_mined = sum(miners.values())
        top_miners = [{"address": a, "blocks": c, "share": c / n_mined} for a, c in miners.most_common(8)]

        # Finality / forks
        invalid = [t for t in tips if t["status"] == "invalid"]
        stale = [t for t in tips if t["status"] in ("valid-fork", "valid-headers", "headers-only")]

        pq = {k: sum(b.get("pq", {}).get(k, 0) for b in recent) for k in ("outs", "q_outs", "ins", "q_ins")}
        pq["admin_quantum_safe"] = is_quantum_safe(admin_addr) if admin_addr else None

        inbound = sum(1 for p in peers if p.get("inbound"))
        versions = collections.Counter(p.get("subver", "?") for p in peers)
        tx_window = sum(b["txs"] - 1 for b in recent)
        span = (recent[-1]["time"] - recent[0]["time"]) if len(recent) > 1 else 0
        fees_window = sum(b["fees"] for b in recent)
        volume_window = sum(b["volume"] - b["subsidy"] - b["fees"] for b in recent)

        snap = {
            "ok": True, "t": now, "chain": bc["chain"], "version": net.get("subversion"),
            "height": height, "headers": bc["headers"], "tip_age": (chain_now - tip_time) if tip_time else None,
            "chain_t": chain_now, "timelab": timelab,
            "best_hash": bc["bestblockhash"], "difficulty": bc["difficulty"], "ibd": bc["initialblockdownload"],
            "progress": bc["verificationprogress"], "size_on_disk": bc.get("size_on_disk"), "uptime": uptime,
            "target_spacing": spacing, "avg_interval": avg_interval, "window_blocks": len(recent), "intervals": intervals[-60:],
            "blocks_last_hour": len(last_hour), "blocks_per_hour_target": 3600 / spacing,
            "nethash": nethash, "hash_series": hash_series,
            "tps": tx_window / span if span else 0, "tx_window": tx_window, "fees_window": fees_window,
            "volume_window": max(volume_window, 0), "fee_rate_policy": fee_rate, "nomos": nomos,
            "mempool": {"txs": mem["size"], "bytes": mem["bytes"], "usage": mem["usage"],
                        "maxmempool": mem["maxmempool"], "minfee": mem["mempoolminfee"],
                        "fees": mem.get("total_fee")},
            "peers": {"total": len(peers), "inbound": inbound, "outbound": len(peers) - inbound,
                      "versions": dict(versions.most_common(5)),
                      "relay": net.get("networkactive"), "bytes_in": totals["totalbytesrecv"],
                      "bytes_out": totals["totalbytessent"]},
            "supply": supply, "admin": admin, "miners": top_miners, "miner_count": len(miners), "quantum": pq,
            "forks": {"invalid": len(invalid), "stale": len(stale),
                      "invalid_tips": [{"height": t["height"], "branchlen": t["branchlen"], "hash": t["hash"]} for t in invalid[:5]],
                      "max_reorg": max_reorg},
            "recent": [{k: b[k] for k in ("height", "hash", "time", "txs", "fees", "size", "tag")}
                       | {"miner": next((a for a in sorted(b["payouts"], key=b["payouts"].get, reverse=True) if a != admin_addr), None),
                          "admin_paid": b["payouts"].get(admin_addr, 0) if admin_addr else None}
                       for b in reversed(recent[-15:])],
            "warnings": bc.get("warnings") or net.get("warnings") or "",
        }
        g = nomos_wallet.admin_wallet(nomos_wallet.admin_registry(self.args.chain, self.args.datadir), "genesis")
        snap["genesis_wallet"] = g["address"] if g else None
        snap["alerts"] = self.alerts(snap)
        return snap

    def alerts(self, s):
        out = []

        def add(level, title, detail):
            out.append({"level": level, "title": title, "detail": detail})
        sp = s["target_spacing"]
        if s["tip_age"] is not None and s["tip_age"] > sp * 20:
            add("critical", "Chain looks stalled", f"No new block for {int(s['tip_age'])} s (target {sp:g} s).")
        elif s["tip_age"] is not None and s["tip_age"] > sp * 8:
            add("warning", "Slow tip", f"Last block {int(s['tip_age'])} s ago.")
        if s["avg_interval"] and abs(s["avg_interval"] - sp) / sp > 0.5 and s["height"] > 50:
            add("warning", "Block time off target",
                f"Average {s['avg_interval']:.1f} s over the last {s['window_blocks']} blocks vs {sp:g} s target.")
        if s["chain"] != "regtest":
            if s["peers"]["total"] == 0:
                add("critical", "Node is isolated", "No peer connections.")
            elif s["peers"]["total"] < 4:
                add("warning", "Few peers", f"Only {s['peers']['total']} connection(s).")
        if s["miners"] and s["miners"][0]["share"] > 0.4 and s["miner_count"] > 0:
            m = s["miners"][0]
            add("critical" if m["share"] > 0.5 else "warning", "Mining concentration",
                f"One payout address mined {m['share']:.0%} of recent blocks ({m['address'][:16]}…).")
        if s["forks"]["invalid"]:
            add("warning", "Rejected chains seen",
                f"{s['forks']['invalid']} invalid chain tip(s), including reorgs refused by the finality rule.")
        if s["mempool"]["usage"] > 0.7 * s["mempool"]["maxmempool"]:
            add("warning", "Mempool filling up", f"{s['mempool']['txs']} transactions waiting.")
        q = s.get("quantum") or {}
        if q.get("admin_quantum_safe") is False and s["chain"] == "main":
            add("warning", "Admin address is not quantum-safe",
                "The 20% admin share goes to a classic address. Put a quantum-safe (nms1z…) address into the consensus rules before launch.")
        a = s.get("admin")
        if a and a.get("share_window") is not None and s["height"] > 10:
            if abs(a["share_window"] - a["expected_share"]) > 0.02:
                add("critical", "Genesis share mismatch",
                    f"Genesis account received {a['share_window']:.1%} of recent rewards; ledger rule is {a['expected_share']:.0%}.")
        elif not a:
            add("info", "Genesis account not set", "Start with --admin-address (or upgrade nomosd) to track the 20% share.")
        g = s.get("genesis_wallet")
        if g and s.get("admin") and g != s["admin"].get("address"):
            add("warning" if s["chain"] == "main" else "info", "Genesis wallet is not the ledger's admin address yet",
                f"The 20% share goes to {s['admin']['address'][:16]}…, not to the Genesis wallet. Run "
                "nomos_admin_wallets.py create --update-chainparams and rebuild nomosd to point the rule at it.")
        if s.get("timelab"):
            lab = s["timelab"]
            add("info", f"Time Lab: clock runs {lab['factor']}x",
                f"Every real second is {lab['factor']} s on chain, so a {sp:g} s block arrives about every "
                f"{sp / lab['factor']:.2g} real seconds. Ages, block times and hash rate are in chain time."
                + ("" if lab.get("retargeting") else " Difficulty is fixed (start nomosd with -retarget to retune it)."))
        if s["ibd"]:
            add("info", "Node is syncing", f"Verification {s['progress']:.1%}.")
        if s["warnings"]:
            add("warning", "Node warning", s["warnings"])
        if not [x for x in out if x["level"] in ("critical", "warning")]:
            add("good", "All clear", "The network is within every threshold this dashboard watches.")
        return out

    def loop(self):
        while True:
            try:
                snap = self.collect()
            except (RPCError, ConnectionError) as e:
                snap = {"ok": False, "error": getattr(e, "message", None) or str(e), "t": time.time()}
            except Exception as e:  # keep serving the last good page
                snap = {"ok": False, "error": f"{e.__class__.__name__}: {e}", "t": time.time()}
            with self.lock:
                if snap["ok"] or not self.snapshot.get("ok"):
                    self.snapshot = snap
                else:
                    self.snapshot = dict(self.snapshot, stale=True, error=snap["error"])
            time.sleep(self.args.interval)

    def get(self):
        with self.lock:
            return self.snapshot


class AdminWallets:
    """The only door from this dashboard to node wallets: the genesis and admin roles, nothing else."""

    def __init__(self, rpc, chain, datadir):
        self.rpc = rpc
        self.registry = nomos_wallet.admin_registry(chain, datadir)

    def _wallet(self, role):
        rec = nomos_wallet.admin_wallet(self.registry, role)
        if not rec:
            raise LookupError(role)
        return rec

    def rows(self):
        out = []
        for role, meta in nomos_wallet.ADMIN_ROLES.items():
            row = {"role": role, "label": meta["label"], "exists": False}
            rec = nomos_wallet.admin_wallet(self.registry, role)
            if rec:
                row.update(exists=True, address=rec["address"], wallet=rec["wallet"],
                           quantum_safe=bool(rec.get("quantum_safe")), created=rec.get("created"))
                try:
                    nomos_wallet.ensure_loaded(self.rpc, rec["wallet"])
                    b = self.rpc.for_wallet(rec["wallet"])("getbalances")["mine"]
                    row.update(balance=b["trusted"], immature=b["immature"], pending=b["untrusted_pending"])
                    row.update(nomos_wallet.wallet_security(self.rpc, rec["wallet"]))
                except (RPCError, ConnectionError) as e:
                    row["error"] = getattr(e, "message", None) or str(e)
            out.append(row)
        return out

    def change_passphrase(self, role, old, new):
        rec = self._wallet(role)
        nomos_wallet.ensure_loaded(self.rpc, rec["wallet"])
        if nomos_wallet.wallet_security(self.rpc, rec["wallet"])["encrypted"]:
            nomos_wallet.change_passphrase(self.rpc, rec["wallet"], old, new)
        else:
            nomos_wallet.set_passphrase(self.rpc, rec["wallet"], new)
        return nomos_wallet.passphrase_advice(new)


def make_handler(col, password, wallets=None):
    class Handler(BaseHTTPRequestHandler):
        server_version = "NomosWatch/1.0"

        def log_message(self, *a):
            pass

        def _authorized(self):
            if not password:
                return True
            hdr = self.headers.get("Authorization", "")
            if hdr.startswith("Basic "):
                try:
                    _, pw = base64.b64decode(hdr[6:]).decode().split(":", 1)
                    return hmac.compare_digest(pw, password)
                except (ValueError, UnicodeDecodeError):
                    return False
            return False

        def _send(self, code, data, ctype="application/json"):
            body = data if isinstance(data, bytes) else json.dumps(data, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if code == 401:
                self.send_header("WWW-Authenticate", 'Basic realm="Nomos Network Watch"')
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self._authorized():
                return self._send(401, {"error": "password required"})
            path = urllib.parse.urlparse(self.path).path
            if path == "/api/kpis":
                return self._send(200, col.get())
            if path == "/api/admin-wallets" and wallets:
                try:
                    return self._send(200, {"wallets": wallets.rows(), "local": self._local(),
                                            "consensus_address": (col.get().get("admin") or {}).get("address")})
                except (RPCError, ConnectionError) as e:
                    return self._send(503, {"error": getattr(e, "message", None) or str(e)})
            if path == "/":
                path = "/index.html"
            full = os.path.realpath(os.path.join(UI_DIR, path.lstrip("/")))
            if not full.startswith(os.path.realpath(UI_DIR) + os.sep) or not os.path.isfile(full):
                return self._send(404, {"error": "not found"})
            ctype = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
                     ".svg": "image/svg+xml"}.get(os.path.splitext(full)[1], "application/octet-stream")
            with open(full, "rb") as f:
                self._send(200, f.read(), ctype)

        def _local(self):
            return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

        def do_POST(self):
            if not self._authorized():
                return self._send(401, {"error": "password required"})
            # Changing a passphrase only from this computer, and only from this page (a custom
            # header and a JSON body cannot be sent cross-site without a CORS preflight we never allow).
            if not self._local():
                return self._send(403, {"error": "Passphrases can only be changed on the computer running the dashboard."})
            if self.headers.get("X-Nomos-Watch") != "1" or "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._send(403, {"error": "forbidden"})
            parts = urllib.parse.urlparse(self.path).path.strip("/").split("/")
            if not wallets or len(parts) != 4 or parts[:2] != ["api", "admin-wallets"] or parts[3] != "passphrase":
                return self._send(404, {"error": "not found"})
            role = parts[2]
            if role not in nomos_wallet.ADMIN_ROLES:
                return self._send(403, {"error": "The administrator can only manage the Genesis and Admin wallets."})
            try:
                length = min(int(self.headers.get("Content-Length") or 0), 16384)
                body = json.loads(self.rfile.read(length) or b"{}")
                advice = wallets.change_passphrase(role, body.get("old") or "", body.get("new") or "")
                return self._send(200, {"ok": True, "advice": advice})
            except LookupError:
                return self._send(404, {"error": f"There is no {role} wallet yet. Create it with launcher/nomos_admin_wallets.py create."})
            except ValueError as e:  # includes PassphraseError and bad JSON
                return self._send(400, {"error": str(e)})
            except (RPCError, ConnectionError) as e:
                return self._send(400, {"error": getattr(e, "message", None) or str(e)})

    return Handler


def main():
    ap = argparse.ArgumentParser(description="Nomos Network Watch: admin KPI dashboard")
    ap.add_argument("--chain", choices=["main", "test", "regtest"], default=os.environ.get("NOMOS_CHAIN", "main"))
    ap.add_argument("--datadir")
    ap.add_argument("--rpchost", default="127.0.0.1")
    ap.add_argument("--rpcport", type=int)
    ap.add_argument("--rpcuser")
    ap.add_argument("--rpcpassword")
    ap.add_argument("--admin-address", help="genesis/admin account (auto-detected if nomosd reports it)")
    ap.add_argument("--admin-share", type=float, default=0.20, help="expected genesis share of each block reward")
    ap.add_argument("--supply-cap", type=float, default=7_729_095_168_000,
                    help="total supply in NMS (auto-detected if nomosd reports it)")
    ap.add_argument("--target-spacing", type=float, default=15, help="target seconds per block (default 15)")
    ap.add_argument("--fee-rate", type=float, default=0.000001, help="network fee as a fraction of the amount sent")
    ap.add_argument("--max-reorg", type=int, default=240, help="finality limit in blocks, for display")
    ap.add_argument("--interval", type=float, default=5, help="seconds between refreshes")
    ap.add_argument("--slow-interval", type=float, default=60, help="seconds between UTXO-set scans")
    ap.add_argument("--bind", default="127.0.0.1", help="address to listen on (0.0.0.0 to watch from other computers)")
    ap.add_argument("--port", type=int, default=8650)
    ap.add_argument("--password", default=os.environ.get("NOMOS_WATCH_PASSWORD"),
                    help="require this password (any user name); required when --bind is not localhost")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    if args.bind not in ("127.0.0.1", "localhost", "::1") and not args.password:
        ap.error("--password is required when the dashboard listens beyond this computer")

    col = Collector(args)
    col.rpc.host = args.rpchost
    threading.Thread(target=col.loop, daemon=True).start()
    wallets = AdminWallets(col.rpc, args.chain, args.datadir)
    server = ThreadingHTTPServer((args.bind, args.port), make_handler(col, args.password, wallets))
    url = f"http://{'127.0.0.1' if args.bind in ('0.0.0.0', '::') else args.bind}:{args.port}/"
    print(f"Nomos Network Watch: {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
