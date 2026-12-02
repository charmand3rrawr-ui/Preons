# Nomos Sherpa: one-click wallet and GPU mining

Double-click, and your Sherpa guide takes you from base camp to the summit:

1. **Base camp.** Finds your running `nomosd`, or starts one (from the repo's
   `src/` folder, this folder, or your PATH) and waits until it is ready.
2. **Pack your wallet.** If you have no wallet yet, generates a random one and
   registers it (see "Wallet network" below). Its private key is shown once on
   a backup card; write it down.
3. **Gear check.** Detects your graphics cards through OpenCL and picks the
   best one (discrete NVIDIA/AMD first, then by compute power). If OpenCL is
   missing it says which driver to install. The miner's Python packages
   (pyopencl, numpy) are installed automatically the first time, into a private
   environment in your Nomos data folder.
4. **Summit push.** Starts the GPU miner (`../gpu-miner/nomos_gpu_miner.py`)
   paying rewards to your wallet, and shows hash rate, blocks found and the log.

Everything is shown on a guide page that opens in your browser at
http://127.0.0.1:8640. It only listens on your own computer.

## Start it

| System | Do this |
|---|---|
| Windows | Double-click **Start Nomos Miner.bat** |
| macOS | Double-click **Start Nomos Miner.command** (first time: right-click, Open) |
| Linux | Run `./install-shortcut.sh` once, then pick **Nomos Miner** from your apps menu, or run `./start-nomos-miner.sh` |

You need Python 3.9 or newer and your graphics card's normal driver (it
includes OpenCL). Nothing else.

Useful options (add them after the start command, or set `NOMOS_CHAIN`):

| Option | Meaning |
|---|---|
| `--chain main\|test\|regtest` | Which Nomos network (default main) |
| `--wallet NAME` | Mine to a specific registered wallet |
| `--device 0:1` | Force an OpenCL device (see `gpu_detect.py`) |
| `--node-arg=-addnode=1.2.3.4` | Extra options for the nomosd it starts |
| `--nomosd PATH` / `--datadir DIR` | Where nomosd and its data are |
| `--keep-node` | Leave nomosd running when you close the launcher |
| `--no-auto` | Wait for the Start button instead of climbing at once |

## Wallet network

Every wallet is a fresh secp256k1 key from the operating system's secure random
source, with a native SegWit address (`nms1q…`, `tnms1q…`, `rnms1q…`). Before a
wallet is registered, its address is checked three ways, and a new key is
drawn if any check fails:

* it is not already in this computer's wallet registry,
* no wallet loaded on the node owns it,
* it has never been used on the Nomos ledger (`scantxoutset`).

Registering imports the key into its own nomosd wallet (`sherpa-<name>`), so the
node tracks its balance and signs its payments, and adds it to the registry at
`<datadir>/<chain>/sherpa/wallets.json`. The registry never stores private keys.

The wallet then receives at its **quantum-safe address** (`nms1z…`, `tnms1z…`,
`rnms1z…`): nomosd derives an ML-DSA-65 (NIST FIPS 204) key from the same
private key (`getquantumaddress`), and a fourth check confirms that address is
unused on the ledger too. Mining rewards and payments go there, so the one
private key on the backup card covers everything. Wallets registered before
quantum-safe addresses existed are upgraded the next time the launcher starts;
coins already on their old address stay spendable.

On the guide page you can create more wallets, pick which one receives mining
rewards, see balances (including maturing block rewards) and recent activity,
and send NMS between your wallets or to any Nomos address. The send form shows
the 0.0001% network fee.

### Passphrases

A wallet can be locked with a passphrase. It encrypts the node wallet's
private keys, and with them the quantum-safe keys, which nomosd derives from
those private keys and never stores. Mining into a locked wallet keeps
working; sending from it asks for the passphrase, unlocks the wallet for that
one payment and locks it again. The passphrase is never written anywhere.

* **On the guide page:** give a new wallet a passphrase when you create it, or
  press **Set passphrase** / **Change passphrase** on any wallet card. Changing
  needs the current passphrase.
