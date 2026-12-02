// End-to-end check of the Snap's wallet core against a real Nomos node.
//
//   NOMOS_BIN=/path/to/src node test/regtest-e2e.mjs
//
// Starts a throwaway regtest nomosd, pays the Snap's quantum-safe and classic
// addresses (derived from MetaMask's test Secret Recovery Phrase), then has
// the Snap code build and sign spends from both and checks that the node
// accepts and mines them.

import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import assert from 'node:assert/strict';

import { HDKey } from '@scure/bip32';
import { mnemonicToSeedSync } from '@scure/bip39';

import * as N from '../src/nomos.js';

const BIN = process.env.NOMOS_BIN || join(import.meta.dirname, '..', '..', '..', '..', 'src');
const dir = mkdtempSync(join(tmpdir(), 'nomos-snap-e2e-'));
const port = 18000 + Math.floor(Math.random() * 1000);
const args = [`-datadir=${dir}`, '-regtest', `-rpcport=${port}`, '-rpcuser=u', '-rpcpassword=p'];
const cli = (...a) => {
  const out = execFileSync(join(BIN, 'nomos-cli'), [...args, ...a.map(String)], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
  try {
    return JSON.parse(out);
  } catch {
    return out;
  }
};

const node = spawn(join(BIN, 'nomosd'), [...args, '-listen=0', '-fallbackfee=0.0001', '-txindex=0'], { stdio: 'ignore' });
try {
  for (let i = 0; ; i++) {
    try {
      cli('getblockcount');
      break;
    } catch (e) {
      if (i > 100) throw e;
      await new Promise((r) => setTimeout(r, 300));
    }
  }
  cli('createwallet', 'miner');
  const minerAddr = cli('-rpcwallet=miner', 'getnewaddress');
  cli('generatetoaddress', 120, minerAddr);

  const seed = mnemonicToSeedSync('test test test test test test test test test test test ball');
  const m = HDKey.fromMasterSeed(seed);
  const roots = { quantum: m.derive("m/44'/1'"), classic: m.derive("m/84'/1'") };
  const acct = N.deriveAccount('regtest', roots, 0);
  console.log('quantum-safe address', acct.quantum.address);
  console.log('classic address     ', acct.classic.address);

  // The node must agree on what these addresses are.
  const vq = cli('validateaddress', acct.quantum.address);
  assert.equal(vq.isvalid, true);
  assert.equal(vq.scriptPubKey, N.hex.encode(acct.quantum.scriptPubKey));
  assert.equal(cli('validateaddress', acct.classic.address).scriptPubKey, N.hex.encode(acct.classic.scriptPubKey));

  cli('-rpcwallet=miner', 'sendtoaddress', acct.quantum.address, 25);
  cli('-rpcwallet=miner', 'sendtoaddress', acct.quantum.address, 4.5);
  cli('-rpcwallet=miner', 'sendtoaddress', acct.classic.address, 10);
  cli('generatetoaddress', 1, minerAddr);

  const scan = () => {
    const r = cli('scantxoutset', 'start', JSON.stringify([`addr(${acct.quantum.address})`, `addr(${acct.classic.address})`]));
    return r.unspents.map((u) => ({
      txid: u.txid,
      vout: u.vout,
      value: N.parseNMS(String(u.amount)).toString(),
      scriptPubKey: u.scriptPubKey,
    }));
  };

  const pay = (to, amount, spendFrom) => {
    const plan = N.planPayment({ network: 'regtest', account: acct, utxos: scan(), to, amount: N.parseNMS(amount), spendFrom });
    const raw = N.signTransaction(plan.tx, acct);
    assert.ok(N.verifyTransaction(plan.tx));
    const accept = cli('testmempoolaccept', JSON.stringify([raw]))[0];
    assert.equal(accept.allowed, true, JSON.stringify(accept));
    const id = cli('sendrawtransaction', raw);
    assert.equal(id, N.txid(plan.tx));
    cli('generatetoaddress', 1, minerAddr);
    assert.equal(cli('getrawmempool').includes(id), false, 'mined');
    console.log(`sent ${amount} NMS from ${spendFrom}: tx ${id.slice(0, 16)}… ${plan.tx.inputs.length} input(s), vsize ${N.vsize(plan.tx)}, fee ${N.formatNMS(plan.fee)} NMS`);
    return plan;
  };

  const back = cli('-rpcwallet=miner', 'getnewaddress'); // quantum-safe by default
  assert.ok(back.startsWith('rnms1z'));
  // 1. two quantum-safe inputs (ML-DSA-65), change back to the quantum-safe address
  pay(back, '27.25', 'quantum');
  // 2. classic (ECDSA P2WPKH) input
  pay(back, '3', 'classic');
  // 3. mixed inputs to a classic (bech32 v0) address of the node's wallet
  const classicBack = cli('-rpcwallet=miner', 'getnewaddress', '', 'bech32');
  assert.ok(classicBack.startsWith('rnms1q'));
  pay(classicBack, '8.5', 'all');

  // A transaction with a tampered amount must be rejected by consensus.
  const plan = N.planPayment({ network: 'regtest', account: acct, utxos: scan(), to: back, amount: N.parseNMS('0.5') });
  plan.tx.inputs[0].value += 1n;
  const bad = N.signTransaction(plan.tx, acct);
  assert.equal(cli('testmempoolaccept', JSON.stringify([bad]))[0].allowed, false);

  const left = scan().reduce((s, u) => s + BigInt(u.value), 0n);
  console.log(`left in the Snap account: ${N.formatNMS(left)} NMS`);
  console.log('E2E OK');
} finally {
  try {
    cli('stop');
  } catch {}
  await new Promise((r) => node.on('exit', r));
  rmSync(dir, { recursive: true, force: true });
}
