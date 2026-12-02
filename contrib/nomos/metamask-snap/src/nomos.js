// Nomos (NMS) wallet core used by the MetaMask Snap: keys, addresses,
// transaction building and signing. Pure functions, no MetaMask APIs, so the
// same code runs in the Snap and in the Node.js tests.
//
// Consensus rules mirrored here (see NOMOS.md and src/ in this repository):
//   - Quantum-safe outputs are witness version 2 with a 32-byte program
//     program = TaggedHash("Nomos/ML-DSA-65/pubkey", ML-DSA-65 public key)
//     and are spent with witness [ML-DSA-65 signature || sighash byte, public key].
//     The signature is over the BIP143 digest with scriptCode OP_2 <program>,
//     made under the FIPS 204 context string "Nomos/witness-v2/ML-DSA-65/tx".
//   - The ML-DSA-65 key is derived from a secp256k1 private key:
//     seed = TaggedHash("Nomos/ML-DSA-65/seed", private key), keys = KeyGen_internal(seed).
//   - Every transaction pays at least ceil(0.0001% of its outputs) as fee.
//   - Amounts have 6 decimal places (1 NMS = 1,000,000 base units).

import { secp256k1 } from '@noble/curves/secp256k1.js';
import { ripemd160 } from '@noble/hashes/legacy.js';
import { sha256 } from '@noble/hashes/sha2.js';
import { ml_dsa65 } from '@noble/post-quantum/ml-dsa.js';
import { base58check as makeBase58check, bech32, bech32m, hex } from '@scure/base';
import { HDKey } from '@scure/bip32';

export const COIN = 1_000_000n;
export const DECIMALS = 6;
export const MLDSA_CONTEXT = utf8('Nomos/witness-v2/ML-DSA-65/tx');
export const MLDSA_PUBKEY_SIZE = 1952;
export const MLDSA_SIG_SIZE = 3309;
export const SIGHASH_ALL = 1;
const base58check = makeBase58check(sha256);

/**
 * Networks. coinType is the BIP44 coin type used under the MetaMask Secret
 * Recovery Phrase. 1568 (after Themis-1568) is not yet registered in SLIP-44;
 * test networks use the shared testnet coin type 1.
 */
export const NETWORKS = {
  main: { name: 'Nomos', hrp: 'nms', p2pkh: 53, p2sh: [5, 63], coinType: 1568 },
  test: { name: 'Nomos testnet', hrp: 'tnms', p2pkh: 111, p2sh: [196, 58], coinType: 1 },
  regtest: { name: 'Nomos regtest', hrp: 'rnms', p2pkh: 111, p2sh: [196, 58], coinType: 1 },
};

/** Derivation roots: quantum-safe keys under BIP44, classic segwit keys under BIP84. */
export function rootPaths(network) {
  const c = `${getNetwork(network).coinType}'`;
  return { quantum: ['m', "44'", c], classic: ['m', "84'", c] };
}

export function getNetwork(network) {
  const n = NETWORKS[network];
  if (!n) throw new Error(`Unknown Nomos network "${network}". Use main, test or regtest.`);
  return n;
}

// ------------------------------------------------------------------ bytes

export function utf8(s) {
  return new TextEncoder().encode(s);
}

export function concat(...parts) {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let o = 0;
  for (const p of parts) {
    out.set(p, o);
    o += p.length;
  }
  return out;
}

export function sha256d(b) {
  return sha256(sha256(b));
}

export function hash160(b) {
  return ripemd160(sha256(b));
}

const TAG_CACHE = new Map();
/** BIP340-style tagged hash: SHA256(SHA256(tag) || SHA256(tag) || data). */
export function taggedHash(tag, data) {
  let t = TAG_CACHE.get(tag);
  if (!t) {
    const h = sha256(utf8(tag));
    t = concat(h, h);
    TAG_CACHE.set(tag, t);
  }
  return sha256(concat(t, data));
}

function u32(n) {
  const b = new Uint8Array(4);
  new DataView(b.buffer).setUint32(0, n, true);
  return b;
}

function i64(n) {
  const b = new Uint8Array(8);
  new DataView(b.buffer).setBigInt64(0, BigInt(n), true);
  return b;
}

function varint(n) {
  if (n < 0xfd) return Uint8Array.of(n);
  if (n <= 0xffff) return Uint8Array.of(0xfd, n & 0xff, n >> 8);
  return concat(Uint8Array.of(0xfe), u32(n));
}

function varbytes(b) {
  return concat(varint(b.length), b);
}

// ------------------------------------------------------------- amounts

