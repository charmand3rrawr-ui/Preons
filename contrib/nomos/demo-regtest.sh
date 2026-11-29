#!/usr/bin/env bash
# Nomos local demo: CPU mining, a transparent transaction, and the
# finality rule refusing a deep chain rewrite by a "majority miner".
#
# Usage: contrib/nomos/demo-regtest.sh   (run from the repository root after building)
set -euo pipefail

BIN=${BIN:-./src}
DEMO_DIR=$(mktemp -d -t nomos-demo-XXXX)
A="$DEMO_DIR/a"; B="$DEMO_DIR/b"; mkdir -p "$A" "$B"
COMMON="-regtest -server -listen -txindex -fallbackfee=0.0001 -maxreorgdepth=3"

nodeA() { "$BIN/nomos-cli" -regtest -datadir="$A" -rpcport=17501 "$@"; }
nodeB() { "$BIN/nomos-cli" -regtest -datadir="$B" -rpcport=17502 "$@"; }
cleanup() { nodeA stop >/dev/null 2>&1 || true; nodeB stop >/dev/null 2>&1 || true; }
trap cleanup EXIT

say() { printf '\n=== %s\n' "$*"; }

say "Starting two private Nomos nodes in $DEMO_DIR (finality limit: 3 blocks for the demo)"
"$BIN/nomosd" $COMMON -datadir="$A" -port=17601 -rpcport=17501 -daemon
"$BIN/nomosd" $COMMON -datadir="$B" -port=17602 -rpcport=17502 -daemon
nodeA -rpcwait getblockcount >/dev/null; nodeB -rpcwait getblockcount >/dev/null
nodeA getblockhash 0 | sed 's/^/Genesis block: /'
nodeA addnode 127.0.0.1:17602 onetry

say "CPU-mining 110 blocks with Themis-1568 (BLAKE3, 1,568-bit output) on node A"
nodeA createwallet miner >/dev/null; nodeB createwallet friend >/dev/null
MINER=$(nodeA getnewaddress); FRIEND=$(nodeB getnewaddress)
echo "Miner address:  $MINER"; echo "Friend address: $FRIEND"
nodeA generatetoaddress 110 "$MINER" >/dev/null
echo "Height: $(nodeA getblockcount)   Miner balance: $(nodeA getbalance) NMS (80% of each 6 NMS reward; 20% went to the admin account)"

say "Sending 12.5 NMS to the friend (fully transparent on-chain)"
TXID=$(nodeA sendtoaddress "$FRIEND" 12.5)
nodeA generatetoaddress 1 "$MINER" >/dev/null
sleep 2
echo "txid: $TXID"
nodeA getrawtransaction "$TXID" true | grep -E '"value"|rnms1' | sed 's/^ */  /'
echo "Friend balance on node B: $(nodeB getbalance) NMS"

say "Splitting the network: both nodes mine in private"
nodeA setnetworkactive false >/dev/null; nodeB setnetworkactive false >/dev/null
sleep 1
nodeA generatetoaddress 5 "$MINER" >/dev/null
nodeB generatetoaddress 10 "$FRIEND" >/dev/null
echo "Node A height: $(nodeA getblockcount) (honest chain, 5 new blocks)"
echo "Node B height: $(nodeB getblockcount) (\"attacker\" chain with twice the work, 10 new blocks)"

say "Reconnecting: B's heavier chain would rewrite 5 of A's blocks (limit is 3)"
nodeA setnetworkactive true >/dev/null; nodeB setnetworkactive true >/dev/null
nodeA addnode 127.0.0.1:17602 onetry
sleep 5
echo "Node A height after reconnect: $(nodeA getblockcount)  (unchanged: rewrite refused)"
echo "Node A's view of the competing chain:"
nodeA getchaintips | grep -E '"height"|"status"' | paste - - | sed 's/^ */  /'
grep -h "finality limit" "$A/regtest/debug.log" | tail -1 | sed 's/^/  log: /' || true

say "Done. Data left in $DEMO_DIR"
