// Shakespeare UI. Reads the event log of each run; never calls models itself.
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const ICONS = {
  instagram: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="3" width="18" height="18" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.5" cy="6.5" r="1" fill="currentColor"/></svg>',
  email: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/></svg>',
  linkedin: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M8 10v7M8 7v.01M12 17v-4a2 2 0 0 1 4 0v4M12 10v7"/></svg>',
  default: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 20l4-1 11-11-3-3L5 16l-1 4z"/><path d="M14 6l3 3"/></svg>',
};
const STATIONS = [
  { key: "spec", name: "The part", tag: "Stage 1 · Specification" },
  { key: "build", name: "Training", tag: "Stage 3 · Code generation" },
  { key: "audition", name: "Audition", tag: "Stage 4 · Testing & QA" },
  { key: "deploy", name: "Takes a seat", tag: "Stage 6 · Deployment" },
];

let state = { modules: {}, playing: new Set(), hiring: null, compares: [], cmpIdx: 0, attempt: 0, newSeat: null };

// ---------- highlighting ----------
function highlight(text, hits) {
  text = String(text || "");
  const spans = (hits || []).map((h) => [h.start, h.end]).filter(([s, e]) => e > s).sort((a, b) => a[0] - b[0]);
  const merged = [];
  for (const [s, e] of spans) {
    const last = merged[merged.length - 1];
    if (last && s <= last[1]) last[1] = Math.max(last[1], e);
    else merged.push([s, e]);
  }
  let out = "", pos = 0;
  for (const [s, e] of merged) {
    out += esc(text.slice(pos, s)) + '<mark class="slop">' + esc(text.slice(s, e)) + "</mark>";
    pos = e;
  }
  return out + esc(text.slice(pos));
}

// ---------- status + modules ----------
async function loadStatus() {
  const s = await (await fetch("/api/status")).json();
  $("#brandName").textContent = s.brand;
  $("#mockBanner").hidden = !s.mock;
  const writer = s.writer_base_url === "openai" ? s.writer_model : `${s.writer_model} (local)`;
  $("#pills").innerHTML =
    `<span class="pill ${s.mock ? "mock" : "live"}"><b>${s.mock ? "MOCK" : "LIVE"}</b></span>` +
    `<span class="pill">memory <b>${esc(s.memory === "gbrain" ? "GBrain" : "JSON")}</b></span>` +
    `<span class="pill">writer <b>${esc(writer)}</b></span>`;
  $("#memPill").textContent = s.memory === "gbrain" ? "GBrain" : "JSON memory";
}

async function loadModules() {
  state.modules = await (await fetch("/api/modules")).json();
  renderChairs();
}

function renderChairs() {
  const mods = Object.values(state.modules);
  const seats = Math.max(4, mods.length + 1);
  let html = "";
  for (const m of mods) {
    const icon = ICONS[m.channel] || ICONS.default;
    const a = m.audition || {};
    html += `<div class="chair ${state.playing.has(m.name) ? "playing" : ""} ${state.newSeat === m.name ? "new" : ""}">
      <div class="ic">${icon}</div><div class="t">${esc(m.title)}</div>
      <div class="meta">v${m.version} · learns from ${esc(m.metric || "outcomes")}</div>
      <div class="score">slop <b>${a.slop ?? "–"}</b> vs plain ${a.baseline_slop ?? "–"}</div></div>`;
  }
  if (state.hiring) html += `<div class="chair empty hiring"><div><div class="plus">…</div><div class="small">Hiring<br>${esc(state.hiring)}</div></div></div>`;
  for (let i = mods.length + (state.hiring ? 1 : 0); i < seats; i++)
    html += `<div class="chair empty"><div><div class="plus">+</div><div class="small">Open seat</div></div></div>`;
  $("#chairs").innerHTML = html;
  $("#seatCount").textContent = `${mods.length} musician${mods.length === 1 ? "" : "s"} seated`;
}

// ---------- stations ----------
function resetStations() {
  $("#stations").innerHTML = STATIONS.map((s) => `<li id="st-${s.key}"><div class="dot"></div><div>
      <div class="st-name">${s.name}</div><div class="st-tag">${s.tag}</div><div class="st-out" id="out-${s.key}">Idle</div></div></li>`).join("");
  $("#attempt").textContent = "";
}
function station(key, status, text) {
  const li = $(`#st-${key}`);
  if (!li) return;
  li.className = status;
  li.querySelector(".dot").textContent = status === "done" ? "✓" : status === "fail" ? "✕" : "";
  if (text) $(`#out-${key}`).textContent = text;
}

