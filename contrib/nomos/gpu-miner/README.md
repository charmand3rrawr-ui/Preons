# Nomos GPU miner

Mines Nomos (NMS) with a graphics card using OpenCL, which works with NVIDIA,
AMD and Intel GPUs on Windows, macOS and Linux. It also runs on processors if
an OpenCL CPU driver is installed (for example PoCL on Linux), which gives a
multi-core CPU miner too.

How it works: the miner asks your running `nomosd` for a block to work on
(`getblocktemplate`), the graphics card tries billions of nonces with the
Themis-1568 hash (`themis1568.cl`), every solution is double-checked by the
reference code in `themis1568.py`, and the finished block goes back to the
node (`submitblock`). Each block pays 80% of the reward (4.8 NMS plus 80% of
fees) to the address you give it and 20% to the network's fixed admin address,
as the consensus rules require.

## Setup

1. Install your graphics card's normal driver (NVIDIA, AMD or Intel). Those
   drivers include OpenCL.
2. Install Python 3.8 or newer, then in this folder:

   ```
   python3 -m pip install -r requirements.txt
   ```

3. Check that your card is visible and that the hash is computed correctly:

   ```
   python3 nomos_gpu_miner.py --list-devices
   python3 nomos_gpu_miner.py --self-test
   ```

## Mining

Start a node and get an address (`nomos-cli` is in the `src/` folder after building):

```
nomosd -testnet -daemon
nomos-cli -testnet createwallet miner
nomos-cli -testnet getnewaddress
```

Then mine to that address:

```
python3 nomos_gpu_miner.py --chain test --address tnms1q...
```

Options worth knowing:

| Option | Meaning |
|---|---|
| `--chain main\|test\|regtest` | Which Nomos network your node is on (default regtest) |
| `--device 0:1` | Pick a device from `--list-devices` (default: first GPU) |
| `--batch N` | Nonces per GPU launch. Raise it (e.g. 16777216) on fast cards, lower it if the screen stutters |
| `--blocks N` | Stop after finding N blocks |
| `--datadir DIR` | Node data folder, if not the default `~/.nomos` |
| `--rpcuser/--rpcpassword/--rpcport` | If your node uses a password instead of the cookie file |

Note: on `test` and `main` the node only hands out work once it is connected
to at least one other Nomos node. For a private setup, run a second node on
another computer (or the same one with different ports) and link them with
`-addnode=<ip>:17335`. Regtest needs no peers.

## Tested

In the build environment (no physical GPU available) the miner was run on the
PoCL OpenCL CPU driver: the kernel matched the reference hash bit for bit, and
it mined regtest blocks (including one with a SegWit transaction) and testnet
blocks at the starting difficulty, all accepted by a second node. Expect much
higher speed on a real graphics card.
