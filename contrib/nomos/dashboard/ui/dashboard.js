"use strict";
const $ = (id) => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";

try { const t = localStorage.getItem("sherpa-theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) {}
$("themeBtn").onclick = () => {
  const cur = document.documentElement.dataset.theme;
  const dark = cur ? cur === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "light" : "dark";
  try { localStorage.setItem("sherpa-theme", document.documentElement.dataset.theme); } catch (e) {}
};

/* ---------- formatting ---------- */
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
function num(x, d = 2) { if (x === null || x === undefined || isNaN(x)) return "–"; return Number(x).toLocaleString(undefined, { maximumFractionDigits: d }); }
function compact(x) {
  if (x === null || x === undefined) return "–";
  const a = Math.abs(x);
  if (a >= 1e18) return (x / 1e18).toFixed(3) + " Qi"; if (a >= 1e15) return (x / 1e15).toFixed(2) + " Qa";
  if (a >= 1e12) return (x / 1e12).toFixed(2) + " T"; if (a >= 1e9) return (x / 1e9).toFixed(2) + " B";
  if (a >= 1e6) return (x / 1e6).toFixed(2) + " M"; if (a >= 1e4) return (x / 1e3).toFixed(1) + " k";
  return num(x, 2);
}
function hashrate(h) { const u = ["H/s", "kH/s", "MH/s", "GH/s", "TH/s", "PH/s", "EH/s"]; let i = 0; h = h || 0; while (h >= 1000 && i < u.length - 1) { h /= 1000; i++; } return h.toFixed(h < 10 ? 2 : 1) + " " + u[i]; }
function bytes(b) { const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; b = b || 0; while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; } return b.toFixed(b < 10 ? 1 : 0) + " " + u[i]; }
function ago(s) { if (s === null || s === undefined) return "–"; s = Math.max(0, Math.round(s)); if (s < 90) return s + " s"; if (s < 5400) return Math.round(s / 60) + " min"; if (s < 172800) return (s / 3600).toFixed(1) + " h"; return Math.round(s / 86400) + " d"; }
function short(a, n = 10) { return a ? (a.length > 2 * n + 1 ? a.slice(0, n) + "…" + a.slice(-6) : a) : "–"; }
const LEVEL = { critical: ["bad", "✕"], warning: ["warn", "!"], info: ["info", "i"], good: ["good", "✓"] };
const pill = (level, text) => `<span class="pill ${LEVEL[level][0]}">${LEVEL[level][1]} ${esc(text)}</span>`;

/* ---------- tooltip ---------- */
const tip = $("tip");
function showTip(ev, html) { tip.innerHTML = html; tip.classList.remove("hidden"); const r = tip.getBoundingClientRect();
  let x = ev.clientX + 14, y = ev.clientY - r.height - 10; if (x + r.width > innerWidth - 8) x = ev.clientX - r.width - 14; if (y < 8) y = ev.clientY + 16;
  tip.style.left = x + "px"; tip.style.top = y + "px"; }
const hideTip = () => tip.classList.add("hidden");

/* ---------- charts (inline SVG, one series each) ---------- */
function el(tag, attrs, parent) { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; }
function niceMax(v) { if (v <= 0) return 4; const raw = v / 4, p = Math.pow(10, Math.floor(Math.log10(raw))); for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= raw) return 4 * m * p; return 40 * p; }