/** "1.5" -> 1500000n. Rejects more than 6 decimals, signs and junk. */
export function parseNMS(text) {
  const s = String(text).trim();
  if (!/^\d+(\.\d{0,6})?$/u.test(s) && !/^\.\d{1,6}$/u.test(s)) {
    throw new Error('Amount must be a positive number with at most 6 decimals');
  }
  const [whole, frac = ''] = s.split('.');
  return BigInt(whole || '0') * COIN + BigInt((frac + '000000').slice(0, 6));
}

/** 1500000n -> "1.5" */
export function formatNMS(units) {
  const u = BigInt(units);
  const neg = u < 0n;
  const a = neg ? -u : u;
  const frac = (a % COIN).toString().padStart(6, '0').replace(/0+$/u, '');
  return `${neg ? '-' : ''}${a / COIN}${frac ? `.${frac}` : ''}`;
}

/** Consensus minimum fee: ceil(value_out / 1,000,000) (0.0001%). */
export function requiredFee(valueOut) {
  const v = BigInt(valueOut);
  if (v <= 0n) return 0n;
  return (v + 999_999n) / 1_000_000n;
}

// ------------------------------------------------------------ addresses

export function mldsaKeyFromSecp256k1(privateKey) {
  const seed = taggedHash('Nomos/ML-DSA-65/seed', privateKey);
  const { publicKey, secretKey } = ml_dsa65.keygen(seed);
  seed.fill(0);
  return { publicKey, secretKey };
}

export function mldsaProgram(publicKey) {
  return taggedHash('Nomos/ML-DSA-65/pubkey', publicKey);
}

export function encodeSegwit(network, version, program) {
  const { hrp } = getNetwork(network);
  const words = [version, ...bech32.toWords(program)];
  return version === 0 ? bech32.encode(hrp, words) : bech32m.encode(hrp, words);
}

/** Witness output script: OP_n <program>. */
export function witnessScript(version, program) {
  return concat(Uint8Array.of(version === 0 ? 0 : 0x50 + version, program.length), program);
}

/** Address -> output script, for any address type the Nomos node accepts. */
export function addressToScript(network, address) {
  const net = getNetwork(network);
  const addr = String(address).trim();
  if (addr.toLowerCase().startsWith(`${net.hrp}1`)) {
    let dec;
    let isM = false;
    try {
      dec = bech32.decode(addr);
    } catch {
      dec = bech32m.decode(addr);
      isM = true;
    }
    if (dec.prefix !== net.hrp) throw new Error(`Not a ${net.name} address`);
    const [version, ...rest] = dec.words;
    const program = bech32.fromWords(rest);
    if (version > 16 || program.length < 2 || program.length > 40) throw new Error('Invalid witness program');
    if ((version === 0) === isM) throw new Error('Wrong checksum type for this witness version');
    if (version === 0 && program.length !== 20 && program.length !== 32) throw new Error('Invalid v0 witness program');
    return witnessScript(version, Uint8Array.from(program));
  }
  let raw;
  try {
    raw = base58check.decode(addr);
  } catch {
    throw new Error(`"${addr}" is not a valid ${net.name} address`);
  }
  if (raw.length !== 21) throw new Error('Invalid address length');
  const [ver] = raw;
  const h = raw.slice(1);
  if (ver === net.p2pkh) return concat(Uint8Array.of(0x76, 0xa9, 0x14), h, Uint8Array.of(0x88, 0xac));
  if (net.p2sh.includes(ver)) return concat(Uint8Array.of(0xa9, 0x14), h, Uint8Array.of(0x87));
  throw new Error(`Not a ${net.name} address`);
}

/**
 * Derive one account (index) from the two root nodes returned by
 * snap_getBip32Entropy (or any BIP32 node at the same paths).
 *   quantum: m/44'/coin'/0'/0/index  -> ML-DSA-65 key derived from it, nms1z... address
 *   classic: m/84'/coin'/0'/0/index  -> P2WPKH nms1q... address
 * Separate secp256k1 keys are used so that spending from the classic address
 * (which reveals that secp256k1 public key) never weakens the quantum-safe one.
 */
export function deriveAccount(network, roots, index = 0) {
  if (!Number.isInteger(index) || index < 0 || index >= 0x80000000) throw new Error('Invalid account index');
  const q = toHDKey(roots.quantum).derive(`m/0'/0/${index}`);
  const c = toHDKey(roots.classic).derive(`m/0'/0/${index}`);
  const mldsa = mldsaKeyFromSecp256k1(q.privateKey);
  const program = mldsaProgram(mldsa.publicKey);
  const cpub = c.publicKey;
  const h = hash160(cpub);
  const paths = rootPaths(network);
  return {
    index,
    quantum: {
      type: 'quantum',
      address: encodeSegwit(network, 2, program),
      scriptPubKey: witnessScript(2, program),
      path: `${paths.quantum.join('/')}/0'/0/${index}`,
      mldsaPublicKey: mldsa.publicKey,
      mldsaSecretKey: mldsa.secretKey,
    },
    classic: {
      type: 'classic',
      address: encodeSegwit(network, 0, h),
      scriptPubKey: witnessScript(0, h),
      path: `${paths.classic.join('/')}/0'/0/${index}`,
      publicKey: cpub,
      privateKey: c.privateKey,
    },
  };
}

