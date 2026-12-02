// Runs the built Snap (dist/bundle.js) inside MetaMask's Snap simulator.
//   npm run build && npm test
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { join, normalize } from 'node:path';
import { after, before, describe, it } from 'node:test';

import { NodeThreadExecutionService } from '@metamask/snaps-controllers/node';
import { installSnap as simInstall } from '@metamask/snaps-simulation';

const ROOT = join(import.meta.dirname, '..');
// Addresses of account 0 for the simulator's default Secret Recovery Phrase
// ("test test ... ball"); test/regtest-e2e.mjs checks the same ones against a real nomosd.
const QUANTUM = 'rnms1zjj6g8dl7sea56xv5qk3ry2axwj6qjut0xtfr6snkr8umsa0xpc7sq74z3f';
const CLASSIC = 'rnms1qanzjvshhgn30dap5kvdkternn9cxm93f8rhscf';
const ORIGIN = 'http://127.0.0.1:8640';

let server;
let snapId;
before(async () => {
  server = createServer(async (req, res) => {
    try {
      const file = normalize(join(ROOT, decodeURIComponent(new URL(req.url, 'http://x').pathname)));
      if (!file.startsWith(ROOT)) throw new Error('outside');
      res.end(await readFile(file));
    } catch {
      res.statusCode = 404;
      res.end();
    }
  });
  await new Promise((r) => server.listen(0, '127.0.0.1', r));
  snapId = `local:http://127.0.0.1:${server.address().port}`;
});
after(() => server.close());

const installSnap = () => simInstall(snapId, { executionService: NodeThreadExecutionService });

async function connect(snap) {
  const res = snap.request({ origin: ORIGIN, method: 'nomos_getAccount', params: { network: 'regtest' } });
  const ui = await res.getInterface();
  assert.equal(ui.type, 'confirmation');
  await ui.ok();
  return (await res).response.result;
}

describe('Nomos Snap', () => {
  it('asks once per website before sharing addresses', async () => {
    const snap = await installSnap();
    const acct = await connect(snap);
    assert.equal(acct.quantum.address, QUANTUM);
    assert.equal(acct.classic.address, CLASSIC);
    assert.equal(acct.quantum.path, "m/44'/1'/0'/0/0");
    const again = await snap.request({ origin: ORIGIN, method: 'nomos_getAccount', params: { network: 'regtest' } });
    assert.equal(again.response.result.quantum.address, QUANTUM);
    await snap.close();
  });

  it('refuses addresses when the user declines', async () => {
    const snap = await installSnap();
    const res = snap.request({ origin: 'https://other.example', method: 'nomos_getAccount', params: { network: 'main' } });
    await (await res.getInterface()).cancel();
    assert.equal((await res).response.error.code, 4001);
    await snap.close();
  });

  it('shows the payment and signs only after confirmation', async () => {
    const snap = await installSnap();
    const acct = await connect(snap);
    const utxos = [
      { txid: 'aa'.repeat(32), vout: 0, value: '5000000', scriptPubKey: acct.quantum.scriptPubKey },
      { txid: 'bb'.repeat(32), vout: 1, value: '900000000', scriptPubKey: `0014${'11'.repeat(20)}` }, // not ours: ignored
    ];
    const res = snap.request({
      origin: ORIGIN,
      method: 'nomos_signTransaction',
      params: { network: 'regtest', utxos, to: CLASSIC, amount: '1.25' },
    });
    const ui = await res.getInterface();
    assert.equal(ui.type, 'confirmation');
    const text = JSON.stringify(ui.content);
    assert.match(text, /Send 1\.25 NMS/u);
    assert.ok(text.includes(CLASSIC));
    assert.match(text, /1 quantum-safe \(ML-DSA-65\)/u);
    await ui.ok();
    const out = (await res).response.result;
    assert.equal(out.amount, '1.25');
    assert.match(out.txid, /^[0-9a-f]{64}$/u);
    assert.ok(out.hex.length / 2 > 5000, 'carries an ML-DSA-65 signature and public key');
    await snap.close();
  });

  it('signs nothing when the user rejects the payment', async () => {
    const snap = await installSnap();
    const acct = await connect(snap);
    const res = snap.request({
      origin: ORIGIN,
      method: 'nomos_signTransaction',
      params: { network: 'regtest', utxos: [{ txid: 'aa'.repeat(32), vout: 0, value: '5000000', scriptPubKey: acct.quantum.scriptPubKey }], to: CLASSIC, amount: '1' },
    });
    await (await res.getInterface()).cancel();
    const r = await res;
    assert.equal(r.response.error.code, 4001);
    await snap.close();
  });

  it('rejects a payment the coins cannot cover', async () => {
    const snap = await installSnap();
    const acct = await connect(snap);
    const res = await snap.request({
      origin: ORIGIN,
      method: 'nomos_signTransaction',
      params: { network: 'regtest', utxos: [{ txid: 'aa'.repeat(32), vout: 0, value: '1000', scriptPubKey: acct.quantum.scriptPubKey }], to: CLASSIC, amount: '1' },
    });
    assert.match(res.response.error.message, /Not enough/u);
    await snap.close();
  });

  it('shows the main-network addresses on its MetaMask home page', async () => {
    const snap = await installSnap();
    const page = await snap.onHomePage();
    const text = JSON.stringify(page.getInterface().content);
    assert.match(text, /nms1z[0-9a-z]{58}/u);
    assert.match(text, /nms1q[0-9a-z]{38}/u);
    await snap.close();
  });
});
