#!/usr/bin/env python3
"""Offline tests for the wallet network (no nomosd needed): python3 test_wallet.py"""

import os
import tempfile
import unittest

import nomos_wallet as w
from nomos_rpc import RPCError


class FakeRPC:
    """Stands in for nomosd: a ledger of used addresses and node wallets."""

    def __init__(self, used=(), owned=None):
        self.used, self.owned, self.wallets, self.imported = set(used), dict(owned or {}), list((owned or {}).keys()), []
        self.wallet = None

    def for_wallet(self, name):
        sub = FakeRPC()
        sub.__dict__ = dict(self.__dict__)
        sub.wallet, sub.parent = name, self
        return sub

    def __call__(self, method, *p):
        root = getattr(self, "parent", self)
        if method == "listwallets":
            return list(root.wallets)
        if method == "getaddressinfo":
            just_imported = any(name == self.wallet for name, _ in root.imported)
            return {"ismine": p[0] in root.owned.get(self.wallet, set()) or just_imported}
        if method == "scantxoutset":
            addr = p[1][0][5:-1]
            hit = addr in root.used
            return {"unspents": [{}] if hit else [], "total_amount": 1.0 if hit else 0, "txouts": 10, "height": 5}
        if method == "createwallet":
            if p[0] in root.wallets:
                raise RPCError(method, -4, "Wallet already exists")
            root.wallets.append(p[0])
            return {}
        if method == "importprivkey":
            root.imported.append((self.wallet, p[0]))
            return None
        if method == "getquantumaddress":
            if getattr(root, "old_node", False):
                raise RPCError(method, -32601, "Method not found")
            return "rnms1z" + w.hashlib.sha256(p[0].encode()).hexdigest()[:52]
        if method == "loadwallet":
            return {}
        raise AssertionError(method)


class Vectors(unittest.TestCase):
    def test_bip173_address(self):
        pub = w.pubkey_compressed((1).to_bytes(32, "big"))
        self.assertEqual(w.segwit_address("bc", 0, w.hash160(pub)), "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4")

    def test_wif(self):
        self.assertEqual(w.wif((1).to_bytes(32, "big"), "test"), "cMahea7zqjxrtgAbB7LSGbcQUr1uX1ojuat9jZodMN87JcbXMTcA")

    def test_ripemd_fallback(self):
        self.assertEqual(w._ripemd160(b"abc").hex(), "8eb208f7e05d987a9b044a8e98c6b087f15a0bfc")

    def test_descriptor_checksum(self):
        self.assertEqual(w._desc_checksum("addr(mkmZxiEcEd8ZqjQWVZuC6so5dFMKEFpN2j)"), "02wpgw69")

    def test_random_keys_differ_and_use_chain_prefix(self):
        a, b = w.new_keypair("main"), w.new_keypair("main")
        self.assertNotEqual(a["address"], b["address"])
        self.assertTrue(a["address"].startswith("nms1q"))
        self.assertTrue(w.new_keypair("test")["address"].startswith("tnms1q"))


class Uniqueness(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.reg = w.Registry("regtest", self.dir)

    def _scripted(self, keys):
        it = iter(keys)
        orig = w.new_keypair
        w.new_keypair = lambda chain: next(it)
        self.addCleanup(setattr, w, "new_keypair", orig)

    def test_registers_fresh_key(self):
        rpc = FakeRPC()
        rec, wif, checks = w.register_new_wallet(rpc, self.reg, "Savings", log=lambda m: None)
        self.assertTrue(all(ok for _, ok, _ in checks))
        self.assertEqual(rec["wallet"], "sherpa-savings")
        self.assertEqual(self.reg.load()[0]["address"], rec["address"])
        self.assertNotIn("wif", self.reg.load()[0])       # private key never written to the registry
        self.assertEqual(rpc.imported, [("sherpa-savings", wif)])
        self.assertTrue(rec["quantum_safe"])
        self.assertTrue(rec["address"].startswith("rnms1z"))  # receives at its quantum-safe address
        self.assertTrue(rec["classic_address"].startswith("rnms1q"))
        self.assertEqual(len(checks), 4)

    def test_old_node_keeps_classic_address(self):
        rpc = FakeRPC()
        rpc.old_node = True
        rec, _, _ = w.register_new_wallet(rpc, self.reg, "Old", log=lambda m: None)
        self.assertFalse(rec.get("quantum_safe"))
        self.assertTrue(rec["address"].startswith("rnms1q"))

    def test_upgrades_classic_records(self):
        k = w.new_keypair("regtest")
        self.reg.add({"wallet": "sherpa-old", "address": k["address"], "pubkey": k["pubkey"], "label": "old"})
        rpc = FakeRPC(owned={"sherpa-old": {k["address"]}})
        up = w.upgrade_to_quantum_safe(rpc, self.reg, log=lambda m: None)
        self.assertEqual(len(up), 1)
        rec = self.reg.find("sherpa-old")
        self.assertTrue(rec["quantum_safe"] and rec["address"].startswith("rnms1z"))
        self.assertEqual(rec["classic_address"], k["address"])
        self.assertEqual(w.upgrade_to_quantum_safe(rpc, self.reg, log=lambda m: None), [])  # idempotent

    def test_regenerates_when_used_on_ledger(self):
        k1, k2 = w.new_keypair("regtest"), w.new_keypair("regtest")
        self._scripted([k1, k2])
        rec, _, _ = w.register_new_wallet(FakeRPC(used={k1["address"]}), self.reg, "A", log=lambda m: None)
        self.assertEqual(rec["classic_address"], k2["address"])

    def test_regenerates_when_already_registered_or_owned(self):
        k1, k2, k3 = (w.new_keypair("regtest") for _ in range(3))
        self.reg.add({"wallet": "sherpa-old", "address": k1["address"], "pubkey": k1["pubkey"], "label": "old"})
        self._scripted([k1, k2, k3])
        rpc = FakeRPC(owned={"other": {k2["address"]}})
        rec, _, _ = w.register_new_wallet(rpc, self.reg, "old", log=lambda m: None)
        self.assertEqual(rec["classic_address"], k3["address"])
        self.assertEqual(rec["wallet"], "sherpa-old-2")    # names never collide either

    def test_gives_up_after_max_attempts(self):
        k = w.new_keypair("regtest")
        self._scripted([k] * 3)
        with self.assertRaises(RuntimeError):
            w.register_new_wallet(FakeRPC(used={k["address"]}), self.reg, "x", max_attempts=3, log=lambda m: None)


if __name__ == "__main__":
    unittest.main()