// ---------- prompt view ----------
function renderPrompt(messages, backend) {
  let html = "";
  for (const m of messages || []) {
    if (m.role === "system") { html += `<span class="sys">${esc(m.content)}</span>\n\n`; continue; }
    let inRules = false, inNotes = false;
    for (const line of String(m.content).split("\n")) {
      const fm = line.match(/^- \[([\w-]+)\] (.*?)(\(source: .*\))?$/);
      if (/^Rules:?$/i.test(line.trim())) inRules = true;
      if (/^Audition notes/i.test(line.trim())) inNotes = true;
      if (!line.trim()) inRules = false;
      if (fm) html += `<span class="fact">${esc(fm[2])}<span class="src">${esc(fm[3] || "")}</span></span>`;
      else if (/^Brief:/.test(line)) html += `<span class="briefl">${esc(line)}</span>\n`;
      else if (inNotes) html += `<span class="note">${esc(line)}</span>\n`;
      else if (inRules && line.startsWith("- ")) html += `<span class="rule">${esc(line)}</span>\n`;
      else html += esc(line) + "\n";
    }
  }
  $("#prompt").innerHTML = html;
  if (backend) $("#memPill").textContent = backend.startsWith("gbrain") ? "from GBrain" : `from ${backend}`;
}

// ---------- audition ----------
function sideHTML(label, r, isOurs) {
  const good = isOurs;
  const unsup = (r.unsupported || []).length;
  return `<div class="side-h"><span class="who">${label}</span>
      <span class="big ${r.slop <= 20 ? "good" : "bad"}">${r.slop}<small>slop</small></span></div>
    <div class="kv">unsupported claims <b class="${unsup ? "badn" : ""}">${unsup}</b> · rule breaks <b class="${(r.violations || []).length ? "badn" : ""}">${(r.violations || []).length}</b></div>
    <div class="text">${highlight(r.text, r.hits)}</div>
    ${unsup || (r.violations || []).length ? `<div class="flags">${(r.unsupported || []).map((u) => "⚑ " + esc(u.claim) + " — " + esc(u.why)).concat((r.violations || []).map((v) => "⚑ " + esc(v))).join("<br>")}</div>` : ""}`;
}
function renderCompare() {
  const c = state.compares[state.cmpIdx];
  if (!c) return;
  $("#auditionCard").hidden = false;
  $("#audBrief").innerHTML = `Attempt ${state.attempt} · test brief ${state.cmpIdx + 1}: <b>${esc(c.brief)}</b>`;
  $("#sideBase").innerHTML = sideHTML("Plain model, same facts", c.baseline, false);
  $("#sideOurs").innerHTML = sideHTML("Our musician", c.ours, true);
  $("#audNav").innerHTML = state.compares.map((_, i) => `<button class="${i === state.cmpIdx ? "on" : ""}" data-i="${i}">${i + 1}</button>`).join("");
}
$("#audNav").addEventListener("click", (e) => {
  const i = e.target.dataset.i;
  if (i !== undefined) { state.cmpIdx = +i; renderCompare(); }
});
function renderVerdict(rep, passed) {
  const v = $("#verdict");
  v.hidden = false;
  v.className = "verdict " + (passed ? "pass" : "fail");
  v.innerHTML = `<span class="stamp">${passed ? "PASS" : "FAIL"}</span>
    <div><div>Mean slop <b>${rep.slop}</b> vs plain model <b>${rep.baseline_slop}</b> · unsupported claims <b>${rep.unsupported_claims}</b> vs <b>${rep.baseline_unsupported_claims}</b></div>
    ${!passed && rep.notes?.length ? `<ul>${rep.notes.slice(0, 4).map((n) => `<li>${esc(n)}</li>`).join("")}</ul><div class="small muted">Notes sent back to the build agent.</div>` : ""}</div>`;
}

