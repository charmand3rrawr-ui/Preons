#!/usr/bin/env python3
"""Create the Nomos genesis and admin wallets, and change wallet passphrases.

    python3 nomos_admin_wallets.py create                 # main network
    python3 nomos_admin_wallets.py create --chain regtest
    python3 nomos_admin_wallets.py passphrase genesis     # change a wallet's passphrase
    python3 nomos_admin_wallets.py passphrase sherpa-savings
    python3 nomos_admin_wallets.py show

`create` makes two wallets with the same random key generation every Nomos
wallet uses (a fresh key from the operating system's secure random source,
checked for uniqueness against this computer's wallets and the ledger, with
its quantum-safe ML-DSA-65 address as the receiving address):

  * Genesis wallet  (node wallet "nomos-genesis")
  * Admin wallet    (node wallet "nomos-admin")

Both are encrypted with the passphrase you type (asked twice, never shown,
never written to disk). Each private key is printed once for your paper
backup. The script then prints the line that makes the genesis wallet the
receiver of the 20% ledger share; with --update-chainparams it writes that
line into src/chainparams.cpp for you (main network only).

For scripts, --passphrase-file PATH reads the passphrase from the first line
of a file instead of asking (delete the file afterwards).

Standard library only.
"""

import argparse
import getpass
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nomos_wallet as nw  # noqa: E402
from nomos_rpc import RPC, RPCError  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
CHAINPARAMS = os.path.join(REPO, "src", "chainparams.cpp")
CLASS_FOR_CHAIN = {"main": "CMainParams", "test": "CTestNetParams", "regtest": "CRegTestParams"}


def read_passphrase(args, prompt="New passphrase", confirm=True):
    if getattr(args, "passphrase_file", None):
        with open(args.passphrase_file, encoding="utf-8") as f:
            return f.readline().rstrip("\r\n")
    p = getpass.getpass(f"{prompt}: ")
    if confirm and getpass.getpass(f"{prompt} again: ") != p:
        sys.exit("The two passphrases do not match. Nothing was changed.")
    return p


def script_for(rpc, wallet_name, address):
    info = rpc.for_wallet(wallet_name)("getaddressinfo", address)
    return info["scriptPubKey"]


def update_chainparams(chain, script_hex, address, path=CHAINPARAMS):
    """Point consensus.nomosAdminScript of one network at the genesis wallet. Returns True if changed."""
    with open(path, encoding="utf-8") as f:
        src = f.read()
    start = src.index(f"class {CLASS_FOR_CHAIN[chain]} ")
    end = src.find("\nclass ", start + 1)
    end = len(src) if end < 0 else end
    block = src[start:end]
    pat = re.compile(r'consensus\.nomosAdminScript = ParseHex\("[0-9a-f]*"\);[^\n]*')
    if not pat.search(block):
        raise RuntimeError(f"no nomosAdminScript line found in {CLASS_FOR_CHAIN[chain]}")
    line = f'consensus.nomosAdminScript = ParseHex("{script_hex}"); // genesis wallet {address}'
    new_block = pat.sub(lambda m: line, block, count=1)
    if new_block == block:
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(src[:start] + new_block + src[end:])
    return True


def cmd_create(args, rpc):
    reg = nw.admin_registry(args.chain, args.datadir)
    todo = [r for r in nw.ADMIN_ROLES if not nw.admin_wallet(reg, r)]
    for role in nw.ADMIN_ROLES:
        if role not in todo:
            w = nw.admin_wallet(reg, role)
            print(f"{nw.ADMIN_ROLES[role]['label']} already exists: {w['address']} (node wallet {w['wallet']})")
    if not todo:
        return show_chainparams(args, rpc, reg)

    print("Choose the passphrase that will lock the " + " and ".join(nw.ADMIN_ROLES[r]["label"] for r in todo) + ".")
    passphrase = read_passphrase(args)
    nw.validate_passphrase(passphrase)
    advice = nw.passphrase_advice(passphrase)
    if advice:
        print(f"Note: {advice} You can change it any time with: {sys.argv[0]} passphrase <genesis|admin>")

    backups = []
    for role in todo:
        meta = nw.ADMIN_ROLES[role]
        print(f"\nCreating the {meta['label']}...")
        rec, wif, _ = nw.register_new_wallet(rpc, reg, meta["label"], passphrase=passphrase,
                                             wallet_name=meta["wallet"], role=role,
                                             log=lambda m: print("  " + m.strip()))
        backups.append((meta["label"], rec, wif))

    print("\n" + "=" * 72)
    print("WRITE THESE DOWN ON PAPER. They are shown only this once and are not saved anywhere.")
    print("Anyone with a private key can spend that wallet's coins without the passphrase.")
    for label, rec, wif in backups:
        print(f"\n  {label}")
        print(f"    Receiving address (quantum-safe): {rec['address']}")
        if rec.get("classic_address"):
            print(f"    Classic address (same key):       {rec['classic_address']}")
        print(f"    Private key (WIF):                {wif}")
    print("=" * 72)
    del passphrase
    show_chainparams(args, rpc, reg)


