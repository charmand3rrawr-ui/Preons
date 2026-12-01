"""Nomos wallet network: random wallet generation, uniqueness checks, registration.

A new wallet is a fresh secp256k1 key drawn from the operating system's
cryptographic random source (`secrets`). Before it is registered, its
address is checked against every wallet this computer already knows and
against the live ledger. Only a key that passes every check is registered:
it is imported into its own nomosd wallet (so the node tracks its balance
and can sign payments from it) and recorded in the local wallet registry.

The wallet's address is its quantum-safe one (nms1z..., ML-DSA-65). nomosd
derives the ML-DSA-65 key from the same private key (`getquantumaddress`),
so the one backed-up private key covers it. Records made before
quantum-safe addresses existed are upgraded by `upgrade_to_quantum_safe`.

Standard library only.
"""

import hashlib
import json
import os
import re
import secrets
import time

from nomos_rpc import RPCError, default_datadir, CHAIN_SUBDIR

# ------------------------------------------------------------ secp256k1

P = 2 ** 256 - 2 ** 32 - 977
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
     0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)


def _add(a, b):
    if a is None:
        return b
    if b is None:
        return a
    if a[0] == b[0] and (a[1] + b[1]) % P == 0:
        return None
    if a == b:
        lam = 3 * a[0] * a[0] * pow(2 * a[1], -1, P) % P
    else:
        lam = (b[1] - a[1]) * pow(b[0] - a[0], -1, P) % P
    x = (lam * lam - a[0] - b[0]) % P
    return x, (lam * (a[0] - x) - a[1]) % P


def _mul(k, point=G):
    result = None
    while k:
        if k & 1:
            result = _add(result, point)
        point = _add(point, point)
        k >>= 1
    return result


def pubkey_compressed(secret):
    x, y = _mul(int.from_bytes(secret, "big"))
    return bytes([2 + (y & 1)]) + x.to_bytes(32, "big")


def random_secret():
    while True:
        s = secrets.token_bytes(32)
        if 1 <= int.from_bytes(s, "big") < N:
            return s

# --------------------------------------------------------------- hashing


def hash160(b):
    sha = hashlib.sha256(b).digest()
    try:
        return hashlib.new("ripemd160", sha).digest()
    except ValueError:  # some OpenSSL 3 builds drop RIPEMD-160
        return _ripemd160(sha)


