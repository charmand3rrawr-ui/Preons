#!/usr/bin/env python3
"""Nomos GPU miner (OpenCL).

Mines Nomos blocks on any OpenCL device: NVIDIA, AMD and Intel graphics
cards, and also CPUs when an OpenCL CPU driver (such as PoCL) is installed.
It asks a running nomosd for work with `getblocktemplate`, searches nonces
on the device with the Themis-1568 kernel, double-checks each solution in
Python and sends it back with `submitblock`.

Examples:
  python3 nomos_gpu_miner.py --list-devices
  python3 nomos_gpu_miner.py --self-test
  python3 nomos_gpu_miner.py --chain regtest --address rnms1q...
  python3 nomos_gpu_miner.py --chain test --address tnms1q... --device 0:0
"""

import argparse
import base64
import hashlib
import json
import os
import struct
import sys
import time
import urllib.request

import numpy as np
import pyopencl as cl

import themis1568 as ref

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORTS = {"main": 7332, "test": 17332, "regtest": 17443}
CHAIN_SUBDIR = {"main": "", "test": "testnet", "regtest": "regtest"}
COINBASE_TAG = b"/Nomos GPU miner/"


# ---------------------------------------------------------------- RPC

class RPC:
    def __init__(self, url, user, password):
        self.url = url
        self.auth = base64.b64encode(f"{user}:{password}".encode()).decode()
        self.n = 0

    def __call__(self, method, *params):
        self.n += 1
        body = json.dumps({"jsonrpc": "1.0", "id": self.n, "method": method, "params": list(params)}).encode()
        req = urllib.request.Request(self.url, body, {"Authorization": "Basic " + self.auth,
                                                      "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                reply = json.load(r)
        except urllib.error.HTTPError as e:
            reply = json.load(e)
        if reply.get("error"):
            raise RuntimeError(f"{method}: {reply['error'].get('message')}")
        return reply["result"]


def default_datadir():
    if sys.platform == "win32":
        return os.path.join(os.environ.get("APPDATA", ""), "Nomos")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/Nomos")
    return os.path.expanduser("~/.nomos")


def make_rpc(args):
    port = args.rpcport or DEFAULT_PORTS[args.chain]
    url = f"http://{args.rpchost}:{port}/"
    if args.rpcuser:
        return RPC(url, args.rpcuser, args.rpcpassword or "")
    cookie = os.path.join(args.datadir or default_datadir(), CHAIN_SUBDIR[args.chain], ".cookie")
    try:
        user, password = open(cookie).read().strip().split(":", 1)
    except OSError:
        sys.exit(f"Could not read {cookie}. Is nomosd running? Or pass --rpcuser/--rpcpassword.")
    return RPC(url, user, password)


# ------------------------------------------------------- serialization

def sha256d(b):
    return hashlib.sha256(hashlib.sha256(b).digest()).digest()


def varint(n):
    if n < 0xfd:
        return bytes([n])
    if n <= 0xffff:
        return b"\xfd" + struct.pack("<H", n)
    if n <= 0xffffffff:
        return b"\xfe" + struct.pack("<I", n)
    return b"\xff" + struct.pack("<Q", n)


def push_data(b):
    assert len(b) < 76
    return bytes([len(b)]) + b


def script_num(n):
    """Matches CScript() << n, which BIP34 compares the coinbase against."""
    if n == 0:
        return b"\x00"
    if 1 <= n <= 16:
        return bytes([0x50 + n])
    out = bytearray()
    while n:
        out.append(n & 0xff)
        n >>= 8
    if out[-1] & 0x80:
        out.append(0)
    return push_data(bytes(out))


def make_coinbase(height, value, script_pubkey, extranonce, witness_commitment, admin_script=None, admin_amount=0):
    script_sig = script_num(height) + push_data(struct.pack("<Q", extranonce)) + push_data(COINBASE_TAG)
    # Nomos consensus: 20% of the reward goes to the chain's fixed admin script.
    outs = [struct.pack("<q", value - admin_amount) + varint(len(script_pubkey)) + script_pubkey]
    if admin_script:
        outs.append(struct.pack("<q", admin_amount) + varint(len(admin_script)) + admin_script)
    if witness_commitment:
        outs.append(struct.pack("<q", 0) + varint(len(witness_commitment)) + witness_commitment)
    body_in = b"\x01" + b"\x00" * 32 + b"\xff\xff\xff\xff" + varint(len(script_sig)) + script_sig + b"\xff\xff\xff\xff"
    body_out = varint(len(outs)) + b"".join(outs)
    version, locktime = struct.pack("<i", 1), struct.pack("<I", 0)
    stripped = version + body_in + body_out + locktime
    if witness_commitment:
        # Witness reserved value: one 32-byte zero item.
        full = version + b"\x00\x01" + body_in + body_out + b"\x01\x20" + b"\x00" * 32 + locktime
    else:
        full = stripped
    return stripped, full


def merkle_root(hashes):
    layer = list(hashes)
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        layer = [sha256d(layer[i] + layer[i + 1]) for i in range(0, len(layer), 2)]
    return layer[0]


def bits_to_target(bits):
    exp, mant = bits >> 24, bits & 0x007fffff
    return mant << (8 * (exp - 3)) if exp > 3 else mant >> (8 * (3 - exp))


class Job:
    def __init__(self, tmpl, script_pubkey, extranonce):
        self.tmpl = tmpl
        self.height = tmpl["height"]
        wc = tmpl.get("default_witness_commitment")
        admin_script = bytes.fromhex(tmpl["nomos_admin_script"]) if tmpl.get("nomos_admin_script") else None
        self.admin_amount = tmpl.get("nomos_admin_amount", 0) if admin_script else 0
        self.miner_amount = tmpl["coinbasevalue"] - self.admin_amount
        stripped, self.coinbase = make_coinbase(self.height, tmpl["coinbasevalue"], script_pubkey,
                                                extranonce, bytes.fromhex(wc) if wc else None,
                                                admin_script, self.admin_amount)
        txids = [sha256d(stripped)] + [bytes.fromhex(t["txid"])[::-1] for t in tmpl["transactions"]]
        self.bits = int(tmpl["bits"], 16)
        self.target = bits_to_target(self.bits)
        self.header76 = (struct.pack("<i", tmpl["version"]) + bytes.fromhex(tmpl["previousblockhash"])[::-1]
                         + merkle_root(txids) + struct.pack("<II", tmpl["curtime"], self.bits))

    def header(self, nonce):
        return self.header76 + struct.pack("<I", nonce)

    def kernel_job(self):
        h = self.header(0)
        tail = ref.words(h[64:80])
        tgt = [(self.target >> (32 * i)) & 0xffffffff for i in range(8)]
        return np.array(ref.header_midstate(h) + tail + ref.COMPRESS_KEY + tgt, dtype=np.uint32)

    def block_hex(self, nonce):
        txs = [self.coinbase] + [bytes.fromhex(t["data"]) for t in self.tmpl["transactions"]]
        return (self.header(nonce) + varint(len(txs)) + b"".join(txs)).hex()


# -------------------------------------------------------------- OpenCL

def list_devices():
    for pi, p in enumerate(cl.get_platforms()):
        for di, d in enumerate(p.get_devices()):
            kind = cl.device_type.to_string(d.type)
            print(f"  {pi}:{di}  [{kind}] {d.name.strip()}  ({p.name.strip()})")


def pick_device(spec):
    platforms = cl.get_platforms()
    if spec:
        pi, di = (int(x) for x in spec.split(":"))
        return platforms[pi].get_devices()[di]
    devices = [d for p in platforms for d in p.get_devices()]
    gpus = [d for d in devices if d.type & cl.device_type.GPU]
    return (gpus or devices)[0]


class Engine:
    def __init__(self, device):
        self.device = device
        self.ctx = cl.Context([device])
        self.queue = cl.CommandQueue(self.ctx)
        src = open(os.path.join(HERE, "themis1568.cl")).read()
        self.prog = cl.Program(self.ctx, src).build()
        self.search_k = cl.Kernel(self.prog, "search")
        self.hash_k = cl.Kernel(self.prog, "hash_only")
        mf = cl.mem_flags
        self.job_buf = cl.Buffer(self.ctx, mf.READ_ONLY, 40 * 4)
        self.res_buf = cl.Buffer(self.ctx, mf.READ_WRITE, 8)

    def set_job(self, job_words):
        cl.enqueue_copy(self.queue, self.job_buf, job_words)

    def search(self, nonce_base, count):
        res = np.zeros(2, dtype=np.uint32)
        cl.enqueue_copy(self.queue, self.res_buf, res)
        self.search_k(self.queue, (count,), None, self.job_buf, np.uint32(nonce_base), self.res_buf)
        cl.enqueue_copy(self.queue, res, self.res_buf)
        return int(res[1]) if res[0] else None

    def hashes(self, nonce_base, count):
        out = np.zeros(count * 8, dtype=np.uint32)
        out_buf = cl.Buffer(self.ctx, cl.mem_flags.WRITE_ONLY, out.nbytes)
        self.hash_k(self.queue, (count,), None, self.job_buf, np.uint32(nonce_base), out_buf)
        cl.enqueue_copy(self.queue, out, out_buf)
        return [out[i * 8:(i + 1) * 8].tobytes() for i in range(count)]


def self_test(engine):
    print("Checking the device kernel against the reference implementation...")
    for trial in range(4):
        header76 = os.urandom(76)
        job = Job.__new__(Job)
        job.header76, job.target = header76, (1 << 256) - 1
        engine.set_job(job.kernel_job())
        base = int.from_bytes(os.urandom(4), "little") & 0xffff0000
        got = engine.hashes(base, 8)
        for i, h in enumerate(got):
            want = ref.pow_hash(header76 + struct.pack("<I", base + i))
            if h != want:
                sys.exit(f"MISMATCH at trial {trial} nonce {base + i}: {h.hex()} != {want.hex()}")
    print("OK: device output matches Themis-1568 exactly (32 hashes checked).")


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description="Nomos Themis-1568 OpenCL miner")
    ap.add_argument("--chain", choices=["main", "test", "regtest"], default="regtest")
    ap.add_argument("--address", help="Nomos address that receives the block rewards")
    ap.add_argument("--rpchost", default="127.0.0.1")
    ap.add_argument("--rpcport", type=int)
    ap.add_argument("--rpcuser")
    ap.add_argument("--rpcpassword")
    ap.add_argument("--datadir", help="nomosd data directory, used to find the RPC cookie")
    ap.add_argument("--device", help="OpenCL device as platform:device (see --list-devices)")
    ap.add_argument("--batch", type=int, default=1 << 22, help="nonces per kernel launch (default 4194304)")
    ap.add_argument("--blocks", type=int, default=0, help="stop after this many blocks (0 = run forever)")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    args = ap.parse_args()

    if args.list_devices:
        list_devices()
        return
    engine = Engine(pick_device(args.device))
    print(f"Device: {engine.device.name.strip()}")
    if args.self_test:
        self_test(engine)
        return
    if not args.address:
        ap.error("--address is required for mining")

    rpc = make_rpc(args)
    info = rpc("validateaddress", args.address)
    if not info.get("isvalid"):
        sys.exit(f"{args.address} is not a valid address for the {args.chain} chain")
    script_pubkey = bytes.fromhex(info["scriptPubKey"])
    self_test(engine)

    found = 0
    extranonce = int.from_bytes(os.urandom(4), "little") << 32
    while True:
        tmpl = rpc("getblocktemplate", {"rules": ["segwit", "mweb"]})
        extranonce += 1
        job = Job(tmpl, script_pubkey, extranonce)
        engine.set_job(job.kernel_job())
        print(f"New work: height {job.height}, difficulty bits {tmpl['bits']}, {len(tmpl['transactions'])} transactions")
        nonce, started, hashed, last_check = 0, time.time(), 0, time.time()
        solved = None
        while nonce < 1 << 32:
            count = min(args.batch, (1 << 32) - nonce)
            solved = engine.search(nonce, count)
            hashed += count
            nonce += count
            if solved is not None:
                break
            if time.time() - last_check > 5:
                last_check = time.time()
                rate = hashed / max(time.time() - started, 1e-9)
                print(f"  {rate / 1e6:8.2f} MH/s")
                if rpc("getbestblockhash") != tmpl["previousblockhash"]:
                    break  # someone else found a block; get new work
        if solved is None:
            continue
        pow_le = ref.pow_hash(job.header(solved))
        if int.from_bytes(pow_le, "little") > job.target:
            print(f"  device reported nonce {solved} but it does not meet the target; skipping")
            continue
        result = rpc("submitblock", job.block_hex(solved))
        block_hash = sha256d(job.header(solved))[::-1].hex()
        if result is None:
            found += 1
            print(f"  BLOCK FOUND at height {job.height}: {block_hash}  (pow {pow_le[::-1].hex()[:16]}...)")
            print(f"    reward: {job.miner_amount / 1e8:.8f} NMS to you, {job.admin_amount / 1e8:.8f} NMS to the admin account")
            if args.blocks and found >= args.blocks:
                return
        else:
            print(f"  block rejected by node: {result}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
