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

function pill(s) { return s ? `<span class="pill ${esc(s)}">${esc(s.replace(/_/g, " "))}</span>` : ""; }

// Minimal markdown renderer (headings, lists, bold, italics) - no external deps.
function md(src) {
  const lines = esc(src || "").split("\n");
  let html = "", list = null;
  const inline = s => s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|\W)_(.+?)_(\W|$)/g, "$1<i>$2</i>$3");
  const close = () => { if (list) { html += `</${list}>`; list = null; } };
  for (const l of lines) {
    let m;
    if ((m = l.match(/^(#{1,3})\s+(.*)/))) { close(); html += `<h${m[1].length}>${inline(m[2])}</h${m[1].length}>`; }
    else if ((m = l.match(/^\s*[-*]\s+(.*)/))) { if (list !== "ul") { close(); html += "<ul>"; list = "ul"; } html += `<li>${inline(m[1])}</li>`; }
    else if ((m = l.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== "ol") { close(); html += "<ol>"; list = "ol"; } html += `<li>${inline(m[1])}</li>`; }
    else if (l.trim() === "") { close(); }
    else { close(); html += `<p>${inline(l)}</p>`; }
  }
  close();
  return html;
}

function bars(obj, opts = {}) {
  const entries = Object.entries(obj || {});
  if (!entries.length) return `<p class="muted small">No data yet</p>`;
  const max = Math.max(...entries.map(e => e[1]), 1);
  return `<div class="${opts.cls || ""}">` + entries.map(([k, v]) =>
    `<div class="bar"><div class="lbl" title="${esc(k)}">${esc(k.replace(/_/g, " "))}</div><div class="track"><div class="fill" style="width:${(100 * v / max).toFixed(1)}%"></div></div><div class="n">${v}${opts.suffix || ""}</div></div>`
  ).join("") + "</div>";
}

function navbar(active) {
  const pages = [["index", "Home"], ["chat", "Customer chat"], ["console", "Sales console"], ["dashboard", "Dashboard"], ["admin", "Ops & AI quality"]];
  document.body.insertAdjacentHTML("afterbegin",
    `<nav><span class="logo">SalesPilot</span>${pages.map(([p, l]) => `<a href="/${p === "index" ? "" : p + ".html"}" class="${p === active ? "active" : ""}">${l}</a>`).join("")}<span class="status" id="navstatus"></span></nav>`);
  api("/api/status").then(s => {
    const fail = s.simulate_failure !== "none" ? ` · <b style="color:var(--bad)">FAILURE SIM: ${s.simulate_failure}</b>` : "";
    const clock = s.clock_offset_hours ? ` · clock +${s.clock_offset_hours}h` : "";
    document.getElementById("navstatus").innerHTML = `AI: ${esc(s.provider)} (${esc(s.models.primary)})${clock}${fail}`;
  }).catch(() => {});
}

function fmtTime(s) { return s ? s.replace("T", " ").slice(0, 16) : ""; }
