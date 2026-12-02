// Full "Connect MetaMask" test: real nomosd (regtest), the real Sherpa
// launcher page in Chromium, and the built Snap running in MetaMask's Snap
// simulator behind a stand-in window.ethereum. Every MetaMask dialog is
// approved automatically.
//
//   NOMOS_BIN=/path/to/src node test/launcher-e2e.mjs [screenshot.png]

import { execFileSync, spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { createRequire } from 'node:module';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import assert from 'node:assert/strict';

import { NodeThreadExecutionService } from '@metamask/snaps-controllers/node';
import { installSnap } from '@metamask/snaps-simulation';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

const HERE = import.meta.dirname;
const BIN = process.env.NOMOS_BIN || join(HERE, '..', '..', '..', '..', 'src');
const LAUNCHER = join(HERE, '..', '..', 'launcher', 'nomos_launcher.py');
const shot = process.argv[2];
const dir = mkdtempSync(join(tmpdir(), 'nomos-mm-e2e-'));
const rpcport = 18500 + Math.floor(Math.random() * 400);
const webport = 18950 + Math.floor(Math.random() * 40);
const args = [`-datadir=${dir}`, '-regtest', `-rpcport=${rpcport}`, '-rpcuser=u', '-rpcpassword=p'];
const cli = (...a) => {
  const out = execFileSync(join(BIN, 'nomos-cli'), [...args, ...a.map(String)], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
  try {
    return JSON.parse(out);
  } catch {
    return out;
  }
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const node = spawn(join(BIN, 'nomosd'), [...args, '-listen=0', '-fallbackfee=0.0001'], { stdio: 'ignore' });
let launcher;
let browser;
try {
  for (let i = 0; ; i++) {
    try {
      cli('getblockcount');
      break;
    } catch (e) {
      if (i > 100) throw e;
      await sleep(300);
    }
  }
  cli('createwallet', 'miner');
  const minerAddr = cli('-rpcwallet=miner', 'getnewaddress');
  cli('generatetoaddress', 120, minerAddr);

  launcher = spawn('python3', [LAUNCHER, '--chain', 'regtest', '--datadir', dir, '--rpcport', rpcport, '--rpcuser', 'u',
    '--rpcpassword', 'p', '--port', webport, '--no-browser', '--no-auto'].map(String), { stdio: 'ignore' });
  const base = `http://127.0.0.1:${webport}`;
  for (let i = 0; ; i++) {
    try {
      if ((await fetch(`${base}/api/state`)).ok) break;
    } catch (e) {
      if (i > 50) throw e;
    }
    await sleep(200);
  }

  // MetaMask installs the Snap straight from the launcher page.
  const snapId = `local:${base}/snap/`;
  const snap = await installSnap(snapId, { executionService: NodeThreadExecutionService });
  const approve = async (pending) => {
    const ui = await pending.getInterface();
    await ui.ok();
    return pending;
  };
  const calls = [];

  browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 2 });
  await page.exposeFunction('__mmRequest', async (req) => {
    calls.push(req.method);
    if (req.method === 'wallet_getSnaps') return {};
    if (req.method === 'wallet_requestSnaps') {
      assert.deepEqual(Object.keys(req.params), [snapId]);
      return { [snapId]: { id: snapId, version: '0.1.0', enabled: true, blocked: false } };
    }
    if (req.method === 'wallet_invokeSnap') {
      assert.equal(req.params.snapId, snapId);
      const r = req.params.request;
      const pending = snap.request({ origin: base, method: r.method, params: r.params });
      // nomos_getAccount asks once, nomos_signTransaction always asks.
      approve(pending).catch(() => {});
      const { response } = await pending;
      if (response.error) throw new Error(response.error.message);
      return response.result;
    }
    throw new Error(`unexpected ${req.method}`);
  });
  await page.addInitScript(() => {
    window.ethereum = {
      isMetaMask: true,
      request: (req) => window.__mmRequest(req),
    };
  });
  page.on('pageerror', (e) => console.error('page error:', e));
  await page.goto(`${base}/`);
  await page.click('#mmConnect');
  await page.waitForSelector('#mmWallet:not(.hidden)', { timeout: 20000 });
  const addr = await page.textContent('#mmAddr');
  assert.match(addr, /^rnms1z/);
  console.log('connected:', addr);

  cli('-rpcwallet=miner', 'sendtoaddress', addr, 42);
  cli('generatetoaddress', 1, minerAddr);
  await page.click('#mmRefresh');
  await page.waitForFunction(() => document.querySelector('#mmBal').textContent.startsWith('42'), null, { timeout: 20000 });
  console.log('balance:', await page.textContent('#mmBal'));

  const dest = cli('-rpcwallet=miner', 'getnewaddress');
  await page.fill('#mmTo', dest);
  await page.fill('#mmAmt', '12.5');
  await page.click('#mmSendForm button[type=submit]');
  await page.waitForFunction(() => /Sent|✕/u.test(document.querySelector('#toast').textContent), null, { timeout: 30000 });
  const toast = await page.textContent('#toast');
  console.log('toast:', toast.trim());
  assert.match(toast, /Sent 12\.5 NMS/);
  const mempool = cli('getrawmempool');
  assert.equal(mempool.length, 1);
  cli('generatetoaddress', 1, minerAddr);
  const received = cli('-rpcwallet=miner', 'getreceivedbyaddress', dest);
  assert.equal(received, 12.5);
  await page.click('#mmRefresh');
  await page.waitForFunction(() => document.querySelector('#mmBal').textContent.startsWith('29.49'), null, { timeout: 20000 });
  console.log('balance after send:', await page.textContent('#mmBal'));
  if (shot) {
    await page.evaluate(() => document.querySelector('#mmCard').scrollIntoView());
    await page.locator('#mmCard').screenshot({ path: shot });
  }
  assert.ok(calls.includes('wallet_requestSnaps'));
  console.log('LAUNCHER E2E OK');
} catch (e) {
  console.error(e);
  process.exitCode = 1;
} finally {
  await browser?.close();
  launcher?.kill();
  try {
    cli('stop');
  } catch {}
  await new Promise((r) => node.on('exit', r));
  rmSync(dir, { recursive: true, force: true });
  process.exit(process.exitCode ?? 0);
}
