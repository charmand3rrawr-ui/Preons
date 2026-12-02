#!/usr/bin/env python3
"""Nomos Sherpa: one-click wallet + GPU mining launcher.

Double-click the start file for your system (Start Nomos Miner.bat on
Windows, Start Nomos Miner.command on macOS, start-nomos-miner.sh on Linux)
or run:

    python3 nomos_launcher.py                 # main network
    python3 nomos_launcher.py --chain test    # test network
    python3 nomos_launcher.py --chain regtest # private practice chain

It walks the four camps of the climb on its own, and shows each one in a
guide page that opens in your browser:

  1. Base camp:   finds a running nomosd, or starts one, and waits until it is ready.
  2. Pack:        registers a random wallet (checked against existing wallets
                  and the ledger first) unless you already have one.
  3. Gear check:  detects your graphics cards through OpenCL and picks the best.
  4. Summit push: starts the GPU miner, paying rewards to your wallet.

The page also holds the wallet network: create more wallets, see balances
and send NMS between wallets or to any address, and a "Connect MetaMask"
card that uses the Nomos MetaMask Snap (contrib/nomos/metamask-snap).

Standard library only. The GPU miner's own packages (pyopencl, numpy) are
installed automatically into a private environment the first time.
"""

import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gpu_detect  # noqa: E402
import nomos_metamask  # noqa: E402
import nomos_wallet  # noqa: E402
from nomos_rpc import CHAIN_FLAG, CHAIN_SUBDIR, RPC, RPCError, default_datadir  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
MINER_DIR = os.path.join(HERE, "..", "gpu-miner")
UI_DIR = os.path.join(HERE, "ui")
FEE_RATE = Decimal("0.000001")      # 0.0001% of the amount sent
ADMIN_SHARE = Decimal("0.20")       # share of each block reward credited to the genesis account
EXE = ".exe" if sys.platform == "win32" else ""

STEPS = [("node", "Base camp", "Connect to the Nomos network"),
         ("wallet", "Pack your wallet", "A new random wallet, checked for uniqueness"),
         ("gear", "Gear check", "Find the best graphics card"),
         ("mine", "Summit push", "Mine Nomos and earn rewards")]


