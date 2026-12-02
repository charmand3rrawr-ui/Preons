// Nomos for MetaMask: Snap entry point.
//
// JSON-RPC methods (call with wallet_invokeSnap):
//   nomos_getAccount      { network, index? }            -> addresses (asks once per website)
//   nomos_signTransaction { network, index?, utxos, to, amount, feeRate?, spendFrom? }
//                                                         -> { hex, txid, fee, vsize } after the user confirms
//   nomos_disconnect      {}                              -> forget this website's permission
//
// The Snap never touches the network: the website supplies the unspent coins
// (from its own Nomos node) and broadcasts the signed transaction. MetaMask
// shows the payment the Snap actually signs, so a website cannot change it.

import { DialogType, InvalidParamsError, MethodNotFoundError, UserRejectedRequestError } from '@metamask/snaps-sdk';
import { Box, Copyable, Divider, Heading, Row, Text } from '@metamask/snaps-sdk/jsx';

import {
  deriveAccount,
  formatNMS,
  getNetwork,
  parseNMS,
  planPayment,
  publicAccount,
  rootPaths,
  signTransaction,
  txid as getTxid,
  verifyTransaction,
  vsize,
} from './nomos.js';

async function getState() {
  const s = await snap.request({ method: 'snap_manageState', params: { operation: 'get' } });
  return s || { approved: {} };
}

async function setState(s) {
  await snap.request({ method: 'snap_manageState', params: { operation: 'update', newState: s } });
}

async function loadAccount(network, index) {
  const paths = rootPaths(network);
  const [quantum, classic] = await Promise.all(
    [paths.quantum, paths.classic].map((path) =>
      snap.request({ method: 'snap_getBip32Entropy', params: { path, curve: 'secp256k1' } }),
    ),
  );
  return deriveAccount(network, { quantum, classic }, index);
}

function readParams(params) {
  const p = params && typeof params === 'object' ? params : {};
  const network = p.network ?? 'main';
  try {
    getNetwork(network);
  } catch (e) {
    throw new InvalidParamsError(e.message);
  }
  const index = p.index ?? 0;
  if (!Number.isInteger(index) || index < 0 || index > 1000) throw new InvalidParamsError('index must be 0 to 1000');
  return { ...p, network, index };
}

const T = (text) => Text({ children: text });
const short = (a) => (a.length > 24 ? `${a.slice(0, 12)}…${a.slice(-8)}` : a);

async function ensureApproved(origin, network) {
  const state = await getState();
  if (state.approved?.[origin]) return;
  const ok = await snap.request({
    method: 'snap_dialog',
    params: {
      type: DialogType.Confirmation,
      content: Box({
        children: [
          Heading({ children: 'Connect to Nomos' }),
          T(`${origin} wants to see your ${getNetwork(network).name} addresses and balance.`),
          T('It can ask you to approve payments, but it can never send Nomos without your confirmation here.'),
        ],
      }),
    },
  });
  if (!ok) throw new UserRejectedRequestError();
  state.approved = { ...(state.approved || {}), [origin]: Date.now() };
  await setState(state);
}

async function getAccount(origin, params) {
  const { network, index } = readParams(params);
  await ensureApproved(origin, network);
  const acct = await loadAccount(network, index);
  return { network, ...publicAccount(acct) };
}

async function signTx(origin, params) {
  const p = readParams(params);
  await ensureApproved(origin, p.network);
  if (!Array.isArray(p.utxos) || p.utxos.length === 0 || p.utxos.length > 500) {
    throw new InvalidParamsError('utxos must be a list of 1 to 500 unspent coins');
  }
  if (typeof p.to !== 'string' || typeof p.amount !== 'string') {
    throw new InvalidParamsError('to (address) and amount (NMS, as a decimal string) are required');
  }
  if (!['all', 'quantum', 'classic'].includes(p.spendFrom ?? 'all')) throw new InvalidParamsError('spendFrom must be all, quantum or classic');
  const net = getNetwork(p.network);
  const account = await loadAccount(p.network, p.index);
  let plan;
  try {
    plan = planPayment({
      network: p.network,
      account,
      utxos: p.utxos,
      to: p.to,
      amount: parseNMS(p.amount),
      feeRate: BigInt(p.feeRate ?? 1),
      spendFrom: p.spendFrom ?? 'all',
    });
  } catch (e) {
    throw new InvalidParamsError(e.message);
  }
  const quantumInputs = plan.tx.inputs.filter((i) => i.owner === 'quantum').length;
  const classicInputs = plan.tx.inputs.length - quantumInputs;
  const ok = await snap.request({
    method: 'snap_dialog',
    params: {
      type: DialogType.Confirmation,
      content: Box({
        children: [
          Heading({ children: `Send ${formatNMS(plan.value)} NMS` }),
          T(`Requested by ${origin} on ${net.name}.`),
          Divider({}),
          T('To'),
          Copyable({ value: p.to.trim() }),
          Row({ label: 'Amount', children: T(`${formatNMS(plan.value)} NMS`) }),
          Row({ label: 'Network fee', children: T(`${formatNMS(plan.fee)} NMS`) }),
          Row({ label: 'Total', children: T(`${formatNMS(plan.value + plan.fee)} NMS`) }),
          Row({
            label: 'Change back to you',
            children: T(plan.change > 0n ? `${formatNMS(plan.change)} NMS to ${short(account.quantum.address)}` : 'none'),
          }),
          Row({
            label: 'Signatures',
            children: T(
              [quantumInputs && `${quantumInputs} quantum-safe (ML-DSA-65)`, classicInputs && `${classicInputs} classic`]
                .filter(Boolean)
                .join(', '),
            ),
          }),
        ],
      }),
    },
  });
  if (!ok) throw new UserRejectedRequestError();
  const hexTx = signTransaction(plan.tx, account, (n) => crypto.getRandomValues(new Uint8Array(n)));
  if (!verifyTransaction(plan.tx)) throw new Error('Signature self-check failed; nothing was signed');
  return {
    hex: hexTx,
    txid: getTxid(plan.tx),
    fee: formatNMS(plan.fee),
    amount: formatNMS(plan.value),
    change: formatNMS(plan.change),
    vsize: vsize(plan.tx),
  };
}

export const onRpcRequest = async ({ origin, request }) => {
  switch (request.method) {
    case 'nomos_getAccount':
      return getAccount(origin, request.params);
    case 'nomos_signTransaction':
      return signTx(origin, request.params);
    case 'nomos_disconnect': {
      const state = await getState();
      if (state.approved) delete state.approved[origin];
      await setState(state);
      return true;
    }
    default:
      throw new MethodNotFoundError({ method: request.method });
  }
};

export const onHomePage = async () => {
  const acct = await loadAccount('main', 0);
  return {
    content: Box({
      children: [
        Heading({ children: 'Nomos (NMS)' }),
        T('Your Nomos addresses come from your MetaMask Secret Recovery Phrase, so your usual MetaMask backup covers them.'),
        Divider({}),
        T('Quantum-safe address (ML-DSA-65). Use this one to receive:'),
        Copyable({ value: acct.quantum.address }),
        T('Classic address (secp256k1), for older wallets that cannot pay nms1z addresses:'),
        Copyable({ value: acct.classic.address }),
        Divider({}),
        T('To see balances and send, open the Nomos Sherpa wallet page and press "Connect MetaMask".'),
      ],
    }),
  };
};