/** Accepts an @scure/bip32 HDKey or a MetaMask JsonSLIP10Node / JsonBIP44Node. */
export function toHDKey(node) {
  if (node instanceof HDKey) return node;
  const strip = (x) => hex.decode(x.startsWith('0x') ? x.slice(2) : x);
  return new HDKey({
    privateKey: strip(node.privateKey),
    chainCode: strip(node.chainCode),
    depth: node.depth,
    index: node.index,
    parentFingerprint: node.parentFingerprint,
  });
}

/** Public view of an account (what the website is allowed to see). */
export function publicAccount(acct) {
  const pick = (a) => ({ type: a.type, address: a.address, scriptPubKey: hex.encode(a.scriptPubKey), path: a.path });
  return { index: acct.index, quantum: pick(acct.quantum), classic: pick(acct.classic) };
}

// --------------------------------------------------------- transactions

const QUANTUM_INPUT_VBYTES = 41 + Math.ceil((1 + 3 + MLDSA_SIG_SIZE + 1 + 3 + MLDSA_PUBKEY_SIZE) / 4);
const CLASSIC_INPUT_VBYTES = 41 + Math.ceil((1 + 1 + 72 + 1 + 33) / 4);
const DUST = 1000n; // change below this many base units goes to the fee instead

function outputBytes(o) {
  return concat(i64(o.value), varbytes(o.script));
}

export function serializeTx(tx, withWitness = true) {
  const parts = [u32(tx.version)];
  const hasWitness = withWitness && tx.inputs.some((i) => i.witness && i.witness.length);
  if (hasWitness) parts.push(Uint8Array.of(0, 1));
  parts.push(varint(tx.inputs.length));
  for (const i of tx.inputs) parts.push(hex.decode(i.txid).reverse(), u32(i.vout), varint(0), u32(i.sequence));
  parts.push(varint(tx.outputs.length));
  for (const o of tx.outputs) parts.push(outputBytes(o));
  if (hasWitness) {
    for (const i of tx.inputs) {
      const w = i.witness || [];
      parts.push(varint(w.length), ...w.map(varbytes));
    }
  }
  parts.push(u32(tx.locktime));
  return concat(...parts);
}

export function txid(tx) {
  return hex.encode(sha256d(serializeTx(tx, false)).reverse());
}

export function vsize(tx) {
  const base = serializeTx(tx, false).length;
  const total = serializeTx(tx, true).length;
  return Math.ceil((base * 3 + total) / 4);
}

/** BIP143 signature hash (also used by Nomos witness v2), SIGHASH_ALL. */
export function sighashBIP143(tx, n, scriptCode, amount, hashType = SIGHASH_ALL) {
  const prevouts = sha256d(concat(...tx.inputs.map((i) => concat(hex.decode(i.txid).reverse(), u32(i.vout)))));
  const sequences = sha256d(concat(...tx.inputs.map((i) => u32(i.sequence))));
  const outputs = sha256d(concat(...tx.outputs.map(outputBytes)));
  const inp = tx.inputs[n];
  return sha256d(
    concat(
      u32(tx.version),
      prevouts,
      sequences,
      hex.decode(inp.txid).reverse(),
      u32(inp.vout),
      varbytes(scriptCode),
      i64(amount),
      u32(inp.sequence),
      outputs,
      u32(tx.locktime),
      u32(hashType),
    ),
  );
}

function checkUtxo(u) {
  if (!/^[0-9a-f]{64}$/u.test(String(u.txid))) throw new Error('Bad UTXO txid');
  if (!Number.isInteger(u.vout) || u.vout < 0) throw new Error('Bad UTXO vout');
  const value = BigInt(u.value);
  if (value <= 0n) throw new Error('Bad UTXO value');
  return { txid: u.txid, vout: u.vout, value, scriptPubKey: String(u.scriptPubKey).toLowerCase() };
}

/**
 * Pick coins and lay out a payment. Only UTXOs locked to this account's own
 * scripts are used; anything else the website passes in is ignored.
 *
 * fee = consensus fee (0.0001% of everything spent, which covers the outputs)
 *     + relay fee (feeRate base units per vbyte, default 1).
 * Change goes back to the quantum-safe address.
 */
