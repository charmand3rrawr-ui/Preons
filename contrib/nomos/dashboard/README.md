# Nomos Network Watch: admin KPI dashboard

A live dashboard for the network administrator. It reads a running `nomosd`
over RPC every few seconds and shows the network's health on one page at
http://127.0.0.1:8650.

## Start it

| System | Do this |
|---|---|
| Windows | Double-click **Start Nomos Network Watch.bat** |
| macOS | Double-click **Start Nomos Network Watch.command** |
| Linux | `./install-shortcut.sh` once, or run `./start-network-watch.sh` |

Needs Python 3.9+ and a running nomosd on the same computer (it uses the RPC
cookie). Options:

| Option | Meaning |
|---|---|
| `--chain main\|test\|regtest` | Which network (default main) |
| `--admin-address ADDR` | Override the genesis account (normally read from nomosd) |

The genesis address, 20% share, supply cap, issued supply, 15 s target, fee
rate and finality limit are read from the `nomos` section of
`getblockchaininfo`, so they always match the node's consensus rules. The
`--admin-share`, `--supply-cap`, `--target-spacing`, `--fee-rate` and
`--max-reorg` flags are fallbacks for older nodes only.
| `--bind 0.0.0.0 --password X` | Watch from another computer (password required) |
| `--rpcuser/--rpcpassword/--rpcport/--datadir` | Node connection details |

## What it shows

* **Sherpa's report:** alerts ranked critical / warning / info, each with an
  icon and a label: stalled chain, block time off target, few or no peers,
  one miner above 40% (critical above 50%), rejected reorgs, mempool filling
  up, genesis share not matching the 20% rule, node syncing or warnings.
* **Tiles:** height and tip age, average block time vs 15 s, blocks in the last
  hour vs 240 target, network hash rate and difficulty, throughput (tx/s),
  fees collected, mempool, peers.
* **Charts:** seconds between each of the last 60 blocks against the 15 s
  target line, and network hash rate across the last 120 blocks. Hover for
  values.
* **Genesis account:** balance (from the UTXO set), share of recent rewards
  against the 20% rule, amount earned in the window.
* **Administrator wallets:** the Genesis and Admin wallets only (see
  `launcher/nomos_admin_wallets.py`): balance, quantum-safe address, whether
  each is locked, whether the genesis wallet is the one the 20% rule pays, and
  a button to change each passphrase. The dashboard has no way to open any
  other wallet on the node: wallet access goes through one class that only
  knows those two roles, and passphrases can only be changed from the
  computer running the dashboard (not through `--bind 0.0.0.0`).
* **Supply:** coins issued against the cap.
* **Finality:** the reorg limit, rejected chains and stale forks.
* **Who is mining:** payout addresses' share of recent blocks (concentration risk).
* **Peers and node:** connections, traffic, uptime, sync, client versions.
* **Latest blocks:** height, age, transactions, fees, size, miner, genesis share.

Tested against a regtest node from this branch while the launcher was mining.