// ---------- performance ----------
function addPerformance(d) {
  $("#performCard").hidden = false;
  const m = state.modules[d.module] || { title: d.module };
  const el = document.createElement("div");
  el.className = "perf";
  el.innerHTML = `<div class="perf-h"><span class="t">${esc(m.title)}</span><span class="muted small">${esc(d.brief)}</span></div>
    <div class="drafts">${d.drafts.map((x, i) => `<div class="draft"><div class="badge"><span>${i === 0 ? "Best draft" : "Variant " + (i + 1)}</span><span>slop <b style="color:${x.slop <= 20 ? "var(--green)" : "var(--red)"}">${x.slop}</b></span></div>
    <div class="text">${highlight(x.text, x.hits)}</div></div>`).join("")}</div>`;
  $("#performance").appendChild(el);
}

// ---------- event loop ----------
function handle(ev) {
  const d = ev.data || {};
  switch (ev.station) {
    case "spec": station("spec", ev.status === "start" ? "running" : "done", ev.status === "start" ? "Writing the spec…" : ev.title.replace(/^Spec: /, "")); break;
    case "build":
      if (ev.status === "start") {
        state.attempt = (state.attempt || 0) + 1;
        $("#attempt").textContent = `attempt ${state.attempt}`;
        station("build", "running", "Generating the module…");
        station("audition", "", "Waiting");
        state.compares = []; $("#verdict").hidden = true;
      } else station("build", "done", ev.title);
      break;
    case "audition":
      if (ev.status === "start") station("audition", "running", "Testing against the plain model…");
      if (ev.status === "compare") {
        state.compares.push(d); state.cmpIdx = state.compares.length - 1; renderCompare();
        station("audition", "running", `Brief ${state.compares.length} scored`);
        if (d.messages) renderPrompt(d.messages);
      }
      if (ev.status === "done" || ev.status === "fail") {
        station("audition", ev.status, `${ev.status === "done" ? "Passed" : "Failed"}: slop ${d.slop} vs ${d.baseline_slop}`);
        renderVerdict(d, ev.status === "done");
      }
      break;
    case "deploy":
      station("deploy", "done", ev.title);
      state.hiring = null; state.newSeat = d.name; loadModules();
      break;
    case "conductor":
      $("#podium").classList.toggle("active", ev.status === "start" || ev.status === "done");
      $("#conductorLine").textContent = ev.status === "done" && d.plan ? `Cueing ${d.plan.length}: ` + d.plan.map((p) => (state.modules[p.module] || {}).title || p.module).join(", ") : ev.title;
      if (ev.status === "done") { state.playing = new Set((d.plan || []).map((p) => p.module)); renderChairs(); }
      break;
    case "memory": state.lastBackend = d.backend; break;
    case "musician":
      if (ev.status === "prompt") renderPrompt(d.messages, state.lastBackend);
      if (ev.status === "done") addPerformance(d);
      break;
    case "run":
      if (ev.status === "end" || ev.status === "fail") {
        if (ev.status === "fail") alert(ev.title);
        if (state.hiring && ev.status !== "fail") { state.hiring = null; renderChairs(); }
        setTimeout(() => { state.playing.clear(); $("#podium").classList.remove("active"); renderChairs(); }, 4000);
        return "end";
      }
  }
}

async function follow(runId) {
  let since = 0;
  setBusy(true);
  while (true) {
    const evs = await (await fetch(`/api/runs/${runId}/events?since=${since}`)).json();
    let ended = false;
    for (const ev of evs) { since = ev.i + 1; if (handle(ev) === "end") ended = true; }
    if (ended) break;
    await new Promise((r) => setTimeout(r, 500));
  }
  setBusy(false);
}

function setBusy(b) { $("#btnHire").disabled = b; $("#btnPerform").disabled = b; }

