#!/usr/bin/env python3
"""Offline tests for the MetaMask helpers (no nomosd needed): python3 test_metamask.py

The full flow (real nomosd + launcher page + Snap) is in
contrib/nomos/metamask-snap/test/launcher-e2e.mjs."""

import unittest

import nomos_metamask as mm

Q = "rnms1z" + "q" * 58
C = "rnms1q" + "q" * 38


class FakeRPC:
    def __init__(self, accept=True, reason=""):
        self.calls, self.accept, self.reason = [], accept, reason

    def __call__(self, method, *p):
        self.calls.append((method, p))
        if method == "validateaddress":
            return {"isvalid": p[0] in (Q, C)}
        if method == "scantxoutset":
            return {"success": True, "height": 7, "unspents": [
                {"txid": "aa" * 32, "vout": 0, "scriptPubKey": "5220" + "00" * 32, "amount": 1.25, "height": 6},
                {"txid": "bb" * 32, "vout": 1, "scriptPubKey": "0014" + "00" * 20, "amount": 0.000001, "height": 7}]}
        if method == "testmempoolaccept":
            return [{"allowed": self.accept, "reject-reason": self.reason}]
        if method == "sendrawtransaction":
            return "cc" * 32
        raise AssertionError(method)


class Tests(unittest.TestCase):
    def test_coins_in_base_units(self):
        r = mm.coins(FakeRPC(), [Q, C])
        self.assertEqual(r["balance"], "1250001")
        self.assertEqual(r["utxos"][0]["value"], "1250000")
        self.assertEqual(r["by_script"]["0014" + "00" * 20], "1")
        self.assertEqual(r["height"], 7)

    def test_coins_rejects_bad_input(self):
        for bad in ([], [Q] * 11, ["rnms1zbad"], "notalist", [Q, "x' ) addr(evil"]):
            with self.assertRaises(ValueError):
                mm.coins(FakeRPC(), bad)

    def test_broadcast_checks_first(self):
        rpc = FakeRPC()
        self.assertEqual(mm.broadcast(rpc, "00ff"), "cc" * 32)
        self.assertEqual([c[0] for c in rpc.calls], ["testmempoolaccept", "sendrawtransaction"])
        with self.assertRaises(ValueError) as e:
            mm.broadcast(FakeRPC(accept=False, reason="bad-txns-inputs-missingorspent"), "00ff")
        self.assertIn("already spent", str(e.exception))
        for bad in ("", "0", "zz", "00" * 400_001):
            with self.assertRaises(ValueError):
                mm.broadcast(FakeRPC(), bad)

    def test_snap_files(self):
        body, ctype = mm.snap_file("snap.manifest.json")
        self.assertIn(b'"proposedName": "Nomos"', body)
        self.assertEqual(ctype, "application/json")
        self.assertIsNotNone(mm.snap_file("dist/bundle.js"))
        for bad in ("../launcher/nomos_launcher.py", "src/index.js", "node_modules/x", ""):
            self.assertIsNone(mm.snap_file(bad))


if __name__ == "__main__":
    unittest.main()
