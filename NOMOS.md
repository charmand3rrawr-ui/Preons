# Nomos (NMS)

Nomos is a cryptocurrency forked from Litecoin Core 0.21.5, named for *nomos*,
"law", in honor of **Themis**, the Titaness of divine law, order and fair
judgment. Its guiding idea: the ledger is the law, and the law binds everyone
equally, including whoever has the most computing power.

The genesis block of every Nomos network carries the message:

> Themis 29/Nov/2026: Nomos, one law for all, unbent by any single hand

and its only output is a provably unspendable `OP_RETURN "Themis"`.

## What is different from Litecoin

| | Litecoin | Nomos |
|---|---|---|
| Proof-of-work | scrypt (N=1024) | **Themis-1568**: BLAKE3 with a 1,568-bit extended output, compressed to 256 bits |
| Block time | 2.5 minutes | **15 seconds**, difficulty re-tuned every block (LWMA, 120-block window) |
| Block reward | 50 LTC, halving every 840,000 blocks | **6 NMS every block, no halvings** |
| Total supply | 84 million LTC | **7,729,095,168,000.000000 NMS** (7.73 trillion) |
| Decimal places | 8 | **6** (smallest unit 0.000001 NMS) |
| Fees | Market rate per byte | **At least 0.0001% of the amount sent** (consensus rule) |
| Admin share | None | **20% of every block reward and its fees** goes to a fixed admin address |
| Deep reorganizations | Allowed if the other chain has more work | **Refused beyond 240 blocks** (about 1 hour), regardless of work |
| MWEB (confidential transactions) | Optional privacy extension | **Permanently disabled**: fully transparent ledger |
| Programs | `litecoind`, `litecoin-cli`, ... | `nomosd`, `nomos-cli`, `nomos-tx`, `nomos-wallet` |
| Data directory | `~/.litecoin` | `~/.nomos` (config file `nomos.conf`) |
| Addresses (main) | `L...`, `M...`, `ltc1...` | `N...`, `S...`, `nms1...` |
| Addresses (test / regtest) | `tltc1...` / `rltc1...` | `tnms1...` / `rnms1...` |
| P2P / RPC ports (main) | 9333 / 9332 | 7333 / 7332 |
| P2P / RPC ports (testnet) | 19335 / 19332 | 17335 / 17332 |
| P2P / RPC ports (regtest) | 19444 / 19443 | 17444 / 17443 |
| Soft forks (P2SH, CSV, SegWit, Taproot, ...) | Activated over the years | Active from block 1 |

Unchanged from Litecoin: SHA-256d transaction IDs and block IDs, secp256k1
signatures, the UTXO model and the wallet.

## Economics

