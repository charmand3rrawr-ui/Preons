"use strict";
/* Connect MetaMask: talks to the Nomos MetaMask Snap (contrib/nomos/metamask-snap).
 * The Snap holds the keys and shows every payment in MetaMask before signing;
 * this page only finds the coins (through the local node) and broadcasts. */
const MM = { provider: null, account: null, coins: null, snapId: null, busy: false };
const MM_STORE = "nomos-metamask-connected";

/* ---------- finding MetaMask ---------- */
const mmProviders = [];
window.addEventListener("eip6963:announceProvider", (ev) => mmProviders.push(ev.detail));
window.dispatchEvent(new Event("eip6963:requestProvider"));

function mmFindProvider() {
  const byRdns = mmProviders.find((p) => /^io\.metamask(\.flask)?$/.test(p.info.rdns));
  if (byRdns) return byRdns.provider;
  const eth = window.ethereum;
  if (!eth) return null;
  if (Array.isArray(eth.providers)) return eth.providers.find((p) => p.isMetaMask) || null;
  return eth.isMetaMask ? eth : null;
}

function mmSnapId() {
  const cfg = (state && state.metamask_snap) || "local";
  return cfg === "local" ? `local:${location.origin}/snap/` : cfg;
}

function mmNetwork() { return (state && state.chain) || "main"; }

async function mmInvoke(method, params) {
  return MM.provider.request({ method: "wallet_invokeSnap", params: { snapId: MM.snapId, request: { method, params } } });
}

function mmExplain(e) {
  const msg = (e && (e.message || e.toString())) || "Something went wrong";
  if (e && e.code === 4001) return "You declined in MetaMask.";
  if (/not allowed|not on the allowlist|allowlist|blocked|isn't supported|is not supported|Snap not found|local snaps/i.test(msg) && MM.snapId.startsWith("local:")) {
    return "This MetaMask can't install the Nomos Snap from your computer. Regular MetaMask only installs reviewed Snaps; until the Nomos Snap is published and approved, use MetaMask Flask (MetaMask's developer edition).";
  }
  if (/method not found|wallet_requestSnaps|wallet_invokeSnap/i.test(msg)) return "This MetaMask is too old for Snaps. Update MetaMask and try again.";
  return msg;
}

/* ---------- rendering ---------- */
function mmRender() {
  const on = !!MM.account;
  $("mmIntro").classList.toggle("hidden", on);
  $("mmWallet").classList.toggle("hidden", !on);
  $("mmStatus").innerHTML = on ? '<span class="pill good">● Connected</span>' : "not connected";
  if (!on) return;
  $("mmAddr").textContent = MM.account.quantum.address;
  $("mmClassic").textContent = MM.account.classic.address;
  $("mmPath").textContent = `Snap account ${MM.account.index} · ${mmNetwork()}`;
  if (!MM.coins) { $("mmBal").innerHTML = '… <small>NMS</small>'; return; }
  const bal = Number(MM.coins.balance) / 1e6;
  $("mmBal").innerHTML = `${nms(bal)} <small>NMS</small>`;
  const q = Number(MM.coins.by_script[MM.account.quantum.scriptPubKey] || 0) / 1e6;
  const c = Number(MM.coins.by_script[MM.account.classic.scriptPubKey] || 0) / 1e6;
  $("mmBalNote").textContent = c ? `${nms(q)} quantum-safe + ${nms(c)} classic · confirmed at block ${MM.coins.height}` : `confirmed at block ${MM.coins.height}`;
}

async function mmRefresh() {
  if (!MM.account) return;
  try {
    MM.coins = await api("/api/metamask/coins", { addresses: [MM.account.quantum.address, MM.account.classic.address] });
  } catch (e) { $("mmBalNote").textContent = "⚠ " + e.message; }
  mmRender();
}