class Launcher:
    def __init__(self, args):
        self.args = args
        self.chain = args.chain
        self.datadir = args.datadir
        self.rpc = RPC(args.chain, port=args.rpcport, user=args.rpcuser, password=args.rpcpassword,
                       datadir=args.datadir, timeout=60)
        self.registry = nomos_wallet.Registry(args.chain, args.datadir)
        self.lock = threading.RLock()
        self.steps = {k: {"key": k, "title": t, "subtitle": s, "status": "pending", "detail": ""} for k, t, s in STEPS}
        self.journal = collections.deque(maxlen=200)
        self.miner_log = collections.deque(maxlen=200)
        self.node_proc = None
        self.started_node = False
        self.miner_proc = None
        self.mining_wallet = None
        self.gpu = None
        self.miner = self._fresh_miner_stats()
        self.python_for_miner = None
        self.climbing = False
        self.backup_notice = None  # private key of an auto-created wallet, shown once

    # ------------------------------------------------------------ helpers

    def say(self, text, tone="info"):
        with self.lock:
            self.journal.append({"t": time.time(), "text": text, "tone": tone})
        print(f"[sherpa] {text}", flush=True)

    def set_step(self, key, status, detail=""):
        with self.lock:
            self.steps[key]["status"] = status
            self.steps[key]["detail"] = detail

    @staticmethod
    def _fresh_miner_stats():
        return {"running": False, "device": None, "hashrate": 0.0, "blocks": 0, "rejected": 0,
                "height": None, "started": None, "last_block": None, "self_test": None, "exit": None}

    # ------------------------------------------------------- 1. the node

    def find_nomosd(self):
        if self.args.nomosd:
            return self.args.nomosd
        for cand in (os.path.join(REPO, "src", "nomosd" + EXE), os.path.join(HERE, "nomosd" + EXE)):
            if os.path.isfile(cand):
                return cand
        return shutil.which("nomosd")

    def ensure_node(self):
        self.set_step("node", "active", "Looking for your Nomos node...")
        if not self.rpc.alive():
            exe = self.find_nomosd()
            if not exe:
                raise RuntimeError("nomosd was not found. Build Nomos (see doc/build-*.md) or pass --nomosd PATH.")
            cmd = [exe] + CHAIN_FLAG[self.chain] + ["-server"]
            if self.datadir:
                os.makedirs(self.datadir, exist_ok=True)
                cmd.append(f"-datadir={self.datadir}")
            if self.args.rpcport:
                cmd.append(f"-rpcport={self.args.rpcport}")
            cmd += self.args.node_arg or []
            self.say(f"Starting the Nomos node ({os.path.basename(exe)} on the {self.chain} network).")
            flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
            logf = open(os.path.join(self.registry_dir(), "nomosd-launcher.log"), "ab")
            self.node_proc = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT, creationflags=flags)
            self.started_node = True
        deadline = time.time() + 300
        while True:
            try:
                info = self.rpc("getblockchaininfo")
                break
            except ConnectionError:
                pass
            except RPCError as e:
                if e.code != -28:  # -28 = still warming up
                    raise
                self.set_step("node", "active", f"Node warming up: {e.message}")
            if self.node_proc and self.node_proc.poll() is not None:
                raise RuntimeError(f"nomosd exited with code {self.node_proc.returncode}; see nomosd-launcher.log")
            if time.time() > deadline:
                raise RuntimeError("nomosd did not become ready within 5 minutes")
            time.sleep(1)
        peers = self.rpc("getconnectioncount")
        self.set_step("node", "done", f"{self.chain} network, height {info['blocks']}, {peers} peer(s)")
        self.say(f"Base camp reached: block height {info['blocks']}, {peers} peer(s).", "good")
        if self.chain != "regtest" and peers == 0:
            self.say("No peers yet. Mining starts once your node connects to another Nomos node "
                     "(add -addnode=<ip> with --node-arg if needed).", "warn")

    def registry_dir(self):
        return os.path.dirname(self.registry.path)

    # ---------------------------------------------------- 2. the wallet

    def ensure_wallet(self):
        self.set_step("wallet", "active", "Checking your wallets...")
        nomos_wallet.upgrade_to_quantum_safe(self.rpc, self.registry, log=lambda m: self.say(m.strip(), "good"))
        wallets = self.registry.load()
        pick = None
        if self.args.wallet:
            pick = next((w for w in wallets if self.args.wallet in (w["wallet"], w["label"], w["address"], w.get("classic_address"))), None)
            if not pick:
                raise RuntimeError(f"No registered wallet named {self.args.wallet}")
        elif wallets:
            pick = next((w for w in wallets if w.get("mining")), wallets[0])
        if pick:
            nomos_wallet.ensure_loaded(self.rpc, pick["wallet"])
            self.say(f"Using your wallet '{pick['label']}' ({pick['address']}).", "good")
        else:
            self.say("No wallet yet. Generating a random one and checking it against every known wallet and the ledger.")
            pick, wif, checks = nomos_wallet.register_new_wallet(
                self.rpc, self.registry, "Summit miner", log=lambda m: self.say(m.strip()))
            with self.lock:
                self.backup_notice = {"label": pick["label"], "address": pick["address"], "wif": wif}
            self.say("Wallet registered. Write down its private key from the backup card; it is shown only once.", "warn")
        for w in self.registry.load():
            try:
                nomos_wallet.ensure_loaded(self.rpc, w["wallet"])
            except RPCError as e:
                self.say(f"Could not load wallet {w['wallet']}: {e.message}", "warn")
        self.mining_wallet = pick
        self.set_step("wallet", "done", f"{pick['label']}: {pick['address']}")

    # ------------------------------------------------------- 3. the gear

    def miner_python(self):
        """A Python that has pyopencl + numpy, installing them privately if needed."""
        if self.python_for_miner:
            return self.python_for_miner
        probe = "import pyopencl, numpy"
        if subprocess.run([sys.executable, "-c", probe], capture_output=True).returncode == 0:
            self.python_for_miner = sys.executable
            return sys.executable
        venv = os.path.join(default_datadir() if not self.datadir else self.datadir, "sherpa-venv")
        vpy = os.path.join(venv, "Scripts", "python.exe") if sys.platform == "win32" else os.path.join(venv, "bin", "python")
        if not os.path.exists(vpy) or subprocess.run([vpy, "-c", probe], capture_output=True).returncode != 0:
            self.say("Packing the miner's gear: installing pyopencl and numpy (first run only, about a minute).")
            if not os.path.exists(vpy):
                r = subprocess.run([sys.executable, "-m", "venv", venv], capture_output=True, text=True)
                if r.returncode != 0:
                    raise RuntimeError("Could not create a Python environment for the miner: " + r.stderr.strip()[-300:])
            req = os.path.join(MINER_DIR, "requirements.txt")
            r = subprocess.run([vpy, "-m", "pip", "install", "-q", "-r", req], capture_output=True, text=True)
            if r.returncode != 0:
                raise RuntimeError("Installing pyopencl failed: " + (r.stderr or r.stdout).strip()[-400:])
        self.python_for_miner = vpy
        return vpy

    def ensure_gear(self):
        self.set_step("gear", "active", "Looking for graphics cards...")
        py = self.miner_python()
        if py == sys.executable:
            info = gpu_detect.detect()
        else:  # pyopencl lives in the private environment: run the detector there
            out = subprocess.run([py, os.path.join(HERE, "gpu_detect.py")], capture_output=True, text=True, timeout=60)
            info = json.loads(out.stdout or "{}") if out.returncode == 0 else gpu_detect.detect()
        if self.args.device:
            chosen = next((d for d in info["opencl"] if d["id"] == self.args.device), None)
            if chosen:
                info["best"] = chosen
        with self.lock:
            self.gpu = info
        best = info.get("best")
        if not best:
            raise RuntimeError("No OpenCL device found. " + (info.get("advice") or ""))
        mem = f", {best['memory_mb'] // 1024} GB" if best.get("memory_mb", 0) >= 1024 else ""
        self.set_step("gear", "done", f"{best['name']} ({best['kind']}{mem}, {best['compute_units']} compute units)")
        self.say(f"Gear check passed: {best['name']} on {best['platform']}.", "good")
        if info.get("advice"):
            self.say(info["advice"], "warn")

    # ------------------------------------------------------ 4. the climb

    def start_mining(self):
        with self.lock:
            if self.miner_proc and self.miner_proc.poll() is None:
                return
        if not (self.mining_wallet and self.gpu and self.gpu.get("best")):
            raise RuntimeError("Finish the earlier camps first")
        self.set_step("mine", "active", "Starting the miner...")
        cmd = [self.miner_python(), "-u", os.path.join(MINER_DIR, "nomos_gpu_miner.py"),
               "--chain", self.chain, "--address", self.mining_wallet["address"],
               "--device", self.gpu["best"]["id"]]
        if self.datadir:
            cmd += ["--datadir", self.datadir]
        if self.args.rpcport:
            cmd += ["--rpcport", str(self.args.rpcport)]
        if self.args.rpcuser:
            cmd += ["--rpcuser", self.args.rpcuser, "--rpcpassword", self.args.rpcpassword or ""]
        if self.args.batch:
            cmd += ["--batch", str(self.args.batch)]
        self.say(f"Summit push: mining to {self.mining_wallet['label']} on {self.gpu['best']['name']}.", "good")
        proc = subprocess.Popen(cmd, cwd=MINER_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, bufsize=1)
        with self.lock:
            self.miner_proc = proc
            self.miner = self._fresh_miner_stats()
            self.miner.update(running=True, started=time.time())
        threading.Thread(target=self._read_miner, args=(proc,), daemon=True).start()

    def _read_miner(self, proc):
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            with self.lock:
                self.miner_log.append({"t": time.time(), "text": line})
                m = self.miner
                if line.startswith("Device:"):
                    m["device"] = line.split(":", 1)[1].strip()
                elif "OK: device output matches" in line:
                    m["self_test"] = "passed"
                    if not m["blocks"]:
                        self.set_step("mine", "active", "Self-test passed, searching for blocks")
                elif "MISMATCH" in line:
                    m["self_test"] = "failed"
                elif (r := re.search(r"([\d.]+)\s+MH/s", line)):
                    m["hashrate"] = float(r.group(1)) * 1e6
                elif (r := re.search(r"New work: height (\d+)", line)):
                    m["height"] = int(r.group(1))
                elif (r := re.search(r"BLOCK FOUND at height (\d+): (\w+)", line)):
                    m["blocks"] += 1
                    m["last_block"] = {"height": int(r.group(1)), "hash": r.group(2), "t": time.time()}
                    self.steps["mine"].update(status="done", detail=f"{m['blocks']} block(s) found, still mining")
                    self.journal.append({"t": time.time(), "tone": "good",
                                         "text": f"Block {r.group(1)} found! Reward on its way to your wallet."})
                elif "rejected" in line:
                    m["rejected"] += 1
        code = proc.wait()
        with self.lock:
            if proc is self.miner_proc:
                self.miner["running"] = False
                self.miner["exit"] = code
                if code not in (0, -2, -15, 1) or self.miner.get("self_test") == "failed":
                    self.set_step("mine", "error", f"Miner stopped (exit code {code}). See the miner log.")
                else:
                    self.set_step("mine", "pending" if code in (-15, -2) else "error",
                                  "Miner paused" if code in (-15, -2) else f"Miner stopped (exit code {code})")
        self.say(f"Miner stopped (exit code {code}).", "warn" if code else "info")

    def stop_mining(self):
        with self.lock:
            proc = self.miner_proc
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()

    def climb(self):
        """Run the four camps in order. Safe to call again after an error."""
        with self.lock:
            if self.climbing:
                return
            self.climbing = True
        try:
            for key, fn in (("node", self.ensure_node), ("wallet", self.ensure_wallet),
                            ("gear", self.ensure_gear), ("mine", self.start_mining)):
                if key != "mine" and self.steps[key]["status"] == "done":
                    continue
                try:
                    fn()
                except Exception as e:  # report and stop the climb at this camp
                    msg = getattr(e, "message", None) or str(e)
                    self.set_step(key, "error", msg)
                    self.say(f"Stopped at {self.steps[key]['title']}: {msg}", "bad")
                    return
        finally:
            with self.lock:
                self.climbing = False

    # ------------------------------------------------- the wallet network

    def wallet_rows(self):
        rows = []
        for w in self.registry.load():
            row = dict(w, balance=None, immature=None, pending=None)
            try:
                b = self.rpc.for_wallet(w["wallet"])("getbalances")["mine"]
                row.update(balance=b["trusted"], pending=b["untrusted_pending"], immature=b["immature"])
                row.update(nomos_wallet.wallet_security(self.rpc, w["wallet"]))
            except (RPCError, ConnectionError) as e:
                row["error"] = getattr(e, "message", str(e))
            row["mining"] = bool(self.mining_wallet and self.mining_wallet["wallet"] == w["wallet"])
            rows.append(row)
        return rows

    def history(self, wallet_name):
        if not self.registry.find(wallet_name):
            raise ValueError("Unknown wallet")
        txs = self.rpc.for_wallet(wallet_name)("listtransactions", "*", 30)
        return [{k: t.get(k) for k in ("category", "amount", "fee", "confirmations", "txid", "address", "time")}
                for t in reversed(txs)]

    def send(self, from_wallet, to, amount, passphrase=None):
        if not self.registry.find(from_wallet):
            raise ValueError("Unknown wallet")
        try:
            amt = Decimal(str(amount))
        except InvalidOperation:
            raise ValueError("Amount must be a number")
        if amt <= 0:
            raise ValueError("Amount must be positive")
        to = to.strip()
        target = self.registry.find(to)
        if target:
            to = target["address"]
        info = self.rpc("validateaddress", to)
        if not info.get("isvalid"):
            raise ValueError(f"That is not a valid {self.chain} Nomos address")
        with nomos_wallet.unlocked(self.rpc, from_wallet, passphrase, seconds=30):
            txid = self.rpc.for_wallet(from_wallet)("sendtoaddress", to, float(amt))
        self.say(f"Sent {amt} NMS from {from_wallet} to {to[:14]}... (tx {txid[:12]}...)", "good")
        return txid

    def change_passphrase(self, wallet_name, old, new):
        """Set a wallet's first passphrase, or replace its passphrase (the current one is required)."""
        rec = self.registry.find(wallet_name)
        if not rec:
            raise ValueError("Unknown wallet")
        if nomos_wallet.wallet_security(self.rpc, wallet_name)["encrypted"]:
            nomos_wallet.change_passphrase(self.rpc, wallet_name, old, new)
            self.say(f"Passphrase changed for '{rec['label']}'.", "good")
        else:
            nomos_wallet.set_passphrase(self.rpc, wallet_name, new)
            self.say(f"'{rec['label']}' is now protected by a passphrase. Mining into it keeps working; "
                     "sending from it will ask for the passphrase.", "good")
        return nomos_wallet.passphrase_advice(new)

    def set_mining_wallet(self, name):
        rec = self.registry.find(name)
        if not rec:
            raise ValueError("Unknown wallet")
        wallets = self.registry.load()
        for w in wallets:
            w["mining"] = w["wallet"] == name
        self.registry.save(wallets)
        self.mining_wallet = rec
        self.set_step("wallet", "done", f"{rec['label']}: {rec['address']}")
        was_running = self.miner_proc and self.miner_proc.poll() is None
        if was_running:
            self.stop_mining()
            self.start_mining()

    def state(self):
        node = None
        fee_rate, admin_share = FEE_RATE, ADMIN_SHARE
        try:
            bc = self.rpc("getblockchaininfo")
            node = {"chain": bc["chain"], "height": bc["blocks"], "headers": bc["headers"],
                    "progress": bc["verificationprogress"], "difficulty": bc["difficulty"],
                    "peers": self.rpc("getconnectioncount")}
            rules = bc.get("nomos") or {}
            if rules.get("fee_percent") is not None:
                fee_rate = Decimal(str(rules["fee_percent"])) / 100
            if rules.get("admin_share_percent") is not None:
                admin_share = Decimal(str(rules["admin_share_percent"])) / 100
        except (RPCError, ConnectionError):
            pass
        with self.lock:
            m = dict(self.miner)
            if m["running"] and m["started"]:
                m["uptime"] = time.time() - m["started"]
            return {"chain": self.chain, "steps": [self.steps[k] for k, _, _ in STEPS],
                    "journal": list(self.journal)[-40:], "miner": m, "miner_log": list(self.miner_log)[-60:],
                    "node": node, "gpu": self.gpu, "climbing": self.climbing,
                    "mining_wallet": self.mining_wallet, "backup": self.backup_notice,
                    "fee_rate": str(fee_rate), "admin_share": str(admin_share),
                    "metamask_snap": self.args.metamask_snap}

    def shutdown(self):
        self.stop_mining()
        if self.started_node and not self.args.keep_node:
            self.say("Stopping the node this launcher started.")
            try:
                self.rpc("stop")
                if self.node_proc:
                    self.node_proc.wait(60)
            except Exception:
                pass


