# Nomos Time Lab

A private Nomos network whose clock runs faster than real time, so you can watch
mining, difficulty retargeting, coinbase maturity and the dashboard play out in
minutes instead of days.

At the default speed of **60x**, one real minute is one chain hour: a 15-second
block arrives about every quarter second, and the 100 blocks a new coin needs
before it can be spent (25 chain minutes) take 25 real seconds.

## What it runs

- **2 nodes** (`--nodes`) on the private regtest chain, connected to each other. Nothing
  touches mainnet or testnet.
- Each node runs with `-timeaccel=<n>`, so its clock (block timestamps, difficulty,
  mempool and peer timers) runs n times faster. All nodes share one starting point
  (`-timeaccelepoch`), so their clocks agree.
- `-retarget` turns on the mainnet difficulty rule (LWMA, retuned every block), which
  regtest normally switches off.
- A **CPU miner per node**, held to a set hash rate (`--hashrate`, default 20,000 hashes
  per real second) so the difficulty has something steady to settle on.
- **Payments** between the nodes' wallets every few chain minutes, so fees, the
  mempool and maturity get exercised.
- **Nomos Network Watch** on http://127.0.0.1:8650/, which shows a Time Lab panel with
  the speed-up and the chain clock.

Mainnet rules are unchanged: `nomosd` refuses `-timeaccel` on any chain except regtest,
and `-retarget` only exists on regtest.

## Start it

### With Docker (no build tools needed)

From the repository root:

```sh
docker compose -f contrib/nomos/timelab/docker-compose.yml up --build
```

The first build compiles Nomos and takes 10 to 20 minutes. Then open
http://127.0.0.1:8650/ (any user name, password `timelab`). Settings go in
environment variables:

```sh
TIMELAB_ACCEL=240 TIMELAB_SCENARIO=surge docker compose -f contrib/nomos/timelab/docker-compose.yml up
```

`docker compose ... down -v` deletes the lab's chain.

### Without Docker

Build `nomosd` (see `doc/build-unix.md`), then:

```sh
contrib/nomos/timelab/start-timelab.sh            # 60x, runs until Ctrl+C
contrib/nomos/timelab/start-timelab.sh --for 1d   # one chain day (24 real minutes), then a report
```

## Options

| Option | Default | What it does |
| --- | --- | --- |
| `--accel N` | 60 | Clock speed, 1 to 1000. At 240x a chain day takes 6 real minutes. |
| `--nodes N` | 2 | Nodes, each with its own miner and wallet. |
| `--scenario` | steady | `surge`: at chain hour 3 the last miner gets 4x the hash power, then leaves at hour 6. `dropout`: half the miners stop for chain hours 3 to 5. |
| `--hashrate H` | 20000 | Real hashes per second per miner; 0 means as fast as the CPU allows. |
| `--for 6h` | until Ctrl+C | Stop after this much chain time and print a report. |
| `--datadir DIR` | `~/.nomos-timelab` | Where the lab keeps its chain. Restarting carries on where it left off. |
| `--fresh` | | Delete the lab's chain and start again from the genesis block. |
| `--maxreorgdepth N` | 240 | Finality limit for the lab. |
| `--launcher` | | Also start Nomos Sherpa against node 1, to try the GPU miner and wallet screens (needs an OpenCL GPU). |
| `--no-traffic`, `--no-dashboard` | | Skip the payments or the dashboard. |

## What to expect

- **Warm-up (first 120 blocks):** difficulty sits at its floor until the LWMA window
  fills, so blocks come very fast. The status line says "warm-up".
- **Settling (next chain hour or so):** difficulty climbs until blocks average 15 seconds
  of chain time.
- **Maturity:** about 100 blocks in, the first block rewards become spendable and the lab
  prints a line saying so. Payments start after that.
- **Report:** when the lab stops it prints, and saves to `timelab-report.json`, the
  blocks mined, the recent average block time, how many recent blocks paid the 20% admin
  share, when coinbases matured and what each miner found.

A `surge` run at 240x, 8 chain hours in 2 real minutes, looks like this: difficulty went
from 5.6e-7 to 1.4e-6 when the big miner joined (2.5x the hash power), fell back to 3e-7
within about an hour of chain time after it left, and the last 240 blocks averaged 15.6
seconds.

## Using the sped-up clock yourself

The node options work on their own too:

```sh
nomosd -regtest -timeaccel=60 -retarget -daemon
nomos-cli -regtest getblockchaininfo   # "nomos": time_acceleration, node_time, real_time, difficulty_retargeting
```

Give every node in your setup the same `-timeaccelepoch=<unix time>` so their clocks
agree. Without it a node picks the current time on first start and saves it in
`<datadir>/regtest/timelab_epoch`. Block timestamps are 32-bit, so the faster the
clock, the sooner a lab reaches the year 2106: at 60x that is over a year of real
time, and `nomosd` logs how long is left when it starts.