export function planPayment({ network, account, utxos, to, amount, feeRate = 1n, spendFrom = 'all' }) {
  const net = getNetwork(network);
  const toScript = addressToScript(network, to);
  const value = BigInt(amount);
  if (value <= 0n) throw new Error('Amount must be positive');
  const rate = BigInt(feeRate);
  if (rate < 0n || rate > 1000n) throw new Error('Fee rate must be between 0 and 1000 base units per vbyte');
  const mine = {
    [hex.encode(account.quantum.scriptPubKey)]: account.quantum,
    [hex.encode(account.classic.scriptPubKey)]: account.classic,
  };
  const seen = new Set();
  const coins = utxos
    .map(checkUtxo)
    .filter((u) => {
      const key = `${u.txid}:${u.vout}`;
      if (seen.has(key)) return false;
      seen.add(key);
      const owner = mine[u.scriptPubKey];
      return owner && (spendFrom === 'all' || owner.type === spendFrom);
    })
    .sort((a, b) => (b.value > a.value ? 1 : b.value < a.value ? -1 : 0));

  const outBytes = 8 + 1 + toScript.length;
  const changeBytes = 8 + 1 + account.quantum.scriptPubKey.length;
  let size = 10 + 1 + outBytes; // version, segwit marker, counts, locktime approx
  let total = 0n;
  const picked = [];
  for (const c of coins) {
    picked.push(c);
    total += c.value;
    size += mine[c.scriptPubKey].type === 'quantum' ? QUANTUM_INPUT_VBYTES : CLASSIC_INPUT_VBYTES;
    const fee = requiredFee(total) + rate * BigInt(size + changeBytes);
    if (total >= value + fee) break;
  }
  const feeWithChange = requiredFee(total) + rate * BigInt(size + changeBytes);
  if (total < value + feeWithChange) {
    const have = coins.reduce((s, c) => s + c.value, 0n);
    throw new Error(
      `Not enough ${net.name} confirmed: have ${formatNMS(have)} NMS, need ${formatNMS(value + feeWithChange)} NMS including the fee`,
    );
  }
  let change = total - value - feeWithChange;
  let fee = feeWithChange;
  const outputs = [{ value, script: toScript, address: String(to).trim() }];
  if (change >= DUST) {
    outputs.push({ value: change, script: account.quantum.scriptPubKey, address: account.quantum.address, change: true });
  } else {
    fee += change;
    change = 0n;
  }
  const tx = {
    version: 2,
    locktime: 0,
    inputs: picked.map((c) => ({ txid: c.txid, vout: c.vout, sequence: 0xfffffffd, value: c.value, owner: mine[c.scriptPubKey].type })),
    outputs,
  };
  return { tx, fee, change, total, value };
}

/** Sign every input of a planned transaction in place; returns the raw hex. */
export function signTransaction(tx, account, randomBytes) {
  tx.inputs.forEach((inp, n) => {
    if (inp.owner === 'quantum') {
      const prog = mldsaProgram(account.quantum.mldsaPublicKey);
      const digest = sighashBIP143(tx, n, witnessScript(2, prog), inp.value);
      const sig = ml_dsa65.sign(digest, account.quantum.mldsaSecretKey, {
        context: MLDSA_CONTEXT,
        extraEntropy: randomBytes ? randomBytes(32) : undefined,
      });
      inp.witness = [concat(sig, Uint8Array.of(SIGHASH_ALL)), account.quantum.mldsaPublicKey];
    } else if (inp.owner === 'classic') {
      const h = hash160(account.classic.publicKey);
      const scriptCode = concat(Uint8Array.of(0x76, 0xa9, 0x14), h, Uint8Array.of(0x88, 0xac));
      const digest = sighashBIP143(tx, n, scriptCode, inp.value);
      const der = secp256k1.sign(digest, account.classic.privateKey, { prehash: false, lowS: true, format: 'der' });
      inp.witness = [concat(der, Uint8Array.of(SIGHASH_ALL)), account.classic.publicKey];
    } else {
      throw new Error('Input does not belong to this account');
    }
  });
  return hex.encode(serializeTx(tx));
}

/** Verify our own signatures before handing the transaction back. */
export function verifyTransaction(tx) {
  return tx.inputs.every((inp, n) => {
    const [sigItem, pub] = inp.witness;
    const sig = sigItem.slice(0, -1);
    if (inp.owner === 'quantum') {
      const digest = sighashBIP143(tx, n, witnessScript(2, mldsaProgram(pub)), inp.value);
      return ml_dsa65.verify(sig, digest, pub, { context: MLDSA_CONTEXT });
    }
    const h = hash160(pub);
    const scriptCode = concat(Uint8Array.of(0x76, 0xa9, 0x14), h, Uint8Array.of(0x88, 0xac));
    return secp256k1.verify(sig, sighashBIP143(tx, n, scriptCode, inp.value), pub, { prehash: false, format: 'der' });
  });
}

export { hex };