# ----------------------------------------------------------- web server

def make_handler(app, token):
    allowed_hosts = None

    class Handler(BaseHTTPRequestHandler):
        server_version = "NomosSherpa/1.0"

        def log_message(self, *a):
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost", "[::1]")

        def _send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "forbidden host"})
            path = urllib.parse.urlparse(self.path).path
            try:
                if path == "/api/state":
                    return self._send(200, app.state())
                if path == "/api/wallets":
                    return self._send(200, app.wallet_rows())
                if path.startswith("/api/history/"):
                    return self._send(200, app.history(urllib.parse.unquote(path[len("/api/history/"):])))
            except ValueError as e:
                return self._send(404, {"error": str(e)})
            except (RPCError, ConnectionError) as e:
                return self._send(503, {"error": getattr(e, "message", str(e))})
            if path.startswith("/snap/"):
                f = nomos_metamask.snap_file(path[len("/snap/"):])
                if not f:
                    return self._send(404, {"error": "not found"})
                return self._send(200, f[0], f[1])
            if path == "/":
                path = "/index.html"
            full = os.path.realpath(os.path.join(UI_DIR, path.lstrip("/")))
            if not full.startswith(os.path.realpath(UI_DIR) + os.sep) or not os.path.isfile(full):
                return self._send(404, {"error": "not found"})
            ctype = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
                     ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon"}.get(
                os.path.splitext(full)[1], "application/octet-stream")
            with open(full, "rb") as f:
                body = f.read()
            if full.endswith("index.html"):
                body = body.replace(b"__SHERPA_TOKEN__", token.encode())
            self._send(200, body, ctype)

        def do_POST(self):
            # Only the guide page (which carries the per-run token) may change anything.
            if not self._host_ok() or self.headers.get("X-Sherpa-Token") != token:
                return self._send(403, {"error": "forbidden"})
            path = urllib.parse.urlparse(self.path).path
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                if path == "/api/climb":
                    threading.Thread(target=app.climb, daemon=True).start()
                    return self._send(200, {"ok": True})
                if path == "/api/mining/stop":
                    app.stop_mining()
                    return self._send(200, {"ok": True})
                if path == "/api/mining/start":
                    app.start_mining()
                    return self._send(200, {"ok": True})
                if path == "/api/wallets":
                    label = (body.get("label") or "").strip()[:40] or "My wallet"
                    passphrase = body.get("passphrase") or None
                    log = []
                    rec, wif, checks = nomos_wallet.register_new_wallet(app.rpc, app.registry, label, log=log.append,
                                                                        passphrase=passphrase)
                    app.say(f"New wallet '{label}' registered: {rec['address']}", "good")
                    return self._send(200, {"wallet": rec, "wif": wif, "log": log,
                                            "advice": passphrase and nomos_wallet.passphrase_advice(passphrase),
                                            "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks]})
                if path == "/api/wallets/passphrase":
                    advice = app.change_passphrase(body.get("wallet", ""), body.get("old") or "", body.get("new") or "")
                    return self._send(200, {"ok": True, "advice": advice})
                if path == "/api/wallets/mining":
                    app.set_mining_wallet(body.get("wallet", ""))
                    return self._send(200, {"ok": True})
                if path == "/api/backup/dismiss":
                    with app.lock:
                        app.backup_notice = None
                    return self._send(200, {"ok": True})
                if path == "/api/send":
                    txid = app.send(body.get("from", ""), body.get("to", ""), body.get("amount", ""),
                                    body.get("passphrase") or None)
                    return self._send(200, {"txid": txid})
                if path == "/api/metamask/coins":
                    return self._send(200, nomos_metamask.coins(app.rpc, body.get("addresses")))
                if path == "/api/metamask/broadcast":
                    txid = nomos_metamask.broadcast(app.rpc, body.get("hex"))
                    app.say(f"Sent a MetaMask payment: tx {txid[:12]}...", "good")
                    return self._send(200, {"txid": txid})
                return self._send(404, {"error": "not found"})
            except ValueError as e:
                return self._send(400, {"error": str(e)})
            except (RPCError, ConnectionError, RuntimeError) as e:
                return self._send(400, {"error": getattr(e, "message", None) or str(e)})

    return Handler


def main():
    ap = argparse.ArgumentParser(description="Nomos Sherpa: one-click wallet and GPU mining")
    ap.add_argument("--chain", choices=["main", "test", "regtest"], default=os.environ.get("NOMOS_CHAIN", "main"))
    ap.add_argument("--datadir", help="nomosd data directory (default: the standard Nomos folder)")
    ap.add_argument("--nomosd", help="path to nomosd if it is not in the repo's src/ folder or on PATH")
    ap.add_argument("--node-arg", action="append", help="extra nomosd option, e.g. --node-arg=-addnode=1.2.3.4")
    ap.add_argument("--rpcport", type=int)
    ap.add_argument("--rpcuser")
    ap.add_argument("--rpcpassword")
    ap.add_argument("--wallet", help="registered wallet to mine to (default: your first wallet)")
    ap.add_argument("--device", help="OpenCL device platform:device (default: best detected)")
    ap.add_argument("--batch", type=int, help="nonces per GPU launch, passed to the miner")
    ap.add_argument("--port", type=int, default=8640, help="guide page port (default 8640)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the guide page")
    ap.add_argument("--no-auto", action="store_true", help="wait for the Start button instead of climbing at once")
    ap.add_argument("--keep-node", action="store_true", help="leave nomosd running when the launcher exits")
    ap.add_argument("--metamask-snap", default=os.environ.get("NOMOS_METAMASK_SNAP", "local"),
                    help='Snap ID for "Connect MetaMask": "local" (default; MetaMask Flask installs the Snap '
                         'from this page) or e.g. npm:@nomos-themis/metamask-snap once it is published')
    args = ap.parse_args()

    app = Launcher(args)
    token = os.urandom(16).hex()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(app, token))
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Nomos Sherpa guide: {url}  (Ctrl+C to stop)", flush=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if not args.no_browser:
        webbrowser.open(url)
    if not args.no_auto:
        threading.Thread(target=app.climb, daemon=True).start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nHeading down the mountain...")
    finally:
        app.shutdown()
        server.shutdown()


if __name__ == "__main__":
    main()