function barChart(box, data, { target, fmt, label }) {
  box.innerHTML = "";
  if (!data.length) { box.innerHTML = '<div class="empty">Not enough blocks yet.</div>'; return; }
  const W = box.clientWidth || 500, H = box.clientHeight || 220, L = 40, R = 8, T = 10, B = 22;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label }, box);
  const vmax = niceMax(Math.max(target * 1.5, ...data.map((d) => d.v)));
  const y = (v) => T + (H - T - B) * (1 - v / vmax);
  const g = el("g", { class: "axis" }, svg);
  for (let i = 0; i <= 4; i++) { const v = (vmax * i) / 4; el("line", { class: "gridline", x1: L, x2: W - R, y1: y(v), y2: y(v) }, g); el("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, g).textContent = fmt(v); }
  const n = data.length, slot = (W - L - R) / n, bw = Math.max(1, slot - 2);
  data.forEach((d, i) => {
    const x = L + i * slot + 1, top = y(Math.max(d.v, 0)), base = y(0);
    const hit = el("rect", { class: "hit", x: L + i * slot, y: T, width: slot, height: H - T - B }, svg);
    const h = Math.max(1, base - top), r = Math.min(4, bw / 2, h);
    el("path", { class: "bar" + (d.v > target * 2 ? " over" : ""), d: `M${x} ${base}V${top + r}q0 ${-r} ${r} ${-r}h${bw - 2 * r}q${r} 0 ${r} ${r}V${base}Z` }, svg);
    hit.addEventListener("mousemove", (ev) => showTip(ev, d.tip)); hit.addEventListener("mouseleave", hideTip);
  });
  const ty = y(target);
  el("line", { class: "target", x1: L, x2: W - R, y1: ty, y2: ty }, svg);
  el("text", { class: "target-label", x: W - R, y: ty - 5, "text-anchor": "end" }, svg).textContent = `target ${fmt(target)}`;
  const ax = el("g", { class: "axis" }, svg);
  el("text", { x: L, y: H - 6 }, ax).textContent = "#" + data[0].x;
  el("text", { x: W - R, y: H - 6, "text-anchor": "end" }, ax).textContent = "#" + data[n - 1].x;
}

function lineChart(box, data, { fmt, label }) {
  box.innerHTML = "";
  if (data.length < 2) { box.innerHTML = '<div class="empty">Not enough blocks yet.</div>'; return; }
  const W = box.clientWidth || 500, H = box.clientHeight || 220, L = 64, R = 10, T = 10, B = 22;
  const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": label }, box);
  const vmax = niceMax(Math.max(...data.map((d) => d.v)) * 1.1);
  const x = (i) => L + ((W - L - R) * i) / (data.length - 1), y = (v) => T + (H - T - B) * (1 - v / vmax);
  const g = el("g", { class: "axis" }, svg);
  for (let i = 0; i <= 4; i++) { const v = (vmax * i) / 4; el("line", { class: "gridline", x1: L, x2: W - R, y1: y(v), y2: y(v) }, g); el("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, g).textContent = fmt(v); }
  const pts = data.map((d, i) => `${x(i)},${y(d.v)}`);
  el("path", { class: "area", d: `M${x(0)},${y(0)}L${pts.join("L")}L${x(data.length - 1)},${y(0)}Z` }, svg);
  el("path", { class: "line", d: "M" + pts.join("L") }, svg);
  el("text", { x: L, y: H - 6 }, g).textContent = "#" + data[0].x;
  el("text", { x: W - R, y: H - 6, "text-anchor": "end" }, g).textContent = "#" + data[data.length - 1].x;
  const cross = el("line", { class: "cross", y1: T, y2: H - B, visibility: "hidden" }, svg);
  const dot = el("circle", { class: "dot", r: 5, visibility: "hidden" }, svg);
  const hit = el("rect", { class: "hit", x: L, y: T, width: W - L - R, height: H - T - B }, svg);
  hit.addEventListener("mousemove", (ev) => {
    const r = svg.getBoundingClientRect(), px = ((ev.clientX - r.left) / r.width) * W;
    const i = Math.max(0, Math.min(data.length - 1, Math.round(((px - L) / (W - L - R)) * (data.length - 1))));
    cross.setAttribute("x1", x(i)); cross.setAttribute("x2", x(i)); cross.setAttribute("visibility", "visible");
    dot.setAttribute("cx", x(i)); dot.setAttribute("cy", y(data[i].v)); dot.setAttribute("visibility", "visible");
    showTip(ev, data[i].tip);
  });
  hit.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); hideTip(); });
}

/* ---------- render ---------- */
let last = null;
function tile(k, v, s) { return `<div class="tile"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s}</div></div>`; }