def _ripemd160(msg):
    # Compact pure-Python RIPEMD-160 (used only if hashlib lacks it).
    def rol(x, n):
        return ((x << n) | (x >> (32 - n))) & 0xffffffff
    f = [lambda x, y, z: x ^ y ^ z, lambda x, y, z: (x & y) | (~x & z), lambda x, y, z: (x | ~y) ^ z,
         lambda x, y, z: (x & z) | (y & ~z), lambda x, y, z: x ^ (y | ~z)]
    K1 = [0, 0x5A827999, 0x6ED9EBA1, 0x8F1BBCDC, 0xA953FD4E]
    K2 = [0x50A28BE6, 0x5C4DD124, 0x6D703EF3, 0x7A6D76E9, 0]
    R1 = [list(range(16)), [7, 4, 13, 1, 10, 6, 15, 3, 12, 0, 9, 5, 2, 14, 11, 8],
          [3, 10, 14, 4, 9, 15, 8, 1, 2, 7, 0, 6, 13, 11, 5, 12], [1, 9, 11, 10, 0, 8, 12, 4, 13, 3, 7, 15, 14, 5, 6, 2],
          [4, 0, 5, 9, 7, 12, 2, 10, 14, 1, 3, 8, 11, 6, 15, 13]]
    R2 = [[5, 14, 7, 0, 9, 2, 11, 4, 13, 6, 15, 8, 1, 10, 3, 12], [6, 11, 3, 7, 0, 13, 5, 10, 14, 15, 8, 12, 4, 9, 1, 2],
          [15, 5, 1, 3, 7, 14, 6, 9, 11, 8, 12, 2, 10, 0, 4, 13], [8, 6, 4, 1, 3, 11, 15, 0, 5, 12, 2, 13, 9, 7, 10, 14],
          [12, 15, 10, 4, 1, 5, 8, 7, 6, 2, 13, 14, 0, 3, 9, 11]]
    S1 = [[11, 14, 15, 12, 5, 8, 7, 9, 11, 13, 14, 15, 6, 7, 9, 8], [7, 6, 8, 13, 11, 9, 7, 15, 7, 12, 15, 9, 11, 7, 13, 12],
          [11, 13, 6, 7, 14, 9, 13, 15, 14, 8, 13, 6, 5, 12, 7, 5], [11, 12, 14, 15, 14, 15, 9, 8, 9, 14, 5, 6, 8, 6, 5, 12],
          [9, 15, 5, 11, 6, 8, 13, 12, 5, 12, 13, 14, 11, 8, 5, 6]]
    S2 = [[8, 9, 9, 11, 13, 15, 15, 5, 7, 7, 8, 11, 14, 14, 12, 6], [9, 13, 15, 7, 12, 8, 9, 11, 7, 7, 12, 7, 6, 15, 13, 11],
          [9, 7, 15, 11, 8, 6, 6, 14, 12, 13, 5, 14, 13, 13, 7, 5], [15, 5, 8, 11, 14, 14, 6, 14, 6, 9, 12, 9, 12, 5, 15, 8],
          [8, 5, 12, 9, 12, 5, 14, 6, 8, 13, 6, 5, 15, 13, 11, 11]]
    h = [0x67452301, 0xEFCDAB89, 0x98BADCFE, 0x10325476, 0xC3D2E1F0]
    ml = len(msg) * 8
    msg = msg + b"\x80" + b"\x00" * ((55 - len(msg)) % 64) + ml.to_bytes(8, "little")
    for off in range(0, len(msg), 64):
        X = [int.from_bytes(msg[off + 4 * i:off + 4 * i + 4], "little") for i in range(16)]
        a1, b1, c1, d1, e1 = h
        a2, b2, c2, d2, e2 = h
        for j in range(5):
            for i in range(16):
                t = (rol((a1 + (f[j](b1, c1, d1) & 0xffffffff) + X[R1[j][i]] + K1[j]) & 0xffffffff, S1[j][i]) + e1) & 0xffffffff
                a1, e1, d1, c1, b1 = e1, d1, rol(c1, 10), b1, t
                t = (rol((a2 + (f[4 - j](b2, c2, d2) & 0xffffffff) + X[R2[j][i]] + K2[j]) & 0xffffffff, S2[j][i]) + e2) & 0xffffffff
                a2, e2, d2, c2, b2 = e2, d2, rol(c2, 10), b2, t
        t = (h[1] + c1 + d2) & 0xffffffff
        h = [t, (h[2] + d1 + e2) & 0xffffffff, (h[3] + e1 + a2) & 0xffffffff,
             (h[4] + a1 + b2) & 0xffffffff, (h[0] + b1 + c2) & 0xffffffff]
    return b"".join(x.to_bytes(4, "little") for x in h)

# ------------------------------------------------------ address encoding

HRP = {"main": "nms", "test": "tnms", "regtest": "rnms"}
WIF_PREFIX = {"main": 181, "test": 239, "regtest": 239}
_B32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _polymod(values):
    gen = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3]
    chk = 1
    for v in values:
        top = chk >> 25
        chk = (chk & 0x1ffffff) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if (top >> i) & 1 else 0
    return chk


def _hrp_expand(hrp):
    return [ord(x) >> 5 for x in hrp] + [0] + [ord(x) & 31 for x in hrp]


