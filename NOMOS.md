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
| Deep reorganizations | Allowed if the other chain has more work | **Refused beyond 60 blocks** (about 2.5 hours), regardless of work |
| MWEB (confidential transactions) | Optional privacy extension | **Permanently disabled**: fully transparent ledger |
| Programs | `litecoind`, `litecoin-cli`, ... | `nomosd`, `nomos-cli`, `nomos-tx`, `nomos-wallet` |
| Data directory | `~/.litecoin` | `~/.nomos` (config file `nomos.conf`) |
| Addresses (main) | `L...`, `M...`, `ltc1...` | `N...`, `S...`, `nms1...` |
| Addresses (test / regtest) | `tltc1...` / `rltc1...` | `tnms1...` / `rnms1...` |
| P2P / RPC ports (main) | 9333 / 9332 | 7333 / 7332 |
| P2P / RPC ports (testnet) | 19335 / 19332 | 17335 / 17332 |
| P2P / RPC ports (regtest) | 19444 / 19443 | 17444 / 17443 |
| Soft forks (P2SH, CSV, SegWit, Taproot, ...) | Activated over the years | Active from block 1 |

Unchanged from Litecoin: 2.5-minute blocks, 50 NMS starting reward halving every
840,000 blocks (84 million total), difficulty retarget every 3.5 days,
SHA-256d transaction IDs and block IDs, secp256k1 signatures.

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
  `nMaxReorgDepth` blocks of its current chain (60 on main and testnet).
* The rejected branch is marked invalid permanently, so it cannot be retried.

What this means in practice:

* Once a transaction is about 60 blocks deep (about 2.5 hours), no miner,
  however powerful, can make running nodes reverse it.
* Within those first 60 blocks, a majority miner can still reorder or drop
  recent transactions. Wait for 60 confirmations for large payments.
* A majority miner can still refuse to include ("censor") new transactions and
  collect all new rewards for as long as they hold the majority. No
  proof-of-work design can fully prevent that.
* Trade-off: if the network is split (for example a long internet outage) for
  more than 60 blocks, the two halves cannot automatically merge back; node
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

## Mining hardware

* **CPU**: works today via `generatetoaddress` (single-threaded, for testing).
* **GPU**: BLAKE3 is very GPU-friendly, but GPU mining needs a separate miner
  program that talks to `nomosd` via `getblocktemplate`/`submitblock` and runs
  the Themis-1568 hash on the graphics card. Not written yet.
* **Spare hard-drive space**: needs a different consensus design
  (proof-of-space, as in Chia). Not part of this version.