* **From a terminal:** `python3 nomos_admin_wallets.py passphrase <wallet>`
  (a wallet name, label or address), or `nomos-cli -rpcwallet=<wallet>
  walletpassphrasechange <old> <new>`.

Short passphrases are accepted with a warning; 12 or more characters (a few
unrelated words) are recommended. If a passphrase is forgotten, the private
key on the backup card still restores the wallet's coins.

### MetaMask

The **MetaMask** card connects MetaMask through the Nomos Snap
(`../metamask-snap`): press **Connect MetaMask**, approve the Snap and the
address request in MetaMask, and the card shows your MetaMask Nomos address
and balance. **Send with MetaMask** asks MetaMask to approve and sign; the
page then broadcasts through your node. The keys stay in MetaMask.

The page serves the Snap itself, which MetaMask Flask can install. Once the
Snap is published and approved for regular MetaMask, start the launcher with
`--metamask-snap npm:@nomos-themis/metamask-snap`.

## Genesis and admin wallets

The network administrator has two wallets of their own, made by
`nomos_admin_wallets.py` with the same random key generation and uniqueness
checks as every other wallet, receiving at their quantum-safe addresses and
locked with a passphrase from the start:

| Wallet | Node wallet | Purpose |
|---|---|---|
| Genesis wallet | `nomos-genesis` | Receives the 20% ledger share of every block, once its address is in the consensus rule |
| Admin wallet | `nomos-admin` | The administrator's working wallet |

```
python3 nomos_admin_wallets.py create --update-chainparams   # main network
python3 nomos_admin_wallets.py --chain regtest create        # practice chain
python3 nomos_admin_wallets.py show
python3 nomos_admin_wallets.py passphrase genesis            # or: admin
```

`create` asks for the passphrase twice (it is never shown or saved), prints
each wallet's private key once for a paper backup, and prints the
`consensus.nomosAdminScript` line that names the genesis wallet's script.
`--update-chainparams` writes that line into `src/chainparams.cpp` for the
main network; rebuild nomosd afterwards. The genesis block itself does not
change (its only output is an unspendable `OP_RETURN`), so the genesis wallet
owns the network through the 20% rule, not through the genesis block. Test
networks keep their shared test key.

They are kept in their own registry, `<datadir>/<chain>/sherpa/admin-wallets.json`,
so the miner launcher never lists them and the admin dashboard lists nothing
else.

## Files

| File | What it does |
|---|---|
| `nomos_launcher.py` | The launcher and guide page server |
| `nomos_wallet.py` | Key generation, address encoding, uniqueness checks, registry, passphrases |
| `nomos_admin_wallets.py` | Creates the genesis and admin wallets; changes any wallet's passphrase |
| `nomos_metamask.py` | MetaMask card: coins of the Snap's addresses, broadcasting, serving the Snap |
| `gpu_detect.py` | Graphics card detection (`python3 gpu_detect.py` prints what it finds) |
| `nomos_rpc.py` | Small nomosd RPC client (cookie or password) |
| `ui/` | The guide page and its artwork |
| `test_wallet.py`, `test_metamask.py` | Offline tests: `python3 test_wallet.py`, `python3 test_metamask.py` |

## Tested

On a regtest node built from this branch, with PoCL as the OpenCL driver (no
physical GPU in the build machine): the launcher started nomosd, registered a
random wallet after all three checks passed, detected the OpenCL device, ran
the miner's self-test and mined 300+ blocks to the wallet. A second wallet was
created from the page and 12.5 NMS sent to it, confirmed on chain. Pause and
resume work.

MetaMask (2026-12-02): on a regtest node built from this branch, the page in
Chromium connected to the Nomos Snap (running in MetaMask's Snap simulator,
installed from the page's own `/snap/` URL), showed a 42 NMS deposit, and sent
12.5 NMS with an ML-DSA-65 signature that the node accepted and mined
(`contrib/nomos/metamask-snap/test/launcher-e2e.mjs`).
