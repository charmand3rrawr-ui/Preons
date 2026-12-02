# Nomos for MetaMask (Snap)

MetaMask only speaks Ethereum on its own. Nomos is a UTXO chain (a Litecoin
fork), not an EVM chain, so it cannot be added to MetaMask as a "custom
network". Instead it plugs in as a **MetaMask Snap**: a small, sandboxed
extension that runs inside MetaMask. This one gives MetaMask:

* a **quantum-safe Nomos address** (`nms1z...`, ML-DSA-65) and a classic one
  (`nms1q...`, for wallets that cannot pay `nms1z`), both made from the
  MetaMask **Secret Recovery Phrase**, so the usual MetaMask backup covers them;
* **signing**: MetaMask shows each payment (recipient, amount, fee, change)
  and nothing is signed until you approve it;
* a **home page** inside MetaMask (Snaps menu, Nomos) with your addresses.

The Snap never touches the network. The website (the Nomos Sherpa page,
`contrib/nomos/launcher`) looks up your coins on its local Nomos node and
broadcasts what the Snap signed. The Snap only spends coins locked to its own
keys and builds the transaction itself, so a website cannot make it pay
anything other than what MetaMask shows.

## Use it

1. Start the Sherpa page (`contrib/nomos/launcher`, see its README).
2. In **Wallet network**, press **Connect MetaMask**. MetaMask asks to install
   the Nomos Snap, then asks once whether the page may see your Nomos address.
3. Receive to the address shown. Send with **Send with MetaMask**: approve the
   payment in MetaMask, and the page broadcasts it.

### Which MetaMask

| MetaMask | Works? |
|---|---|
| **MetaMask Flask** (developer edition) | Yes, today. The Sherpa page serves the Snap itself (`local:http://127.0.0.1:8640/snap/`). |
| Regular MetaMask | Only after the Snap is published on npm **and** approved by MetaMask (see below). Until then the page tells you to use Flask. |
| MetaMask Mobile | Not for third-party Snaps at the time of writing. |

## Keys and addresses

| | Path | Address |
|---|---|---|
| Quantum-safe | `m/44'/1568'/0'/0/i` | ML-DSA-65 key derived from that secp256k1 key exactly as `nomosd` does (`seed = TaggedHash("Nomos/ML-DSA-65/seed", key)`), witness v2, `nms1z...` |
| Classic | `m/84'/1568'/0'/0/i` | P2WPKH, `nms1q...` |

Testnet and regtest use coin type `1'` instead of `1568'`. The two address
types use **different** secp256k1 keys, so spending from the classic address
(which reveals its public key) never weakens the quantum-safe one. Change
always goes back to the quantum-safe address.

Coin type 1568 (after Themis-1568) is **not registered in SLIP-44**; register
it before launch (a pull request to `satoshilabs/slips`) so other wallets do
not pick the same number.

## Fees and size

Fee = the consensus fee (0.0001% of the coins spent, rounded up) + 1 base unit
(0.000001 NMS) per virtual byte. A quantum-safe input carries a 3,309-byte
signature and a 1,952-byte public key, about 1,350 vbytes, so a one-input
payment costs about 0.0015 NMS plus 0.0001% of the amount. Signing takes well
under a second in MetaMask.

## RPC methods (for other websites)

```js
await ethereum.request({ method: 'wallet_requestSnaps', params: { 'npm:@nomos-themis/metamask-snap': {} } });
const acct = await ethereum.request({ method: 'wallet_invokeSnap', params: {
  snapId: 'npm:@nomos-themis/metamask-snap',
  request: { method: 'nomos_getAccount', params: { network: 'main' } } } });
// acct.quantum.address, acct.quantum.scriptPubKey, acct.classic.address, ...

const signed = await ethereum.request({ method: 'wallet_invokeSnap', params: {
  snapId: 'npm:@nomos-themis/metamask-snap',
  request: { method: 'nomos_signTransaction', params: {
    network: 'main',
    utxos: [{ txid, vout, value: '1250000' /* base units */, scriptPubKey }],
    to: 'nms1z...', amount: '1.25' /* NMS */ } } } });
// signed.hex -> sendrawtransaction on a Nomos node
```

`nomos_disconnect` forgets the calling website's permission.

## Build and test

```sh
npm ci
npm run build          # dist/bundle.js and the manifest shasum (committed, so the Sherpa page works without Node.js)
npm test               # wallet core + the built Snap in MetaMask's Snap simulator
NOMOS_BIN=../../../src npm run test:node      # signs real spends that a regtest nomosd accepts
NOMOS_BIN=../../../src npm run test:launcher  # the Sherpa page in Chromium, end to end
```

## Publishing for regular MetaMask

1. `npm publish --access public` from this folder (package `@nomos-themis/metamask-snap`;
   change the name in `package.json` and `snap.manifest.json` if you publish
   under another npm account, then `npm run build`).
2. Get a security audit (MetaMask asks for one before allowlisting Snaps that manage keys) and
   apply to the MetaMask Snaps allowlist.
3. Start the Sherpa page with `--metamask-snap npm:@nomos-themis/metamask-snap`.

The cryptography is `@noble/post-quantum` (ML-DSA-65), `@noble/curves`
(secp256k1) and `@scure/*`, all audited, dependency-free libraries.