* **Reward:** every block creates 6 NMS (Themis's sacred number). There are no
  halvings. Issuance stops at the supply cap, which at 6 NMS every 15 seconds
  is roughly 610,000 years away.
* **Supply:** 7,729,095,168,000.000000 NMS. Each NMS has **6 decimal places**
  (1 NMS = 1,000,000 base units), honoring Themis's number 6, so the cap is
  7,729,095,168,000,000,000 base units. That is close to the largest value the
  64-bit amounts used by every node can hold (about 9.2 quintillion base
  units), which is why the supply cannot also be a million times larger.
* **Fee defaults** (relay fee, dust limit, wallet fallback fee) were scaled to
  the new unit so they are worth the same in NMS as in Litecoin.
* **Fee:** every transaction must pay at least one millionth (0.0001%) of the
  total value of its outputs, rounded up to the next base unit. Because the
  chain cannot tell a payment from the sender's change, change is counted too.
  The wallet adds this automatically; a transaction paying less is invalid.
* **Admin share:** the coinbase of every block must pay at least 20% of the
  block's reward (6 NMS plus all fees) to the admin address written into
  `consensus.nomosAdminScript` in `src/chainparams.cpp`. The miner keeps 80%:
  4.8 NMS plus 80% of fees. A block that underpays the admin is invalid, and
  the address can only change by every node upgrading to new rules.
  * Test networks use a test key held by the project owner.
  * **The main-network address is a placeholder.** Before any public launch,
    create an address on your own computer (`nomos-cli createwallet admin`,
    then `nomos-cli -rpcwallet=admin getnewaddress`), put its `scriptPubKey`
    (from `getaddressinfo`) into `CMainParams`, rebuild and re-mine the
    genesis block.
* **Block time:** 15 seconds. Difficulty is recalculated every block from the
  last 120 blocks (LWMA), so the pace recovers within minutes when GPUs join or
  leave. Blocks may be at most 2 minutes ahead of the network's clock, so keep
  every node's clock synced (normal internet time sync is enough).
* `getblockchaininfo` reports all of this under `"nomos"`, and
  `getblocktemplate` adds `nomos_admin_script` / `nomos_admin_amount` for
  external miners.

## Themis-1568 proof-of-work

```
W = BLAKE3-XOF(key = derive_key("Nomos 2026-11-29 proof-of-work wide v1 (Themis)"), header80)[0 .. 196 bytes]
P = BLAKE3    (key = derive_key("Nomos 2026-11-29 proof-of-work compress v1 (Themis)"), W)   -> 256 bits
valid if P (little-endian) <= target(nBits)
```

* 196 bytes = **1,568 bits**, as requested.
* The second step matters: the first 32 bytes of a BLAKE3 extended output are
  exactly the normal 256-bit hash, so simply truncating would ignore the other
  1,312 bits. Hashing all 196 bytes again makes every bit count.
* The two `derive_key` contexts make the Nomos PoW unique to Nomos: hardware or
  precomputation for plain BLAKE3 elsewhere cannot be reused directly.
* Implementation: `src/crypto/nomos_pow.{h,cpp}`, used by
  `CBlockHeader::GetPoWHash()` in `src/primitives/block.cpp`.

**What the extra length does and does not buy.** BLAKE3's internal state is 256
bits, so its security tops out at roughly 128-bit collision resistance and
256-bit preimage resistance whatever output length you ask for. Reading out
1,568 bits does not make it harder to break; it only makes each hash slightly
more work (about 8 BLAKE3 compressions per attempt instead of 1). It is safe,
and it satisfies the spec, but it is not extra security. The real security of
a PoW coin comes from the total hash power securing it.

## Finality: protecting history from a majority miner

Pure proof-of-work follows "most work wins", so anyone with more than half the
hash power can secretly mine a longer chain and replace recent history (a 51%
attack). Nomos adds a finality rule in `CChainState::FindMostWorkChain`
(`src/validation.cpp`):

* A node will **never** switch to a competing chain that would undo more than
  `nMaxReorgDepth` blocks of its current chain (240 on main and testnet,
  about one hour of 15-second blocks).
* The rejected branch is marked invalid permanently, so it cannot be retried.

What this means in practice:

* Once a transaction is 240 blocks deep (about an hour), no miner, however
  powerful, can make running nodes reverse it.
* Within those first 240 blocks, a majority miner can still reorder or drop
  recent transactions. Wait for 240 confirmations for large payments.
* A majority miner can still refuse to include ("censor") new transactions and
  collect all new rewards for as long as they hold the majority. No
  proof-of-work design can fully prevent that.
* Trade-off: if the network is split (for example a long internet outage) for
  more than 240 blocks, the two halves cannot automatically merge back; node
  operators must pick a side with `invalidateblock` / `reconsiderblock`.
* A brand-new node syncing from scratch has no history yet, so it can still be
  fed a fake chain. Hard-coded checkpoints (`checkpointData` in
  `src/chainparams.cpp`) should be added at each release to cover that.

On regtest you can change the limit with `-maxreorgdepth=<n>` (0 disables it).

## Build (Linux)

```
sudo apt-get install build-essential libtool autotools-dev automake pkg-config \
  bsdmainutils python3 libevent-dev libboost-dev libboost-system-dev \
  libboost-filesystem-dev libboost-thread-dev libsqlite3-dev libdb5.3++-dev
./autogen.sh
./configure --without-gui --with-incompatible-bdb --disable-bench
make -j"$(nproc)"
```

Binaries are in `src/`: `nomosd`, `nomos-cli`, `nomos-tx`, `nomos-wallet`.

## Mine locally

The quickest way to see it work is `contrib/nomos/demo-regtest.sh`, which
starts a private regtest node, creates a wallet, mines blocks with the CPU,
sends a transaction, and demonstrates that a deep rewrite is refused.

By hand:

```
src/nomosd -regtest -daemon -fallbackfee=0.0001
src/nomos-cli -regtest createwallet miner
ADDR=$(src/nomos-cli -regtest getnewaddress)
src/nomos-cli -regtest generatetoaddress 101 "$ADDR"   # CPU mining
src/nomos-cli -regtest getbalance
src/nomos-cli -regtest stop
```

Use `-testnet` instead of `-regtest` for a network with real difficulty
adjustment that several of your own computers can join with `-addnode=<ip>`.

## Time Lab: a sped-up test network

`contrib/nomos/timelab` runs a private network whose clock is sped up (60x by
default, up to 1000x), with mainnet-style difficulty retargeting, CPU miners,
payments between wallets and the Network Watch dashboard. A chain day of
blocks, retargets and coinbase maturity takes minutes. It runs with Docker or
straight from a build; see `contrib/nomos/timelab/README.md`. The node options
behind it (`-timeaccel`, `-timeaccelepoch`, `-retarget`) are regtest-only.

## Mining hardware

* **CPU**: `generatetoaddress` (single-threaded, for testing), or the GPU miner
  below running on an OpenCL CPU driver to use all cores.
* **GPU**: `contrib/nomos/gpu-miner/` is an OpenCL miner for NVIDIA, AMD and
  Intel graphics cards. See its README.
* **Spare hard-drive space**: needs a different consensus design
  (proof-of-space, as in Chia). Planned as a later phase.
