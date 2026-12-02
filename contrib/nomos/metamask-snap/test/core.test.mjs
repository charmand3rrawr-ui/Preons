// Unit tests for the wallet core (src/nomos.js).   node --test test/
import assert from 'node:assert/strict';
import { describe, it } from 'node:test';

import { bech32 } from '@scure/base';
import { HDKey } from '@scure/bip32';
import { mnemonicToSeedSync } from '@scure/bip39';

import * as N from '../src/nomos.js';

const m = HDKey.fromMasterSeed(mnemonicToSeedSync('test test test test test test test test test test test ball'));
const acct = N.deriveAccount('regtest', { quantum: m.derive("m/44'/1'"), classic: m.derive("m/84'/1'") }, 0);

describe('amounts and fees', () => {
  it('parses and formats 6-decimal NMS', () => {
    assert.equal(N.parseNMS('1.5'), 1_500_000n);
    assert.equal(N.parseNMS('.000001'), 1n);
    assert.equal(N.parseNMS('7729095168000'), 7_729_095_168_000_000_000n);
    for (const bad of ['', '-1', '1.0000001', '1e3', 'abc', '1.2.3']) assert.throws(() => N.parseNMS(bad));
    assert.equal(N.formatNMS(1_500_000n), '1.5');
    assert.equal(N.formatNMS(1n), '0.000001');
  });
  it('matches the consensus fee rule ceil(0.0001% of outputs)', () => {
    assert.equal(N.requiredFee(0n), 0n);
    assert.equal(N.requiredFee(1n), 1n);
    assert.equal(N.requiredFee(1_000_000n), 1n);
    assert.equal(N.requiredFee(1_000_001n), 2n);
  });
});

describe('addresses', () => {
  it('derives the same addresses the node accepted in regtest-e2e', () => {
    assert.equal(acct.quantum.address, 'rnms1zjj6g8dl7sea56xv5qk3ry2axwj6qjut0xtfr6snkr8umsa0xpc7sq74z3f');
    assert.equal(acct.classic.address, 'rnms1qanzjvshhgn30dap5kvdkternn9cxm93f8rhscf');
    assert.equal(acct.quantum.mldsaPublicKey.length, N.MLDSA_PUBKEY_SIZE);
  });
  it('uses a different secp256k1 key for the quantum-safe and classic addresses', () => {
    const q = m.derive("m/44'/1'/0'/0/0");
    assert.notDeepEqual(q.publicKey, acct.classic.publicKey);
  });
  it('decodes every address type of the right network only', () => {
    assert.deepEqual(N.addressToScript('regtest', acct.quantum.address), acct.quantum.scriptPubKey);
    assert.deepEqual(N.addressToScript('regtest', acct.classic.address), acct.classic.scriptPubKey);
    assert.throws(() => N.addressToScript('main', acct.quantum.address));
    // witness v2 with a bech32 (not bech32m) checksum is invalid
    assert.throws(() => N.addressToScript('regtest', bech32.encode('rnms', [2, ...bech32.toWords(new Uint8Array(32))])));
    const mainAcct = N.deriveAccount('main', { quantum: m.derive("m/44'/1568'"), classic: m.derive("m/84'/1568'") }, 0);
    assert.match(mainAcct.quantum.address, /^nms1z/u);
    assert.match(mainAcct.classic.address, /^nms1q/u);
    assert.throws(() => N.addressToScript('main', 'Nxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx'));
  });
});

describe('payments', () => {
  const coin = (value, who = acct.quantum, i = 0) => ({ txid: `${i}`.padStart(64, 'a'), vout: i, value: String(value), scriptPubKey: N.hex.encode(who.scriptPubKey) });
  it('ignores coins that are not this account\'s', () => {
    const foreign = { ...coin(9_000_000_000), scriptPubKey: `0014${'11'.repeat(20)}` };
    assert.throws(() => N.planPayment({ network: 'regtest', account: acct, utxos: [foreign], to: acct.classic.address, amount: 1n }), /Not enough/u);
  });
  it('pays the consensus fee plus the relay fee and signs verifiably', () => {
    const p = N.planPayment({ network: 'regtest', account: acct, utxos: [coin(5_000_000)], to: acct.classic.address, amount: 2_000_000n });
    N.signTransaction(p.tx, acct);
    assert.ok(N.verifyTransaction(p.tx));
    const outs = p.tx.outputs.reduce((s, o) => s + o.value, 0n);
    assert.equal(outs + p.fee, 5_000_000n);
    assert.ok(p.fee >= N.requiredFee(outs) + BigInt(N.vsize(p.tx)) - 5n, 'fee covers consensus + ~1 unit/vbyte');
  });
  it('folds dust change into the fee', () => {
    const p = N.planPayment({ network: 'regtest', account: acct, utxos: [coin(2_002_000)], to: acct.classic.address, amount: 2_000_000n });
    assert.equal(p.tx.outputs.length, 1);
    assert.equal(p.change, 0n);
  });
});
