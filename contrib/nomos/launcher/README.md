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

## Files

| File | What it does |
|---|---|
| `nomos_launcher.py` | The launcher and guide page server |
| `nomos_wallet.py` | Key generation, address encoding, uniqueness checks, registry |
| `gpu_detect.py` | Graphics card detection (`python3 gpu_detect.py` prints what it finds) |
| `nomos_rpc.py` | Small nomosd RPC client (cookie or password) |
| `ui/` | The guide page and its artwork |
| `test_wallet.py` | Offline tests: `python3 test_wallet.py` |

## Tested

On a regtest node built from this branch, with PoCL as the OpenCL driver (no
physical GPU in the build machine): the launcher started nomosd, registered a
random wallet after all three checks passed, detected the OpenCL device, ran
the miner's self-test and mined 300+ blocks to the wallet. A second wallet was
created from the page and 12.5 NMS sent to it, confirmed on chain. Pause and
resume work.