async function start(kind) {
  const text = $("#req").value.trim();
  if (!text) return $("#req").focus();
  if (kind === "hire") {
    resetStations(); state.attempt = 0; state.compares = [];
    $("#auditionCard").hidden = true; $("#verdict").hidden = true;
    state.hiring = text.replace(/^we need (an? )?/i, ""); state.newSeat = null; renderChairs();
  } else {
    $("#performance").innerHTML = ""; $("#auditionCard").hidden = true;
  }
  const r = await fetch(`/api/${kind}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ request: text }) });
  follow((await r.json()).run_id);
}
$("#btnHire").onclick = () => start("hire");
$("#btnPerform").onclick = () => start("perform");
$("#req").addEventListener("keydown", (e) => { if (e.key === "Enter") start(/need|writer|hire/i.test($("#req").value) ? "hire" : "perform"); });
document.querySelectorAll(".chip").forEach((c) => (c.onclick = () => { $("#req").value = c.textContent; $("#req").focus(); }));

// ---------- rehearsals (simulated) ----------
async function loadRehearsals() {
  const r = await (await fetch("/api/rehearsals")).json();
  const vs = r.versions || [];
  if (!vs.length) return;
  const w = 360, h = 70, pad = 6;
  const ys = vs.map((v) => v.outcome_rate);
  const lo = Math.min(...ys), hi = Math.max(...ys);
  const pts = vs.map((v, i) => [pad + (i * (w - 2 * pad)) / Math.max(vs.length - 1, 1), h - pad - ((v.outcome_rate - lo) / (hi - lo || 1)) * (h - 2 * pad)]);
  const path = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
  const dots = pts.map((p, i) => `<circle cx="${p[0]}" cy="${p[1]}" r="4" fill="${vs[i].status === "rolled_back" ? "#ff6f6f" : vs[i].status === "promoted" ? "#52c48b" : "#8d919c"}"/>`).join("");
  $("#rehearsals").innerHTML = `<div class="small muted">${esc(r.module || "")} · ${esc(r.metric || "")}</div>
    <svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path d="${path}" fill="none" stroke="#e3b55b" stroke-width="2"/>${dots}</svg>` +
    vs.map((v) => `<div class="reh-row"><span class="reh-v">${esc(v.version)}</span><span class="muted">${esc(v.note || "")}</span><span class="reh-st ${v.status}">${esc(v.status.replace("_", " "))}</span></div>`).join("");
}

// ---------- benchmark ----------
let bench = null, exIdx = 0;
function bars(el, systems, key, max) {
  el.innerHTML = systems.map((s) => `<div class="row ${s.ours ? "ours" : ""}"><span class="name">${esc(s.name)}</span>
    <div class="track"><div class="fill" style="width:0"></div></div><span class="val">${s[key]}</span></div>`).join("");
  requestAnimationFrame(() => el.querySelectorAll(".fill").forEach((f, i) => (f.style.width = Math.max(2, (systems[i][key] / (max || 1)) * 100) + "%")));
}
async function loadBench() {
  bench = await (await fetch("/api/bench")).json();
  if (!bench.systems) return;
  $("#benchMeta").textContent = `${bench.briefs} briefs · ${bench.generated_at || ""}`;
  bars($("#benchSlop"), bench.systems, "slop", 100);
  bars($("#benchClaims"), bench.systems, "unsupported_claims", Math.max(...bench.systems.map((s) => s.unsupported_claims), 1));
  renderExample();
}
function renderExample() {
  const ex = (bench.examples || [])[exIdx];
  if (!ex) return;
  $("#exBrief").innerHTML = `Brief: <b>${esc(ex.brief)}</b>`;
  $("#exNav").innerHTML = bench.examples.map((_, i) => `<button class="${i === exIdx ? "on" : ""}" data-i="${i}">${i + 1}</button>`).join("");
  $("#exCols").innerHTML = Object.entries(ex.outputs).map(([name, o]) => `<div class="side ${/ours|shakespeare/i.test(name) ? "ours" : ""}">
    <div class="side-h"><span class="who">${esc(name)}</span><span class="big ${o.slop <= 20 ? "good" : "bad"}">${o.slop}<small>slop</small></span></div>
    <div class="kv">unsupported claims <b class="${(o.unsupported || []).length ? "badn" : ""}">${(o.unsupported || []).length}</b></div>
    <div class="text">${highlight(o.text, o.hits)}</div></div>`).join("");
}
$("#exNav").addEventListener("click", (e) => { if (e.target.dataset.i !== undefined) { exIdx = +e.target.dataset.i; renderExample(); } });

// ---------- tabs ----------
document.querySelectorAll("button.tab").forEach((t) => (t.onclick = () => {
  document.querySelectorAll("button.tab").forEach((x) => x.classList.toggle("active", x === t));
  document.querySelectorAll(".view").forEach((v) => (v.hidden = v.id !== "view-" + t.dataset.view));
  if (t.dataset.view === "bench") loadBench();
}));

resetStations();
loadStatus();
loadModules();
loadRehearsals();
