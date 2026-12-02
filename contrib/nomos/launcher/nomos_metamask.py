"""MetaMask support for the Nomos Sherpa page.

MetaMask itself only speaks Ethereum, so Nomos reaches it through the Nomos
MetaMask Snap (contrib/nomos/metamask-snap). The Snap holds the keys (derived
from the MetaMask Secret Recovery Phrase) and signs; this module gives the
page what the Snap deliberately does not have: the coins on the ledger and a
way to broadcast.

  coins(rpc, addresses)   unspent outputs of the Snap's addresses (scantxoutset)
  broadcast(rpc, hex)     check with testmempoolaccept, then sendrawtransaction
  snap_file(path)         serves the built Snap so MetaMask Flask can install it
                          straight from this page (local:http://127.0.0.1:8640/snap/)
"""

import os
import re
import threading
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP_DIR = os.path.realpath(os.path.join(HERE, "..", "metamask-snap"))
# The only files MetaMask needs to install a local Snap.
SNAP_FILES = {
    "snap.manifest.json": "application/json",
    "package.json": "application/json",
    "dist/bundle.js": "text/javascript",
    "images/icon.svg": "image/svg+xml",
}
MAX_ADDRESSES = 10
MAX_TX_HEX = 2 * 400_000  # 400 kB; one ML-DSA input is about 5.4 kB
_scan_lock = threading.Lock()


def snap_file(rel):
    """(bytes, content type) of a Snap file, or None."""
    ctype = SNAP_FILES.get(rel)
    if not ctype:
        return None
    path = os.path.join(SNAP_DIR, *rel.split("/"))
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read(), ctype


def _units(amount):
    return int((Decimal(str(amount)) * 1_000_000).to_integral_value())


def coins(rpc, addresses):
    """Unspent coins and balance of up to MAX_ADDRESSES addresses of this chain."""
    if not isinstance(addresses, list) or not addresses or len(addresses) > MAX_ADDRESSES:
        raise ValueError(f"Give 1 to {MAX_ADDRESSES} addresses")
    descs = []
    for a in addresses:
        a = str(a).strip()
        if not re.fullmatch(r"[0-9A-Za-z]{20,100}", a) or not rpc("validateaddress", a).get("isvalid"):
            raise ValueError(f"Not a valid Nomos address for this network: {a[:20]}")
        descs.append(f"addr({a})")
    # scantxoutset runs one scan at a time per node.
    with _scan_lock:
        scan = rpc("scantxoutset", "start", descs)
    if not scan.get("success", True):
        raise RuntimeError("The node could not scan the ledger; try again")
    utxos = [{"txid": u["txid"], "vout": u["vout"], "value": str(_units(u["amount"])),
              "scriptPubKey": u["scriptPubKey"], "height": u.get("height")} for u in scan["unspents"]]
    by_script = {}
    for u in utxos:
        by_script[u["scriptPubKey"]] = by_script.get(u["scriptPubKey"], 0) + int(u["value"])
    return {"height": scan.get("height"), "utxos": utxos,
            "balance": str(sum(int(u["value"]) for u in utxos)),
            "by_script": {k: str(v) for k, v in by_script.items()}}


def broadcast(rpc, tx_hex):
    """Relay a transaction the Snap signed. Returns its txid."""
    tx_hex = str(tx_hex or "").strip().lower()
    if not tx_hex or len(tx_hex) > MAX_TX_HEX or not re.fullmatch(r"(?:[0-9a-f]{2})+", tx_hex):
        raise ValueError("Not a signed transaction")
    check = rpc("testmempoolaccept", [tx_hex])[0]
    if not check.get("allowed"):
        reason = check.get("reject-reason", "rejected")
        if "missingorspent" in reason or "missing-inputs" in reason:
            reason = "those coins were already spent; refresh and try again"
        raise ValueError(f"The network would not accept this payment: {reason}")
    return rpc("sendrawtransaction", tx_hex)