function render(d) {
  last = d;
  const badge = $("liveBadge");
  if (!d.ok) {
    badge.className = "badge bad"; badge.lastElementChild.textContent = "Node unreachable";
    $("headline").textContent = "I can't reach the Nomos node.";
    $("alerts").innerHTML = `<li>${pill("critical", "Offline")} <span>${esc(d.error)}</span></li>`;
    return;
  }
  const crit = d.alerts.filter((a) => a.level === "critical").length, warn = d.alerts.filter((a) => a.level === "warning").length;
  badge.className = "badge " + (d.stale ? "warn" : crit ? "bad" : warn ? "warn" : "good");
  badge.lastElementChild.textContent = `${d.chain} · live · ${new Date(d.t * 1000).toLocaleTimeString()}${d.stale ? " (stale)" : ""}`;
  const lab = d.timelab, labEl = $("timelab");
  labEl.hidden = !lab;
  if (lab) {
    $("labFactor").textContent = `${lab.factor}×`;
    $("labClock").textContent = new Date(lab.node_time * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
    $("labElapsed").textContent = `${ago(lab.virtual_elapsed)} of chain time in ${ago(lab.real_elapsed)} real`;
    $("labDiff").textContent = lab.retargeting ? "retuned every block (mainnet rule)" : "fixed";
  }
  $("headline").textContent = crit ? `${crit} issue${crit > 1 ? "s need" : " needs"} your attention on the trail.` : warn ? `The trail is open, with ${warn} thing${warn > 1 ? "s" : ""} to watch.` : "Clear skies on the Nomos network.";
  $("alerts").innerHTML = d.alerts.map((a) => `<li>${pill(a.level, a.title)} <span class="muted">${esc(a.detail)}</span></li>`).join("");

  const sp = d.target_spacing, avg = d.avg_interval;
  const drift = avg ? (avg - sp) / sp : 0;
  const issued = d.supply.issued, cap = d.supply.cap;
  $("kpis").innerHTML = [
    tile("Block height", num(d.height, 0), `tip ${ago(d.tip_age)} ago${d.headers > d.height ? ` · ${d.headers - d.height} behind` : ""}`),
    tile("Avg block time", avg ? avg.toFixed(1) + " s" : "–", avg ? pill(Math.abs(drift) > 0.5 ? "warning" : "good", `${drift >= 0 ? "+" : ""}${(drift * 100).toFixed(0)}% vs ${sp} s`) : "–"),
    tile("Blocks last hour", num(d.blocks_last_hour, 0), `target ${num(d.blocks_per_hour_target, 0)}`),
    tile("Network hash rate", hashrate(d.nethash), `difficulty ${Number(d.difficulty).toPrecision(4)}${d.timelab ? ` · ≈ ${hashrate(d.nethash * d.timelab.factor)} real` : ""}`),
    tile("Throughput", num(d.tps, 3) + " tx/s", `${num(d.tx_window, 0)} txs in last ${d.window_blocks} blocks`),
    tile("Fees collected", compact(d.fees_window) + " NMS", `min fee ${+(d.fee_rate_policy * 100).toPrecision(3)}% · volume ${compact(d.volume_window)}`),
    tile("Mempool", num(d.mempool.txs, 0) + " tx", `${bytes(d.mempool.bytes)} · ${(100 * d.mempool.usage / d.mempool.maxmempool).toFixed(1)}% full`),
    tile("Peers", num(d.peers.total, 0), `${d.peers.inbound} in · ${d.peers.outbound} out`),
    tile("Quantum-safe", d.quantum && d.quantum.outs ? (100 * d.quantum.q_outs / d.quantum.outs).toFixed(0) + "%" : "–",
      d.quantum ? `of new outputs · ${d.quantum.ins ? (100 * d.quantum.q_ins / d.quantum.ins).toFixed(0) + "% of spends" : "no spends yet"} (ML-DSA-65)` : "–"),
  ].join("");

  $("btHint").textContent = `last ${d.intervals.length} blocks · dashed line = ${sp} s target`;
  barChart($("chartInterval"), d.intervals.map((b) => ({ x: b.height, v: b.seconds, tip: `Block <b>#${b.height}</b><br><b>${b.seconds} s</b> after the previous block` })),
    { target: sp, fmt: (v) => Math.round(v) + "s", label: "Seconds between recent blocks" });
  lineChart($("chartHash"), d.hash_series.map((p) => ({ x: p.height, v: p.hashps, tip: `Block <b>#${p.height}</b><br><b>${hashrate(p.hashps)}</b>` })),
    { fmt: (v) => hashrate(v).replace(/\.0+ /, " "), label: "Network hash rate over recent blocks" });

  const a = d.admin;
  if (a) $("adminHint").textContent = `${Math.round(a.expected_share * 100)}% of every block`;
  if (a) {
    const share = a.share_window;
    $("adminBody").innerHTML = `<div class="big">${a.balance !== undefined ? compact(a.balance) + " NMS" : "–"}</div>
      <div class="faint mono">${esc(a.address)}</div>
      <div class="meter" title="Share of recent rewards"><span style="width:${Math.min(100, (share || 0) * 100)}%"></span><i class="mark" style="left:${a.expected_share * 100}%"></i></div>
      <div class="faint" style="font-size:12px">${share !== null && share !== undefined ? (share * 100).toFixed(2) + "% of recent rewards" : "no rewards yet"} · rule ${(a.expected_share * 100).toFixed(0)}% (orange mark)</div>
      <dl class="kv"><dt>Earned, last ${d.window_blocks} blocks</dt><dd>${num(a.earned_window, 6)} NMS</dd>
      <dt>Unspent outputs</dt><dd>${a.utxos ?? "–"}</dd>${a.error ? `<dt>Scan</dt><dd>${esc(a.error)}</dd>` : ""}</dl>`;
  } else {
    $("adminBody").innerHTML = `<p class="muted">The genesis account is not known yet. Start the dashboard with <code>--admin-address</code>, or it is picked up automatically once nomosd reports it.</p>`;
  }

  const pct = issued && cap ? issued / cap : null;
  $("supplyBody").innerHTML = `<div class="big">${compact(issued)} NMS</div><div class="faint">issued of ${compact(cap)} NMS</div>
    <div class="meter"><span style="width:${pct ? Math.max(0.3, Math.min(100, pct * 100)) : 0}%"></span></div>
    <div class="faint" style="font-size:12px">${pct !== null ? (pct * 100 < 0.0001 ? (pct * 100).toExponential(2) : (pct * 100).toFixed(4)) + "% issued" : ""}</div>
    <dl class="kv"><dt>Unspent outputs</dt><dd>${num(d.supply.utxos, 0)}</dd><dt>Ledger height</dt><dd>${num(d.supply.height, 0)}</dd>
    <dt>Chain on disk</dt><dd>${bytes(d.size_on_disk)}</dd></dl>`;

  const f = d.forks;
  $("finalBody").innerHTML = `<div class="big">${f.max_reorg} blocks</div><div class="faint">deepest rewrite the network accepts (≈ ${ago(f.max_reorg * sp)})</div>
    <dl class="kv"><dt>Rejected chains</dt><dd>${f.invalid ? pill("warning", f.invalid) : pill("good", "0")}</dd>
    <dt>Stale forks seen</dt><dd>${f.stale}</dd>${f.invalid_tips.map((t) => `<dt>Invalid tip #${t.height}</dt><dd class="mono">${t.branchlen} block branch</dd>`).join("")}</dl>`;

  $("minerHint").textContent = `${d.miner_count} payout address${d.miner_count === 1 ? "" : "es"} · last ${d.window_blocks} blocks`;
  $("minerBody").innerHTML = d.miners.length ? d.miners.map((m) => `<div class="hbar"><span class="who mono" title="${esc(m.address)}">${esc(short(m.address))}</span>
      <div class="track"><div class="fill" style="width:${(m.share * 100).toFixed(1)}%"></div></div><span>${(m.share * 100).toFixed(1)}% · ${m.blocks}</span></div>`).join("")
    : '<div class="empty">No blocks mined yet.</div>';

  $("nodeHint").textContent = d.version || "";
  $("peerBody").innerHTML = `<dl class="kv"><dt>Connections</dt><dd>${d.peers.total} (${d.peers.inbound} in, ${d.peers.outbound} out)</dd>
    <dt>Traffic</dt><dd>↓ ${bytes(d.peers.bytes_in)} · ↑ ${bytes(d.peers.bytes_out)}</dd>
    <dt>Node uptime</dt><dd>${ago(d.uptime)}</dd><dt>Sync</dt><dd>${(d.progress * 100).toFixed(2)}%${d.ibd ? " (syncing)" : ""}</dd>
    <dt>Mempool min fee</dt><dd>${d.mempool.minfee} NMS/kB</dd>
    ${Object.entries(d.peers.versions).map(([v, c]) => `<dt>${esc(v)}</dt><dd>${c} peer${c > 1 ? "s" : ""}</dd>`).join("")}</dl>`;

  $("blocksBody").innerHTML = d.recent.map((b) => `<tr><td>#${b.height}</td><td>${ago((d.chain_t || d.t) - b.time)}</td><td class="num">${b.txs}</td>
    <td class="num">${num(b.fees, 6)}</td><td class="num">${bytes(b.size)}</td><td class="mono" title="${esc(b.miner)}">${esc(short(b.miner, 8))}</td>
    <td class="num">${b.admin_paid === null ? "–" : num(b.admin_paid, 4)}</td><td class="mono">${esc(b.hash.slice(0, 14))}…</td></tr>`).join("");
}

async function tick() {
  try { const r = await fetch("/api/kpis", { cache: "no-store" }); render(await r.json()); }
  catch (e) { render({ ok: false, error: "Dashboard server is not responding." }); }
}
/* ---------- administrator wallets: Genesis and Admin only ---------- */
let adminWallets = [], adminLocal = false;
async function loadWallets() {
  try {
    const r = await fetch("/api/admin-wallets", { cache: "no-store" });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || r.statusText);
    adminWallets = d.wallets; adminLocal = d.local;
    $("awBody").innerHTML = d.wallets.map((w) => {
      if (!w.exists) return `<div class="aw"><div class="name">${esc(w.label)} ${pill("info", "not created")}</div>
        <p class="faint" style="font-size:13px">Create it on this computer with <span class="mono">launcher/nomos_admin_wallets.py create</span>.</p></div>`;
      const lock = w.error ? pill("warning", "unavailable") : w.encrypted ? pill("good", w.locked ? "🔒 Locked" : "🔓 Unlocked for now") : pill("critical", "No passphrase");
      const ledger = w.role === "genesis" ? (d.consensus_address === w.address ? pill("good", "Receives the 20% share") : pill("warning", "Not yet in the ledger rule")) : "";
      return `<div class="aw">
        <div class="name">${w.role === "genesis" ? "🏛️" : "🗝️"} ${esc(w.label)} ${lock} ${w.quantum_safe ? pill("good", "🛡 Quantum-safe") : ""} ${ledger}</div>
        <div class="big">${w.balance !== undefined ? num(w.balance, 6) + " NMS" : "–"}</div>
        <div class="faint" style="font-size:12px">${w.immature ? `+ ${num(w.immature, 6)} maturing ` : ""}${w.pending ? `+ ${num(w.pending, 6)} pending` : ""}${w.error ? esc(w.error) : ""}&nbsp;</div>
        <div class="addr mono">${esc(w.address)}</div>
        <div class="foot"><span>node wallet ${esc(w.wallet)}</span>${adminLocal
          ? `<button class="small" data-pass="${esc(w.role)}">${w.encrypted ? "Change passphrase" : "Set passphrase"}</button>`
          : '<span title="Passphrases can only be changed on the computer running the dashboard">change passphrase on the dashboard computer</span>'}</div>
      </div>`;
    }).join("");
  } catch (e) { $("awBody").innerHTML = `<div class="muted">Wallets unavailable: ${esc(e.message)}</div>`; }
}
function openPassphrase(role) {
  const w = adminWallets.find((x) => x.role === role); if (!w) return;
  $("pwH").textContent = (w.encrypted ? "Change passphrase: " : "Set a passphrase: ") + w.label;
  $("pwIntro").textContent = w.encrypted ? "Enter the current passphrase, then the new one twice." : "This wallet has no passphrase. Choose one to lock its keys.";
  $("pwOldRow").classList.toggle("hidden", !w.encrypted);
  for (const id of ["pwOld", "pwNew", "pwNew2"]) $(id).value = "";
  $("pwErr").textContent = ""; $("pwErr").className = "pw-msg";
  $("passForm").dataset.role = role;
  $("passModal").classList.remove("hidden");
  (w.encrypted ? $("pwOld") : $("pwNew")).focus();
}
document.addEventListener("click", (ev) => { const b = ev.target.closest("[data-pass]"); if (b) openPassphrase(b.dataset.pass); });
$("pwCancel").onclick = () => $("passModal").classList.add("hidden");
$("passForm").onsubmit = async (ev) => {
  ev.preventDefault();
  const msg = $("pwErr");
  if (!$("pwNew").value) { msg.textContent = "Enter a new passphrase."; return; }
  if ($("pwNew").value !== $("pwNew2").value) { msg.textContent = "The two new passphrases do not match."; return; }
  $("pwSave").disabled = true;
  try {
    const r = await fetch(`/api/admin-wallets/${encodeURIComponent($("passForm").dataset.role)}/passphrase`, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Nomos-Watch": "1" },
      body: JSON.stringify({ old: $("pwOld").value, new: $("pwNew").value }) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || r.statusText);
    for (const id of ["pwOld", "pwNew", "pwNew2"]) $(id).value = "";
    msg.className = "pw-msg ok";
    msg.textContent = "Passphrase saved." + (d.advice ? " " + d.advice : "");
    loadWallets();
    if (!d.advice) setTimeout(() => $("passModal").classList.add("hidden"), 1200);
  } catch (e) { msg.className = "pw-msg"; msg.textContent = e.message; }
  $("pwSave").disabled = false;
};

tick(); setInterval(tick, 5000);
loadWallets(); setInterval(loadWallets, 15000);
let rt; addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => last && render(last), 150); });
