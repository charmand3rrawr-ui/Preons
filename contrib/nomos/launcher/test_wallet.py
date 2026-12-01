#!/usr/bin/env python3
"""Offline tests for the wallet network (no nomosd needed): python3 test_wallet.py"""

import os
import tempfile
import unittest

import nomos_wallet as w
from nomos_rpc import RPCError


def wif_address(wif_key, chain="regtest"):
    n = 0
    for ch in wif_key:
        n = n * 58 + w._B58.index(ch)
    secret = n.to_bytes(38, "big")[1:33]
    return w.segwit_address(w.HRP[chain], 0, w.hash160(w.pubkey_compressed(secret)))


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
            just_imported = any(name == self.wallet and wif_address(k) == p[0] for name, k in root.imported)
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
        if method == "listwalletdir":
            return {"wallets": [{"name": n} for n in root.wallets]}
        pw = root.__dict__.setdefault("passphrases", {})
        if method == "getwalletinfo":
            info = {"walletname": self.wallet}
            if self.wallet in pw:
                info["unlocked_until"] = root.__dict__.get("unlocked", {}).get(self.wallet, 0)
            return info
        if method == "encryptwallet":
            if self.wallet in pw:
                raise RPCError(method, -15, "running with an encrypted wallet, but encryptwallet was called")
            pw[self.wallet] = p[0]
            return "wallet encrypted"
        if method in ("walletpassphrasechange", "walletpassphrase"):
            if self.wallet not in pw:
                raise RPCError(method, -15, "running with an unencrypted wallet")
            if pw[self.wallet] != p[0]:
                raise RPCError(method, -14, "The wallet passphrase entered was incorrect.")
            if method == "walletpassphrasechange":
                pw[self.wallet] = p[1]
            else:
                root.__dict__.setdefault("unlocked", {})[self.wallet] = 1
            return None
        if method == "walletlock":
            root.__dict__.setdefault("unlocked", {})[self.wallet] = 0
            return None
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



class Passphrases(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def test_genesis_and_admin_wallets_are_encrypted_and_kept_apart(self):
        rpc = FakeRPC()
        admin = w.admin_registry("regtest", self.dir)
        users = w.Registry("regtest", self.dir)
        for role, meta in w.ADMIN_ROLES.items():
            rec, wif, checks = w.register_new_wallet(rpc, admin, meta["label"], passphrase="correct horse",
                                                     wallet_name=meta["wallet"], role=role, log=lambda m: None)
            self.assertTrue(all(ok for _, ok, _ in checks))
            self.assertEqual(rec["wallet"], meta["wallet"])
            self.assertTrue(rec["encrypted"] and rec["quantum_safe"])
            self.assertTrue(w.wallet_security(rpc, meta["wallet"])["locked"])
        self.assertEqual(rpc.passphrases, {"nomos-genesis": "correct horse", "nomos-admin": "correct horse"})
        self.assertEqual(w.admin_wallet(admin, "genesis")["wallet"], "nomos-genesis")
        self.assertIsNone(w.admin_wallet(admin, "sherpa-savings"))   # only the two roles exist
        self.assertEqual(users.load(), [])                           # miners' registry never lists them
        for rec in admin.load():
            self.assertNotIn("passphrase", json_dump(rec))           # passphrase never written
        with self.assertRaises(RuntimeError):                         # fixed names never reused
            w.register_new_wallet(rpc, admin, "Genesis wallet", wallet_name="nomos-genesis", role="genesis",
                                  passphrase="x", log=lambda m: None)

    def test_change_passphrase(self):
        rpc = FakeRPC()
        w.set_passphrase(rpc, "a", "Tropicana")
        with self.assertRaises(w.PassphraseError):
            w.change_passphrase(rpc, "a", "wrong", "new one")
        with self.assertRaises(w.PassphraseError):
            w.change_passphrase(rpc, "a", "Tropicana", "Tropicana")
        with self.assertRaises(w.PassphraseError):
            w.change_passphrase(rpc, "a", "Tropicana", "")
        w.change_passphrase(rpc, "a", "Tropicana", "four unrelated words here")
        self.assertEqual(rpc.passphrases["a"], "four unrelated words here")
        with self.assertRaises(w.PassphraseError):
            w.set_passphrase(rpc, "a", "again")                     # already protected: change, not set
        with self.assertRaises(w.PassphraseError):
            w.change_passphrase(rpc, "b", "x", "y")                 # never had one

    def test_advice_for_short_passphrases(self):
        self.assertIn("short", w.passphrase_advice("Tropicana"))
        self.assertIsNone(w.passphrase_advice("ladder ember quiet orbit"))

    def test_unlocked_relocks(self):
        rpc = FakeRPC()
        w.set_passphrase(rpc, "a", "pw")
        with self.assertRaises(w.PassphraseError):
            with w.unlocked(rpc, "a", None):
                pass
        with self.assertRaises(w.PassphraseError):
            with w.unlocked(rpc, "a", "bad"):
                pass
        with w.unlocked(rpc, "a", "pw"):
            self.assertFalse(w.wallet_security(rpc, "a")["locked"])
        self.assertTrue(w.wallet_security(rpc, "a")["locked"])
        with w.unlocked(rpc, "plain", None):                         # no passphrase: nothing to do
            pass


def json_dump(o):
    import json
    return json.dumps(o)


if __name__ == "__main__":
    unittest.main()