/* ---------- connect / disconnect ---------- */
async function mmConnect(silent) {
  MM.provider = mmFindProvider();
  MM.snapId = mmSnapId();
  if (!MM.provider) {
    if (!silent) $("mmNote").innerHTML = 'MetaMask was not found in this browser. Install it from <a href="https://metamask.io/download/" target="_blank" rel="noopener">metamask.io</a> (or MetaMask Flask), then reload this page.';
    return;
  }
  const btn = $("mmConnect"); btn.disabled = true;
  try {
    if (silent) {
      const snaps = await MM.provider.request({ method: "wallet_getSnaps" });
      if (!snaps || !snaps[MM.snapId]) return;
    } else {
      $("mmNote").textContent = "Check MetaMask: it asks you to install the Nomos Snap, then to share your Nomos address with this page.";
      await MM.provider.request({ method: "wallet_requestSnaps", params: { [MM.snapId]: {} } });
    }
    MM.account = await mmInvoke("nomos_getAccount", { network: mmNetwork() });
    try { localStorage.setItem(MM_STORE, "1"); } catch (e) {}
    $("mmNote").textContent = "";
    mmRender();
    mmRefresh();
    if (!silent) toast("MetaMask connected", "good");
  } catch (e) {
    if (!silent) $("mmNote").textContent = mmExplain(e);
  } finally { btn.disabled = false; }
}

$("mmConnect").onclick = () => mmConnect(false);
$("mmDisconnect").onclick = async () => {
  try { await mmInvoke("nomos_disconnect", {}); } catch (e) {}
  try { localStorage.removeItem(MM_STORE); } catch (e) {}
  MM.account = null; MM.coins = null; mmRender();
};
$("mmRefresh").onclick = mmRefresh;
$("mmCopy").onclick = () => navigator.clipboard.writeText(MM.account.quantum.address).then(() => toast("Address copied", "good"));
$("mmCopyClassic").onclick = () => navigator.clipboard.writeText(MM.account.classic.address).then(() => toast("Address copied", "good"));

/* ---------- send ---------- */
$("mmSendForm").onsubmit = async (ev) => {
  ev.preventDefault();
  if (MM.busy || !MM.account) return;
  const btn = ev.submitter || ev.target.querySelector("button[type=submit]");
  let to = $("mmTo").value.trim();
  const named = (typeof wallets !== "undefined" ? wallets : []).find((w) => w.wallet === to || w.label === to);
  if (named) to = named.address;
  const amount = $("mmAmt").value.trim();
  if (!to || !amount) { toast("Enter an address and an amount", "bad"); return; }
  MM.busy = true; btn.disabled = true;
  try {
    $("mmFee").textContent = "Finding your coins…";
    const coins = await api("/api/metamask/coins", { addresses: [MM.account.quantum.address, MM.account.classic.address] });
    MM.coins = coins; mmRender();
    if (!coins.utxos.length) throw new Error("This MetaMask account has no confirmed Nomos yet.");
    $("mmFee").textContent = "Approve the payment in MetaMask…";
    const signed = await mmInvoke("nomos_signTransaction", {
      network: mmNetwork(), utxos: coins.utxos.map(({ txid, vout, value, scriptPubKey }) => ({ txid, vout, value, scriptPubKey })),
      to, amount,
    });
    $("mmFee").textContent = "Broadcasting…";
    const r = await api("/api/metamask/broadcast", { hex: signed.hex });
    toast(`Sent ${signed.amount} NMS (fee ${signed.fee}). Transaction ${r.txid.slice(0, 16)}…`, "good");
    $("mmTo").value = ""; $("mmAmt").value = "";
    setTimeout(mmRefresh, 1500);
    if (typeof refreshWallets === "function") refreshWallets();
  } catch (e) { toast(mmExplain(e), "bad"); }
  $("mmFee").textContent = "MetaMask shows the exact fee before you approve";
  MM.busy = false; btn.disabled = false;
};

/* Reconnect quietly if this page was connected before (no MetaMask pop-up). */
(async function mmBoot() {
  let was = false;
  try { was = localStorage.getItem(MM_STORE) === "1"; } catch (e) {}
  for (let i = 0; i < 20 && !state; i++) await new Promise((r) => setTimeout(r, 150));
  if (was) mmConnect(true);
  setInterval(() => { if (MM.account && !MM.busy) mmRefresh(); }, 60000);
})();