def show_chainparams(args, rpc, reg):
    g = nw.admin_wallet(reg, "genesis")
    if not g:
        return
    script = script_for(rpc, g["wallet"], g["address"])
    print("\nTo make the genesis wallet receive the 20% ledger share of every block, the "
          f"{args.chain} network's consensus rule must name its script:")
    print(f'    consensus.nomosAdminScript = ParseHex("{script}"); // genesis wallet {g["address"]}')
    if args.update_chainparams:
        if args.chain != "main":
            print("(--update-chainparams only changes the main network; test networks keep the shared test key.)")
        elif update_chainparams("main", script, g["address"]):
            print(f"Updated {os.path.relpath(CHAINPARAMS, REPO)}. Rebuild nomosd; every node must run the same rule.")
        else:
            print("src/chainparams.cpp already names the genesis wallet.")
    else:
        print("Run again with --update-chainparams to write it into src/chainparams.cpp (main network).")


def resolve_wallet(args, rpc, name):
    """A role (genesis/admin) or the name, label or address of any wallet registered on this computer."""
    admin = nw.admin_registry(args.chain, args.datadir)
    if name in nw.ADMIN_ROLES:
        w = nw.admin_wallet(admin, name)
        if not w:
            sys.exit(f"There is no {name} wallet yet. Run: {sys.argv[0]} create")
        return w
    for reg in (admin, nw.Registry(args.chain, args.datadir)):
        for w in reg.load():
            if name in (w["wallet"], w.get("label"), w.get("address"), w.get("classic_address")):
                return w
    if name in rpc("listwallets"):
        return {"wallet": name, "label": name}
    sys.exit(f"No wallet called '{name}' on this computer")


def cmd_passphrase(args, rpc):
    w = resolve_wallet(args, rpc, args.wallet)
    nw.ensure_loaded(rpc, w["wallet"])
    sec = nw.wallet_security(rpc, w["wallet"])
    if sec["encrypted"]:
        old = getpass.getpass(f"Current passphrase for {w.get('label', w['wallet'])}: ")
        new = read_passphrase(args)
        nw.change_passphrase(rpc, w["wallet"], old, new)
        print(f"Passphrase changed for {w.get('label', w['wallet'])}.")
    else:
        print(f"{w.get('label', w['wallet'])} has no passphrase yet; this sets its first one.")
        new = read_passphrase(args)
        nw.set_passphrase(rpc, w["wallet"], new)
        print(f"{w.get('label', w['wallet'])} is now protected by its passphrase.")
    advice = nw.passphrase_advice(new)
    if advice:
        print(f"Note: {advice}")


def cmd_show(args, rpc):
    reg = nw.admin_registry(args.chain, args.datadir)
    for role, meta in nw.ADMIN_ROLES.items():
        w = nw.admin_wallet(reg, role)
        if not w:
            print(f"{meta['label']}: not created yet")
            continue
        nw.ensure_loaded(rpc, w["wallet"])
        sec = nw.wallet_security(rpc, w["wallet"])
        bal = rpc.for_wallet(w["wallet"])("getbalances")["mine"]
        lock = "locked" if sec["locked"] else ("unlocked" if sec["encrypted"] else "NO PASSPHRASE")
        print(f"{meta['label']}: {w['address']}  {bal['trusted']} NMS (+{bal['immature']} maturing)  [{lock}]")


def main():
    ap = argparse.ArgumentParser(description="Nomos genesis and admin wallets; wallet passphrases")
    ap.add_argument("--chain", choices=["main", "test", "regtest"], default=os.environ.get("NOMOS_CHAIN", "main"))
    ap.add_argument("--datadir")
    ap.add_argument("--rpcport", type=int)
    ap.add_argument("--rpcuser")
    ap.add_argument("--rpcpassword")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="create the genesis and admin wallets")
    c.add_argument("--passphrase-file", help="read the passphrase from this file instead of asking")
    c.add_argument("--update-chainparams", action="store_true",
                   help="write the genesis wallet into the main network's consensus rule")
    p = sub.add_parser("passphrase", help="set or change a wallet's passphrase")
    p.add_argument("wallet", help="genesis, admin, or a wallet name, label or address")
    p.add_argument("--passphrase-file", help="read the NEW passphrase from this file instead of asking")
    sub.add_parser("show", help="show the genesis and admin wallets")
    args = ap.parse_args()

    rpc = RPC(args.chain, port=args.rpcport, user=args.rpcuser, password=args.rpcpassword,
              datadir=args.datadir, timeout=120)
    try:
        {"create": cmd_create, "passphrase": cmd_passphrase, "show": cmd_show}[args.cmd](args, rpc)
    except nw.PassphraseError as e:
        sys.exit(str(e))
    except (RPCError, ConnectionError, RuntimeError) as e:
        sys.exit(getattr(e, "message", None) or str(e))


if __name__ == "__main__":
    main()
