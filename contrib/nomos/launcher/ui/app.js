"use strict";
const TOKEN = document.querySelector('meta[name="sherpa-token"]').content;
const $ = (id) => document.getElementById(id);
const CAMP_POS = [[12, 78], [35, 62], [60, 44], [85, 20]];
const CAMP_ICON = { node: "⛺", wallet: "🎒", gear: "🧭", mine: "🏔️" };
const STATUS_ICON = { done: "✓", error: "!", active: "", pending: "" };
let state = null, wallets = [], feeRate = 0.000001, histWallet = null;

/* ---------- theme ---------- */
try { const t = localStorage.getItem("sherpa-theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) {}
$("themeBtn").onclick = () => {
  const dark = document.documentElement.dataset.theme
    ? document.documentElement.dataset.theme === "dark"
    : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "light" : "dark";
  try { localStorage.setItem("sherpa-theme", document.documentElement.dataset.theme); } catch (e) {}
};

/* ---------- helpers ---------- */
async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST", body: JSON.stringify(body),
    headers: { "Content-Type": "application/json", "X-Sherpa-Token": TOKEN } };
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])); }
function nms(x) { if (x === null || x === undefined) return "–"; return Number(x).toLocaleString(undefined, { maximumFractionDigits: 6 }); }
function rate(h) {
  if (!h) return "–";
  const u = ["H/s", "kH/s", "MH/s", "GH/s", "TH/s"]; let i = 0;
  while (h >= 1000 && i < u.length - 1) { h /= 1000; i++; }
  return h.toFixed(h < 10 ? 2 : 1) + " " + u[i];
}
function dur(s) {
  if (!s) return "–"; s = Math.floor(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`;
}
function clock(t) { return new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
function toast(msg, tone = "info") {
  const el = $("toast"); el.innerHTML = `<span class="pill ${tone}">${tone === "bad" ? "✕" : tone === "good" ? "✓" : "i"}</span> ${esc(msg)}`;
  el.classList.remove("hidden"); clearTimeout(toast.t); toast.t = setTimeout(() => el.classList.add("hidden"), 6000);
}

/* ---------- guide copy ---------- */
function guideLine(s) {
  const st = Object.fromEntries(s.steps.map((x) => [x.key, x]));
  const err = s.steps.find((x) => x.status === "error");
  if (err) return `We stopped at <b>${esc(err.title)}</b>: ${esc(err.detail)} Fix that and press <b>Try again</b>; I'll pick up from this camp.`;
  if (s.miner.running) {
    if (s.miner.blocks) return `Summit reached ${s.miner.blocks} time${s.miner.blocks > 1 ? "s" : ""}! Keep this window open and your card will keep earning Nomos.`;
    if (s.node && s.node.peers === 0 && s.chain !== "regtest") return "Your card is ready, but your node has no peers yet. Mining begins as soon as it meets another Nomos node.";
    return "We're on the summit push. Your graphics card is searching for the next block; rewards land in your wallet automatically.";
  }
  const active = s.steps.find((x) => x.status === "active");
  if (active) return `Now at <b>${esc(active.title)}</b>: ${esc(active.detail || active.subtitle)}`;
  if (st.mine.detail === "Miner paused") return "Mining is paused. Rest a moment, then press <b>Resume mining</b> when you're ready.";
  if (s.steps.every((x) => x.status === "pending")) return "Tashi delek! Press <b>Start climbing</b> and I'll set everything up for you.";
  return "Resting at camp.";
}

/* ---------- render ---------- */
function renderCamps(s) {
  $("camps").innerHTML = s.steps.map((c, i) => {
    const [x, y] = CAMP_POS[i];
    return `<li class="camp ${c.status}" style="left:${x}%;top:${y}%">
      <div class="marker ${c.status === "active" ? "pulse" : ""}" aria-hidden="true">${STATUS_ICON[c.status] || CAMP_ICON[c.key]}</div>
      <div class="label"><b>${i + 1}. ${esc(c.title)}</b><span title="${esc(c.detail || c.subtitle)}">${esc(c.detail || c.subtitle)}</span></div>
      <span class="visually-hidden">${c.status}</span></li>`;
  }).join("");
}

function renderGear(g) {
  if (!g) return;
  const list = g.opencl.length ? g.opencl : g.system.map((d) => ({ ...d, kind: "GPU", id: "–", platform: "driver needed" }));
  if (!list.length) { $("gearBody").innerHTML = `<p class="muted">No graphics card found. ${esc(g.advice || "")}</p>`; return; }
  $("gearBody").innerHTML = `<ul class="gear-list">${list.map((d) => {
    const best = g.best && d.id === g.best.id;
    const mem = d.memory_mb ? (d.memory_mb >= 1024 ? (d.memory_mb / 1024).toFixed(1) + " GB" : d.memory_mb + " MB") : "";
    return `<li><div class="chip ${esc(d.vendor || "Other")}">${esc((d.vendor || "GPU").slice(0, 5))}</div>
      <div style="min-width:0;flex:1"><div><b>${esc(d.name)}</b></div>
      <div class="faint">${esc(d.kind)} · ${esc(d.platform)}${mem ? " · " + mem : ""}${d.compute_units ? " · " + d.compute_units + " CUs" : ""}</div></div>
      ${best ? '<span class="pill good">✓ Selected</span>' : ""}</li>`;
  }).join("")}</ul>${g.advice ? `<p class="faint">${esc(g.advice)}</p>` : ""}`;
}

function render(s) {
  state = s; feeRate = Number(s.fee_rate);
  $("adminPct").textContent = Math.round(Number(s.admin_share) * 100) + "%";
  const b = $("chainBadge");
  if (s.node) {
    b.className = "badge " + (s.node.peers || s.chain === "regtest" ? "good" : "warn");
    b.lastElementChild.textContent = `${s.chain} · height ${s.node.height} · ${s.node.peers} peer${s.node.peers === 1 ? "" : "s"}`;
  } else { b.className = "badge bad"; b.lastElementChild.textContent = `${s.chain} · node offline`; }
  renderCamps(s);
  $("guideText").innerHTML = guideLine(s);
  const anyErr = s.steps.some((x) => x.status === "error");
  const started = s.steps.some((x) => x.status !== "pending");
  const m = s.miner;
  $("climbBtn").classList.toggle("hidden", m.running || (started && !anyErr && s.climbing) || (!anyErr && s.steps[2].status === "done"));
  $("climbBtn").textContent = anyErr ? "Try again" : "Start climbing";
  $("climbBtn").disabled = s.climbing;
  $("stopBtn").classList.toggle("hidden", !m.running);
  $("resumeBtn").classList.toggle("hidden", m.running || s.climbing || anyErr || s.steps[2].status !== "done");

  $("minerStatus").innerHTML = m.running ? '<span class="pill good">● Mining</span>' : m.exit !== null && m.exit !== undefined ? '<span class="pill warn">❚❚ Stopped</span>' : "not started";
  $("tRate").textContent = m.running ? rate(m.hashrate) : "–";
  $("tBlocks").textContent = m.blocks;
  $("tLast").textContent = m.last_block ? `last: #${m.last_block.height} at ${clock(m.last_block.t)}` : "none yet";
  $("tHeight").textContent = s.node ? s.node.height.toLocaleString() : "–";
  $("tPeers").textContent = s.node ? `${s.node.peers} peer(s) · difficulty ${Number(s.node.difficulty).toPrecision(3)}` : "node offline";
  $("tUp").textContent = m.running ? dur(m.uptime) : "–";
  $("tDevice").textContent = m.device || (s.gpu && s.gpu.best ? s.gpu.best.name : "–");
  if (s.miner_log.length) {
    const el = $("minerLog"), atEnd = el.scrollTop + el.clientHeight >= el.scrollHeight - 4;
    el.textContent = s.miner_log.map((l) => `${clock(l.t)}  ${l.text}`).join("\n");
    if (atEnd) el.scrollTop = el.scrollHeight;
  }
  renderGear(s.gpu);
  $("journal").innerHTML = s.journal.slice().reverse().map((j) => `<li class="${j.tone}"><time>${clock(j.t)}</time><span>${esc(j.text)}</span></li>`).join("");
  if (s.backup && $("backupModal").classList.contains("hidden") && !render.backupShown) showBackup(s.backup, true);
}

function renderWallets() {
  const grid = $("walletGrid");
  if (!wallets.length) { grid.innerHTML = '<div class="muted">No wallets yet. The Sherpa creates one for you at camp 2, or make one below.</div>'; }
  else grid.innerHTML = wallets.map((w) => `<div class="wcard">
      <div class="name">${esc(w.label)} ${w.mining ? '<span class="pill info">⛏ Mining wallet</span>' : ""}</div>
      <div style="margin:2px 0 4px">${w.quantum_safe ? '<span class="pill good" title="Receives at an ML-DSA-65 (NIST FIPS 204) address that a quantum computer cannot break">🛡 Quantum-safe</span>' : '<span class="pill warn" title="Update Nomos to give this wallet a quantum-safe address">Classic address</span>'}</div>
      <div class="bal">${nms(w.balance)} <small>NMS</small></div>
      <div class="faint" style="font-size:12px">${w.immature ? `+ ${nms(w.immature)} maturing (fresh block rewards)` : ""}${w.pending ? ` + ${nms(w.pending)} pending` : ""}${w.error ? "⚠ " + esc(w.error) : ""}&nbsp;</div>
      <div class="addr"><span class="mono">${esc(w.address)}</span><button class="small" data-copy="${esc(w.address)}" title="Copy address">Copy</button></div>
      <div class="foot"><span>${w.encrypted ? '<span class="pill good" title="Sending needs the passphrase">🔒 Passphrase</span>' : '<span class="pill warn" title="Anyone using this computer can send from it">No passphrase</span>'}</span><span class="btns"><button class="small" data-pass="${esc(w.wallet)}">${w.encrypted ? "Change passphrase" : "Set passphrase"}</button>${w.mining ? "" : `<button class="small" data-mine="${esc(w.wallet)}">Mine to this wallet</button>`}</span></div>
    </div>`).join("");
  const opts = wallets.map((w) => `<option value="${esc(w.wallet)}">${esc(w.label)} (${nms(w.balance)} NMS)</option>`).join("");
  for (const id of ["sendFrom", "histSel"]) { const el = $(id), v = el.value; el.innerHTML = opts; if (v && wallets.some((w) => w.wallet === v)) el.value = v; }
  $("walletList").innerHTML = wallets.map((w) => `<option value="${esc(w.address)}">${esc(w.label)}</option>`).join("");
  updateSendPass();
}
function updateSendPass() {
  const w = wallets.find((x) => x.wallet === $("sendFrom").value);
  $("sendPassRow").classList.toggle("hidden", !(w && w.encrypted));
}
$("sendFrom").onchange = updateSendPass;

/* ---------- passphrase modal ---------- */
function openPassphrase(name) {
  const w = wallets.find((x) => x.wallet === name); if (!w) return;
  $("pwH").textContent = w.encrypted ? `Change passphrase: ${w.label}` : `Set a passphrase: ${w.label}`;
  $("pwIntro").textContent = w.encrypted
    ? "Enter the current passphrase, then the new one twice."
    : "A passphrase locks this wallet: mining into it keeps working, and sending from it will ask for the passphrase.";
  $("pwOldRow").classList.toggle("hidden", !w.encrypted);
  for (const id of ["pwOld", "pwNew", "pwNew2"]) $(id).value = "";
  $("pwErr").textContent = "";
  $("passForm").dataset.wallet = name;
  $("passModal").classList.remove("hidden");
  (w.encrypted ? $("pwOld") : $("pwNew")).focus();
}
$("pwCancel").onclick = () => $("passModal").classList.add("hidden");
$("passForm").onsubmit = async (ev) => {
  ev.preventDefault();
  if ($("pwNew").value !== $("pwNew2").value) { $("pwErr").textContent = "The two new passphrases do not match."; return; }
  if (!$("pwNew").value) { $("pwErr").textContent = "Enter a new passphrase."; return; }
  $("pwSave").disabled = true;
  try {
    const r = await api("/api/wallets/passphrase", { wallet: $("passForm").dataset.wallet, old: $("pwOld").value, new: $("pwNew").value });
    $("passModal").classList.add("hidden");
    toast(r.advice ? "Passphrase saved. " + r.advice : "Passphrase saved.", r.advice ? "warn" : "good");
    refreshWallets();
  } catch (e) { $("pwErr").textContent = e.message; }
  for (const id of ["pwOld", "pwNew", "pwNew2"]) $(id).value = "";
  $("pwSave").disabled = false;
};

async function loadHistory() {
  const name = $("histSel").value; if (!name) return;
  try {
    const rows = await api("/api/history/" + encodeURIComponent(name));
    $("histBody").innerHTML = rows.length ? rows.map((t) => {
      const kind = { generate: "⛏ Mined", immature: "⛏ Mined (maturing)", receive: "↓ Received", send: "↑ Sent", orphan: "✕ Orphaned" }[t.category] || t.category;
      return `<tr><td>${t.time ? new Date(t.time * 1000).toLocaleString() : ""}</td><td>${kind}</td>
        <td class="num">${nms(t.amount)}</td><td class="num">${t.confirmations}</td><td class="mono">${esc((t.txid || "").slice(0, 16))}…</td></tr>`;
    }).join("") : '<tr><td colspan="5" class="faint">No activity yet.</td></tr>';
  } catch (e) { /* node offline; keep the old rows */ }
}

/* ---------- backup modal ---------- */
function showBackup(b, fromState) {
  render.backupShown = true;
  $("bkLabel").textContent = b.label; $("bkAddr").textContent = b.address; $("bkWif").textContent = b.wif;
  $("backupModal").classList.remove("hidden");
  $("bkDone").onclick = async () => {
    $("backupModal").classList.add("hidden");
    if (fromState) await api("/api/backup/dismiss", {}).catch(() => {});
  };
}
$("bkCopy").onclick = () => navigator.clipboard.writeText($("bkWif").textContent).then(() => toast("Key copied. Store it somewhere offline.", "good"));

/* ---------- actions ---------- */
$("climbBtn").onclick = () => api("/api/climb", {}).then(tick).catch((e) => toast(e.message, "bad"));
$("stopBtn").onclick = () => api("/api/mining/stop", {}).then(tick).catch((e) => toast(e.message, "bad"));
$("resumeBtn").onclick = () => api("/api/mining/start", {}).then(tick).catch((e) => toast(e.message, "bad"));
document.addEventListener("click", (ev) => {
  const c = ev.target.closest("[data-copy]");
  if (c) navigator.clipboard.writeText(c.dataset.copy).then(() => toast("Address copied", "good"));
  const pw = ev.target.closest("[data-pass]");
  if (pw) openPassphrase(pw.dataset.pass);
  const m = ev.target.closest("[data-mine]");
  if (m) api("/api/wallets/mining", { wallet: m.dataset.mine }).then(() => { toast("Rewards now go to this wallet", "good"); refreshWallets(); }).catch((e) => toast(e.message, "bad"));
});
$("newWalletForm").onsubmit = async (ev) => {
  ev.preventDefault();
  const btn = ev.submitter || ev.target.querySelector("button"); btn.disabled = true;
  $("newChecks").innerHTML = '<li class="faint">Generating a random key and checking it against every wallet and the ledger…</li>';
  try {
    const r = await api("/api/wallets", { label: $("newLabel").value, passphrase: $("newPass").value });
    $("newPass").value = "";
    if (r.advice) toast(r.advice, "warn");
    $("newChecks").innerHTML = r.checks.map((c) => `<li><span class="pill ${c.ok ? "good" : "bad"}">${c.ok ? "✓" : "✕"}</span> ${esc(c.name)} <span class="faint">· ${esc(c.detail)}</span></li>`).join("")
      + `<li><span class="pill info">✓</span> Registered <b>${esc(r.wallet.label)}</b> <span class="mono">${esc(r.wallet.address)}</span></li>`;
    $("newLabel").value = "";
    showBackup({ label: r.wallet.label, address: r.wallet.address, wif: r.wif }, false);
    refreshWallets();
  } catch (e) { $("newChecks").innerHTML = `<li><span class="pill bad">✕</span> ${esc(e.message)}</li>`; }
  btn.disabled = false;
};
function updateFee() {
  const a = Number($("sendAmt").value);
  $("feeText").textContent = a > 0 ? `Network fee ${+(feeRate * 100).toPrecision(3)}% (minimum): ${(a * feeRate).toLocaleString(undefined, { maximumFractionDigits: 6 })} NMS` : `Network fee ${+(feeRate * 100).toPrecision(3)}% of the amount, added by the wallet`;
}
$("sendAmt").oninput = updateFee;
$("sendForm").onsubmit = async (ev) => {
  ev.preventDefault();
  const btn = ev.submitter || ev.target.querySelector("button[type=submit]"); btn.disabled = true;
  try {
    const r = await api("/api/send", { from: $("sendFrom").value, to: $("sendTo").value, amount: $("sendAmt").value, passphrase: $("sendPass").value });
    $("sendPass").value = "";
    toast(`Sent. Transaction ${r.txid.slice(0, 16)}…`, "good");
    $("sendAmt").value = ""; $("sendTo").value = ""; updateFee(); refreshWallets(); loadHistory();
  } catch (e) { toast(e.message, "bad"); }
  btn.disabled = false;
};
$("histSel").onchange = loadHistory;

/* ---------- polling ---------- */
async function tick() { try { render(await api("/api/state")); } catch (e) { $("chainBadge").className = "badge bad"; $("chainBadge").lastElementChild.textContent = "launcher offline"; } }
async function refreshWallets() { try { wallets = await api("/api/wallets"); renderWallets(); loadHistory(); } catch (e) {} }
tick(); refreshWallets();
setInterval(tick, 2000);
setInterval(refreshWallets, 8000);
