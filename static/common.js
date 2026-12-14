// ---------------------------------------------------------------- theme (runs before paint)
(function () {
  const saved = localStorage.getItem("sp-theme");
  const dark = saved ? saved === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.dataset.theme = dark ? "dark" : "light";
})();

function toggleTheme() {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("sp-theme", next);
  const b = document.getElementById("themebtn");
  if (b) b.innerHTML = icon(next === "dark" ? "sun" : "moon") + `<span>${next === "dark" ? "Light" : "Dark"} mode</span>`;
}

// ---------------------------------------------------------------- api + helpers
async function api(path, opts = {}) {
  const r = await fetch(path, {
    method: opts.method || (opts.body ? "POST" : "GET"),
    headers: { "Content-Type": "application/json" },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (!r.ok) throw new Error((await r.text()) || r.statusText);
  return r.json();
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

function pill(s) { return s ? `<span class="pill ${esc(s)}">${esc(String(s).replace(/_/g, " "))}</span>` : ""; }

function fmtTime(s) { return s ? s.replace("T", " ").slice(0, 16) : ""; }

function ago(s) {
  if (!s) return "";
  const d = (Date.now() - new Date(s).getTime()) / 1000;
  if (isNaN(d)) return fmtTime(s);
  const f = (n, u) => `${Math.round(n)}${u}`;
  if (Math.abs(d) < 60) return "just now";
  const fut = d < 0, a = Math.abs(d);
  const t = a < 3600 ? f(a / 60, "m") : a < 86400 ? f(a / 3600, "h") : f(a / 86400, "d");
  return fut ? `in ${t}` : `${t} ago`;
}

function initials(name) {
  const p = String(name || "?").replace(/[^\p{L}\s]/gu, " ").trim().split(/\s+/);
  return ((p[0] || "?")[0] + (p.length > 1 ? p[p.length - 1][0] : "")).toUpperCase();
}

function avatar(name, size = "") {
  let h = 0; for (const c of String(name || "")) h = (h * 31 + c.charCodeAt(0)) % 360;
  return `<span class="avatar ${size}" style="--h:${h}">${esc(initials(name))}</span>`;
}

// Score ring (0-100)
function ring(score, size = 44) {
  const s = Math.max(0, Math.min(100, +score || 0)), r = 18, c = 2 * Math.PI * r;
  const cls = s >= 70 ? "hot" : s >= 40 ? "warm" : "cold";
  return `<span class="ring ${cls}" style="width:${size}px;height:${size}px" data-tip="Lead score ${s}/100">
    <svg viewBox="0 0 44 44"><circle cx="22" cy="22" r="${r}" class="ring-bg"/><circle cx="22" cy="22" r="${r}" class="ring-fg"
    stroke-dasharray="${(c * s / 100).toFixed(1)} ${c.toFixed(1)}" transform="rotate(-90 22 22)"/></svg><b>${s}</b></span>`;
}

// Minimal markdown renderer (headings, lists, bold, italics, code) - no external deps.
function md(src) {
  const lines = esc(src || "").split("\n");
  let html = "", list = null;
  const inline = s => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>").replace(/(^|\W)_(.+?)_(\W|$)/g, "$1<i>$2</i>$3");
  const close = () => { if (list) { html += `</${list}>`; list = null; } };
  for (const l of lines) {
    let m;
    if ((m = l.match(/^(#{1,4})\s+(.*)/))) { close(); const n = Math.min(m[1].length, 3); html += `<h${n}>${inline(m[2])}</h${n}>`; }
    else if ((m = l.match(/^\s*[-*•]\s+(.*)/))) { if (list !== "ul") { close(); html += "<ul>"; list = "ul"; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = l.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== "ol") { close(); html += "<ol>"; list = "ol"; } html += `<li>${inline(m[1])}</li>`; }
    else if (/^\s*(---|\*\*\*)\s*$/.test(l)) { close(); html += "<hr>"; }
    else if (l.trim() === "") { close(); }
    else { close(); html += `<p>${inline(l)}</p>`; }
  }
  close();
  return html;
}

// Horizontal bar chart: one series, single hue, baseline-anchored, hover tooltips, direct value labels.
function bars(obj, opts = {}) {
  let entries = Object.entries(obj || {});
  if (opts.sort !== false) entries.sort((a, b) => b[1] - a[1]);
  if (!entries.length) return empty("No data yet", "chart");
  const max = Math.max(...entries.map(e => e[1]), 1);
  const total = entries.reduce((s, e) => s + e[1], 0) || 1;
  return `<div class="bars ${opts.cls || ""}">` + entries.map(([k, v]) => {
    const lbl = k.replace(/_/g, " ");
    const share = Math.round(100 * v / total);
    return `<div class="bar" data-tip="<b>${esc(lbl)}</b><br>${v}${opts.suffix || ""}${opts.share === false ? "" : ` · ${share}% of total`}">
      <div class="lbl">${esc(lbl)}</div>
      <div class="track"><div class="fill" style="--w:${(100 * v / max).toFixed(1)}%"></div></div>
      <div class="n">${v}${opts.suffix || ""}</div></div>`;
  }).join("") + "</div>";
}

function empty(text, ic = "inbox") {
  return `<div class="empty">${icon(ic)}<span>${esc(text)}</span></div>`;
}

function table(rows, cols, render = {}) {
  if (!rows || !rows.length) return empty("Nothing here yet");
  return `<div class="table-wrap"><table><thead><tr>${cols.map(c => `<th>${c === "id" ? "" : c.replace(/_/g, " ")}</th>`).join("")}</tr></thead><tbody>` +
    rows.map(r => `<tr>${cols.map(c => `<td>${render[c] ? render[c](r[c], r)
      : c === "status" || c === "priority" ? pill(r[c])
      : c.endsWith("_at") ? `<span class="nowrap" data-tip="${esc(fmtTime(r[c]))}">${ago(r[c])}</span>`
      : esc(r[c])}</td>`).join("")}</tr>`).join("") + `</tbody></table></div>`;
}

// ---------------------------------------------------------------- icons (stroke, 24px grid)
const ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',
  chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
  chart: '<path d="M3 3v18h18"/><path d="M7 16v-5M12 16V8M17 16V6"/>',
  sliders: '<path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6"/>',
  sparkles: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 3v4M17 5h4M5 17v4M3 19h4"/>',
  send: '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
  refresh: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
  bolt: '<path d="M13 2 3 14h9l-1 8 10-12h-9z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  mail: '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 6-10 7L2 6"/>',
  phone: '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/>',
  alert: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  moon: '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/>',
  arrow: '<path d="M5 12h14M13 5l7 7-7 7"/>',
  flag: '<path d="M4 22V4M4 4h13l-2 4 2 4H4"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V3H6.5A2.5 2.5 0 0 0 4 5.5z"/><path d="M4 19.5V21h16"/>',
  dollar: '<path d="M12 2v20M17 6H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
  trend: '<path d="m22 7-8.5 8.5-5-5L2 17"/><path d="M16 7h6v6"/>',
  calendar: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
  tool: '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>',
  file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h5"/>',
  cpu: '<rect x="5" y="5" width="14" height="14" rx="2"/><path d="M9 9h6v6H9zM9 1v4M15 1v4M9 19v4M15 19v4M1 9h4M1 15h4M19 9h4M19 15h4"/>',
  inbox: '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.8 4H7.2a2 2 0 0 0-1.7 1.1z"/>',
  stop: '<circle cx="12" cy="12" r="9"/><path d="m5.6 5.6 12.8 12.8"/>',
  play: '<path d="m6 3 14 9-14 9z"/>',
  upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/>',
  logo: '<path d="M4 17 10 11l4 4 6-8"/><path d="M15 7h5v5"/>',
  undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-15-6.7L3 13"/>',
  layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
};
function icon(name, cls = "") {
  return `<svg class="ic ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name] || ""}</svg>`;
}

// ---------------------------------------------------------------- app shell
function navbar(active) {
  const pages = [["index", "Overview", "home"], ["chat", "Customer chat", "chat"], ["console", "Sales console", "users"],
    ["dashboard", "Dashboard", "chart"], ["admin", "Ops & AI quality", "sliders"]];
  const dark = document.documentElement.dataset.theme === "dark";
  document.body.classList.add("shell");
  document.body.insertAdjacentHTML("afterbegin", `
  <aside class="side">
    <a class="brand" href="/"><span class="brand-mark">${icon("logo")}</span><span><b>SalesPilot</b><small>AI sales agent</small></span></a>
    <nav>${pages.map(([p, l, ic]) => `<a href="/${p === "index" ? "" : p + ".html"}" class="${p === active ? "active" : ""}">${icon(ic)}<span>${l}</span></a>`).join("")}</nav>
    <div class="side-foot">
      <div class="aistat" id="navstatus"><span class="dot"></span><span class="small">Connecting…</span></div>
      <button class="side-btn" id="themebtn" onclick="toggleTheme()">${icon(dark ? "sun" : "moon")}<span>${dark ? "Light" : "Dark"} mode</span></button>
    </div>
  </aside>
  <div id="tip" role="tooltip"></div><div id="toasts"></div>`);
  api("/api/status").then(s => {
    const failing = s.simulate_failure && s.simulate_failure !== "none";
    document.getElementById("navstatus").innerHTML = `
      <div class="row-tight"><span class="dot ${failing ? "bad" : "ok"}"></span><b>${failing ? "Failure simulation" : "AI online"}</b></div>
      <div class="aimeta">${esc(s.provider)} · ${esc(s.models.primary)}</div>
      ${failing ? `<div class="aimeta warn">${s.simulate_failure === "all" ? "All AI down" : "Primary model down"}</div>` : ""}
      ${s.clock_offset_hours ? `<div class="aimeta">Demo clock +${s.clock_offset_hours}h</div>` : ""}`;
  }).catch(() => { document.getElementById("navstatus").innerHTML = `<div class="row-tight"><span class="dot bad"></span><b>API offline</b></div>`; });
  initTips();
}

// ---------------------------------------------------------------- tooltip
function initTips() {
  const tip = document.getElementById("tip");
  let cur = null;
  document.addEventListener("mouseover", e => {
    const t = e.target.closest("[data-tip]");
    if (t === cur) return;
    cur = t;
    if (!t) { tip.classList.remove("show"); return; }
    tip.innerHTML = t.dataset.tip; tip.classList.add("show");
  });
  document.addEventListener("mousemove", e => {
    if (!cur) return;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    let x = e.clientX + 14, y = e.clientY - h - 10;
    if (x + w > innerWidth - 8) x = e.clientX - w - 14;
    if (y < 8) y = e.clientY + 18;
    tip.style.transform = `translate(${x}px, ${y}px)`;
  });
}

// ---------------------------------------------------------------- toasts + dialogs
function toast(msg, kind = "ok") {
  const box = document.getElementById("toasts") || document.body;
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.innerHTML = icon(kind === "bad" ? "alert" : kind === "info" ? "sparkles" : "check") + `<span>${esc(msg)}</span>`;
  box.appendChild(el);
  setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 300); }, 3600);
}

function modal({ title, body = "", input = null, okText = "OK", cancelText = "Cancel", danger = false }) {
  return new Promise(resolve => {
    const d = document.createElement("dialog");
    d.className = "modal";
    d.innerHTML = `<form method="dialog">
      <h2>${esc(title)}</h2>${body ? `<p class="muted">${body}</p>` : ""}
      ${input !== null ? `<textarea rows="3" placeholder="${esc(input)}"></textarea>` : ""}
      <div class="modal-actions"><button value="cancel" class="secondary">${esc(cancelText)}</button>
      <button value="ok" class="${danger ? "danger" : ""}">${esc(okText)}</button></div></form>`;
    document.body.appendChild(d);
    d.addEventListener("close", () => {
      const ok = d.returnValue === "ok";
      const v = d.querySelector("textarea")?.value.trim();
      d.remove();
      resolve(input !== null ? (ok ? v : null) : ok);
    });
    d.showModal();
    d.querySelector("textarea")?.focus();
  });
}

// ---------------------------------------------------------------- tabs
function tabs(rootId, onChange) {
  const root = document.getElementById(rootId);
  root.addEventListener("click", e => {
    const b = e.target.closest(".tab"); if (!b) return;
    root.querySelectorAll(".tab").forEach(x => x.classList.toggle("active", x === b));
    document.querySelectorAll(`[data-panel-of="${rootId}"]`).forEach(p => p.hidden = p.dataset.panel !== b.dataset.tab);
    onChange && onChange(b.dataset.tab);
  });
}