def _convertbits(data, frm, to):
    acc = bits = 0
    out = []
    for b in data:
        acc = (acc << frm) | b
        bits += frm
        while bits >= to:
            bits -= to
            out.append((acc >> bits) & ((1 << to) - 1))
    if bits:
        out.append((acc << (to - bits)) & ((1 << to) - 1))
    return out


def segwit_address(hrp, witver, program):
    data = [witver] + _convertbits(program, 8, 5)
    pm = _polymod(_hrp_expand(hrp) + data + [0] * 6) ^ 1
    checksum = [(pm >> 5 * (5 - i)) & 31 for i in range(6)]
    return hrp + "1" + "".join(_B32[d] for d in data + checksum)


def base58check(payload):
    payload += hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    n = int.from_bytes(payload, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return "1" * (len(payload) - len(payload.lstrip(b"\0"))) + out


def wif(secret, chain):
    return base58check(bytes([WIF_PREFIX[chain]]) + secret + b"\x01")


def new_keypair(chain):
    secret = random_secret()
    pub = pubkey_compressed(secret)
    return {"secret": secret, "pubkey": pub.hex(),
            "address": segwit_address(HRP[chain], 0, hash160(pub)),
            "wif": wif(secret, chain)}

# ------------------------------------------------------------- registry


class Registry:
    """The wallets registered on this computer, one JSON file per chain."""

    def __init__(self, chain, datadir=None, filename="wallets.json"):
        base = os.path.join(datadir or default_datadir(), CHAIN_SUBDIR[chain], "sherpa")
        os.makedirs(base, exist_ok=True)
        self.path = os.path.join(base, filename)
        self.chain = chain

    def load(self):
        try:
            with open(self.path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def save(self, wallets):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(wallets, f, indent=2)
        os.replace(tmp, self.path)

    def add(self, record):
        wallets = self.load()
        wallets.append(record)
        self.save(wallets)

    def find(self, name):
        return next((w for w in self.load() if w["wallet"] == name), None)


def slug(label):
    s = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:32]
    return s or "wallet"


# ------------------------------------------------------ uniqueness checks

def uniqueness_checks(rpc, registry, keypair):
    """Return a list of (name, passed, detail). All must pass to register."""
    addr, pub = keypair["address"], keypair["pubkey"]
    known = registry.load()
    results = [("Not already registered on this computer",
                all(addr not in (w["address"], w.get("classic_address")) and w["pubkey"] != pub for w in known),
                f"{len(known)} registered wallet(s) compared")]

    clash = None
    loaded = rpc("listwallets")
    for name in loaded:
        try:
            if rpc.for_wallet(name)("getaddressinfo", addr).get("ismine"):
                clash = name
                break
        except RPCError:
            pass
    results.append(("Not held by any wallet on this node", clash is None,
                    f"owned by '{clash}'" if clash else f"{len(loaded)} node wallet(s) compared"))

    scan = None
    for _ in range(3):
        try:
            scan = rpc("scantxoutset", "start", [f"addr({addr})"])
            break
        except RPCError as e:
            if "already in progress" not in (e.message or ""):
                raise
            time.sleep(2)
    if scan is None:
        results.append(("Unused on the Nomos ledger", False, "ledger scan busy, try again"))
    else:
        used = bool(scan.get("unspents")) or float(scan.get("total_amount", 0)) > 0
        results.append(("Unused on the Nomos ledger", not used,
                        f"{scan.get('txouts', '?')} ledger outputs scanned at height {scan.get('height', '?')}"))
    return results


def _import_key(wrpc, keypair, label):
    try:
        wrpc("importprivkey", keypair["wif"], label, False)
    except RPCError as e:
        if "descriptor" not in (e.message or "").lower():
            raise
        priv = f"wpkh({keypair['wif']})"
        res = wrpc("importdescriptors", [{"desc": priv + "#" + _desc_checksum(priv), "timestamp": "now", "label": label}])
        if not res[0].get("success"):
            raise RuntimeError(f"importdescriptors failed: {res[0].get('error')}")


def _desc_checksum(desc):
    INPUT = "0123456789()[],'/*abcdefgh@:$%{}IJKLMNOPQRSTUVWXYZ&+-.;<=>?!^_|~ijklmnopqrstuvwxyzABCDEFGH`#\"\\ "
    CHARS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
    GEN = [0xf5dee51989, 0xa9fdca3312, 0x1bab10e32d, 0x3706b1677a, 0x644d626ffd]

    def pm(c, val):
        c0 = c >> 35
        c = ((c & 0x7ffffffff) << 5) ^ val
        for i in range(5):
            if (c0 >> i) & 1:
                c ^= GEN[i]
        return c
    c, cls, clscount = 1, 0, 0
    for ch in desc:
        pos = INPUT.find(ch)
        c = pm(c, pos & 31)
        cls = cls * 3 + (pos >> 5)
        clscount += 1
        if clscount == 3:
            c = pm(c, cls)
            cls = clscount = 0
    if clscount:
        c = pm(c, cls)
    for _ in range(8):
        c = pm(c, 0)
    c ^= 1
    return "".join(CHARS[(c >> (5 * (7 - j))) & 31] for j in range(8))


def register_new_wallet(rpc, registry, label, max_attempts=8, log=print, passphrase=None,
                        wallet_name=None, role=None):
    """Generate random keys until one passes every uniqueness check, then register it.

    Returns (record, wif, checks). The WIF private key is returned once so the
    user can back it up; the registry never stores it. With a passphrase the
    node wallet is encrypted before this returns, so its private key is never
    left unprotected on disk. `wallet_name` fixes the node wallet's name
    (it must not exist yet) and `role` tags the record (e.g. "genesis", "admin").
    """
    names = {w["wallet"] for w in registry.load()} | set(rpc("listwallets")) | set(_wallet_dirs(rpc))
    if wallet_name:
        if wallet_name in names:
            raise RuntimeError(f"a wallet named '{wallet_name}' already exists on this node")
    else:
        base = slug(label)
        wallet_name, i = f"sherpa-{base}", 2
        while wallet_name in names:
            wallet_name, i = f"sherpa-{base}-{i}", i + 1
    if passphrase is not None:
        validate_passphrase(passphrase)

    for attempt in range(1, max_attempts + 1):
        kp = new_keypair(registry.chain)
        log(f"Generated candidate {attempt}: {kp['address']}")
        checks = uniqueness_checks(rpc, registry, kp)
        for name, ok, detail in checks:
            log(f"  {'PASS' if ok else 'FAIL'}  {name} ({detail})")
        if all(ok for _, ok, _ in checks):
            break
    else:
        raise RuntimeError("could not generate a unique wallet; is the node healthy?")

    try:
        rpc("createwallet", wallet_name)
    except RPCError as e:
        if "already exists" not in (e.message or ""):
            raise
        rpc("loadwallet", wallet_name)
    wrpc = rpc.for_wallet(wallet_name)
    _import_key(wrpc, kp, label)
    if not wrpc("getaddressinfo", kp["address"]).get("ismine"):
        raise RuntimeError("the node did not accept the new key")
    record = {"label": label, "wallet": wallet_name, "address": kp["address"], "pubkey": kp["pubkey"],
              "chain": registry.chain, "created": int(time.time())}
    qaddr = quantum_address(wrpc, kp["address"], label, log)
    if qaddr:
        ok, detail = ledger_unused(rpc, qaddr)
        log(f"  {'PASS' if ok else 'FAIL'}  Quantum-safe address unused on the Nomos ledger ({detail})")
        checks.append(("Quantum-safe address unused on the Nomos ledger", ok, detail))
        if not ok:
            raise RuntimeError("the quantum-safe address is already in use; try again")
        record.update(address=qaddr, classic_address=kp["address"], quantum_safe=True)
    if role:
        record["role"] = role
    if passphrase is not None:
        set_passphrase(rpc, wallet_name, passphrase)
        record["encrypted"] = True
        log(f"  Wallet {wallet_name} is now locked with its passphrase")
    registry.add(record)
    log(f"Registered '{label}' as {record['address']} in node wallet {wallet_name}")
    return record, kp["wif"], checks


def quantum_address(wrpc, classic_address, label, log=print):
    """The quantum-safe (ML-DSA-65) address of a key the node wallet holds, or None on an old node."""
    try:
        return wrpc("getquantumaddress", classic_address, label)
    except RPCError as e:
        if e.code == -32601:  # method not found: nomosd predates quantum-safe addresses
            log("  This nomosd has no quantum-safe addresses yet; using a classic address. Update Nomos to protect it.")
            return None
        raise


def ledger_unused(rpc, addr):
    for _ in range(3):
        try:
            scan = rpc("scantxoutset", "start", [f"addr({addr})"])
            break
        except RPCError as e:
            if "already in progress" not in (e.message or ""):
                raise
            time.sleep(2)
    else:
        return False, "ledger scan busy, try again"
    used = bool(scan.get("unspents")) or float(scan.get("total_amount", 0)) > 0
    return not used, f"{scan.get('txouts', '?')} ledger outputs scanned at height {scan.get('height', '?')}"


def upgrade_to_quantum_safe(rpc, registry, log=print):
    """Give every registered wallet that still uses a classic address its quantum-safe address.

    Coins already on the classic address stay spendable by the same wallet; new
    rewards and payments go to the quantum-safe address. Returns the upgraded records.
    """
    wallets, upgraded = registry.load(), []
    for rec in wallets:
        if rec.get("quantum_safe"):
            continue
        try:
            ensure_loaded(rpc, rec["wallet"])
            qaddr = quantum_address(rpc.for_wallet(rec["wallet"]), rec["address"], rec.get("label", ""), log)
        except RPCError as e:
            log(f"  Could not upgrade '{rec.get('label')}': {e.message}")
            continue
        if not qaddr:
            break
        rec.update(classic_address=rec["address"], address=qaddr, quantum_safe=True)
        upgraded.append(rec)
        log(f"Wallet '{rec.get('label')}' now receives at its quantum-safe address {qaddr}")
    if upgraded:
        registry.save(wallets)
    return upgraded


def ensure_loaded(rpc, wallet_name):
    if wallet_name in rpc("listwallets"):
        return
    try:
        rpc("loadwallet", wallet_name)
    except RPCError as e:
        if "already loaded" not in (e.message or ""):
            raise


def _wallet_dirs(rpc):
    """Wallets that exist on disk but are not loaded, so a new name never clashes with one."""
    try:
        return [w["name"] for w in rpc("listwalletdir").get("wallets", [])]
    except RPCError:
        return []

# ------------------------------------------------------------ passphrases
#
# A wallet passphrase encrypts the node wallet's private keys (and with them
# the quantum-safe ML-DSA-65 keys, which nomosd derives from those private
# keys and never stores). Mining into a locked wallet works; spending from it
# needs the passphrase. The passphrase itself is never stored anywhere.

MIN_PASSPHRASE = 1
RECOMMENDED_PASSPHRASE = 12
MAX_PASSPHRASE = 1024


class PassphraseError(ValueError):
    pass


def validate_passphrase(passphrase):
    if not isinstance(passphrase, str) or len(passphrase) < MIN_PASSPHRASE:
        raise PassphraseError("The passphrase cannot be empty")
    if len(passphrase) > MAX_PASSPHRASE:
        raise PassphraseError(f"The passphrase can be at most {MAX_PASSPHRASE} characters")
    if "\0" in passphrase:
        raise PassphraseError("The passphrase cannot contain a NUL character")


def passphrase_advice(passphrase):
    """A friendly warning for weak passphrases, or None. Weak ones are allowed, not refused."""
    if len(passphrase) < RECOMMENDED_PASSPHRASE:
        return (f"This passphrase is short ({len(passphrase)} characters). For wallets that hold real coins, "
                f"use {RECOMMENDED_PASSPHRASE} or more characters, such as four or five unrelated words.")
    if len(set(passphrase.lower())) < 5:
        return "This passphrase repeats a few characters. A few unrelated words are stronger."
    return None


def wallet_security(rpc, wallet_name):
    """{"encrypted": bool, "locked": bool} for a node wallet."""
    info = rpc.for_wallet(wallet_name)("getwalletinfo")
    encrypted = "unlocked_until" in info
    return {"encrypted": encrypted, "locked": encrypted and info["unlocked_until"] == 0}


def _passphrase_rpc_error(e):
    if e.code == -14:
        return PassphraseError("The current passphrase is not correct")
    if e.code == -15:
        return PassphraseError("This wallet has no passphrase yet; set one first")
    return e


def set_passphrase(rpc, wallet_name, passphrase):
    """Protect an unprotected wallet with a passphrase (nomosd encryptwallet)."""
    validate_passphrase(passphrase)
    try:
        rpc.for_wallet(wallet_name)("encryptwallet", passphrase)
    except RPCError as e:
        if e.code == -15:
            raise PassphraseError("This wallet already has a passphrase; change it instead")
        raise


def change_passphrase(rpc, wallet_name, old, new):
    """Replace a wallet's passphrase (nomosd walletpassphrasechange). Needs the current one."""
    validate_passphrase(new)
    if not old:
        raise PassphraseError("Enter the current passphrase")
    if old == new:
        raise PassphraseError("The new passphrase is the same as the current one")
    try:
        rpc.for_wallet(wallet_name)("walletpassphrasechange", old, new)
    except RPCError as e:
        raise _passphrase_rpc_error(e)


class unlocked:
    """Unlock an encrypted wallet for one action, then lock it again.

        with unlocked(rpc, "sherpa-savings", passphrase):
            rpc.for_wallet("sherpa-savings")("sendtoaddress", ...)

    Does nothing for a wallet without a passphrase.
    """

    def __init__(self, rpc, wallet_name, passphrase, seconds=60):
        self.wrpc = rpc.for_wallet(wallet_name)
        self.rpc, self.name, self.passphrase, self.seconds = rpc, wallet_name, passphrase, seconds
        self.did_unlock = False

    def __enter__(self):
        if not wallet_security(self.rpc, self.name)["encrypted"]:
            return self
        if not self.passphrase:
            raise PassphraseError("This wallet is protected; enter its passphrase")
        try:
            self.wrpc("walletpassphrase", self.passphrase, self.seconds)
        except RPCError as e:
            if e.code == -14:
                raise PassphraseError("That passphrase is not correct")
            raise
        self.did_unlock = True
        return self

    def __exit__(self, *exc):
        if self.did_unlock:
            try:
                self.wrpc("walletlock")
            except (RPCError, ConnectionError):
                pass
        return False

# ------------------------------------------------- genesis and admin wallets
#
# The network administrator holds exactly two wallets, kept in their own
# registry file so that the miner launcher never lists them and the admin
# dashboard never lists anything else:
#
#   genesis  receives the 20% ledger share of every block once its address is
#            written into the consensus rules (consensus.nomosAdminScript)
#   admin    the administrator's working wallet for paying out and testing

ADMIN_REGISTRY = "admin-wallets.json"
ADMIN_ROLES = {
    "genesis": {"label": "Genesis wallet", "wallet": "nomos-genesis"},
    "admin": {"label": "Admin wallet", "wallet": "nomos-admin"},
}


def admin_registry(chain, datadir=None):
    return Registry(chain, datadir, ADMIN_REGISTRY)


def admin_wallet(registry, role):
    """The registered wallet for an admin role, or None. Only these two roles exist."""
    if role not in ADMIN_ROLES:
        return None
    return next((w for w in registry.load() if w.get("role") == role), None)
