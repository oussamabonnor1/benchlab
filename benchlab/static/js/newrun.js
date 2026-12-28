// The New run page: server, profile, thinking, models, then start now or schedule.
import { $, $$, api, backendKind, backendUrl, CFG, effLabel, effLevels, esc, fmtDur, fmtSoon, latest, loadResults, modelNote, pct, plural, profileLabel, profileTotal, quantTip, readStore, reloadConfig, S, shortName, shownLevel } from "./core.js";
import { madeBy, modelLogo, namesHtml, serverApp, serverLogo } from "./logos.js";
import { closeDrawer, effMark, ICONS, openDrawer, profileMark, questionInputs, skeleton, tip, toast } from "./ui.js";
import { shownRuns } from "./ranking.js";
import { go, onPage } from "./nav.js";
import { showNext } from "./live.js";

const LAST = "benchlab.server";      // the one this browser used last: the page opens on it
const GUESS_TPS = 60; // speed assumed for a model that was never tested
const run = { backend: null, profile: "light", effort: "off", selected: new Set(), override: {}, off: new Set() }; // override, off: per benchmark
let models = [], sort = { k: "model", dir: 1 }, plan = null;
let trouble = null;      // why the server can't be used right now: "" when it can, null before it has answered

// ---------- page ----------
let wired = false;
function wire() {
  wired = true;
  setInterval(checkServer, 5000);
  $("#nr-backend").onchange = (e) => { run.backend = e.target.value; keepServer(); showServer(); run.selected.clear(); models = []; setTrouble(null); $("#nr-model-filter").value = ""; loadModels(); };
  $("#nr-seed").onchange = $("#nr-conc").onchange = updatePlan;
  const levels = effLevels();
  $("#nr-effort").insertAdjacentHTML("beforeend", levels.map((k) => `<button type="button" data-e="${esc(k)}" role="radio" title="${esc(effLabel(k))}"></button>`).join(""));
  $("#nr-ticks").innerHTML = levels.map((k) => `<span>${esc(effLabel(k))}</span>`).join("");
  $$("#nr-effort button").forEach((b) => (b.onclick = () => setEffort(b.dataset.e)));
  $("#nr-effort").onkeydown = (e) => {
    const step = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    setEffort(levels[Math.max(0, Math.min(levels.length - 1, levels.indexOf(run.effort) + step))]);
  };
  $("#nr-start").onclick = startRun;
  $("#nr-questions").onclick = openQuestions;
  $("#nr-model-filter").oninput = applyFilter;
  $("#nr-sel-all").onclick = () => selectShown(true);
  $("#nr-sel-none").onclick = () => selectShown(false);
  $("#nr-refresh").onclick = () => loadModels(true);
  $("#nr-sched").ontoggle = () => { if ($("#nr-sched").open && !$("#nr-sched-at").value) $("#nr-sched-at").value = defaultSchedTime(); $("#nr-sched-err").textContent = ""; };
  $("#nr-sched-go").onclick = scheduleRun;
}

// copyOf: an earlier run whose settings to start from
export async function loadNewRun({ copyOf } = {}) {
  if (!wired) wire();
  const servers = CFG.backends.filter((b) => b.enabled), known = (name) => servers.some((b) => b.name === name);
  $("#nr-backend").innerHTML = servers.map((b) => `<option value="${esc(b.name)}" title="${esc(b.base_url)}">${esc(b.name)} · ${esc(b.base_url.replace(/^https?:\/\//, "").replace(/\/.*$/, ""))}</option>`).join("");
  if (copyOf) copySettings(copyOf);
  if (!known(run.backend)) run.backend = [readStore(LAST), servers[0]?.name].find(known) ?? null;
  $("#nr-backend").value = run.backend;
  showServer();
  if (!CFG.profiles[run.profile]) run.profile = "light";
  await loadResults();
  renderSettings();
  $("#nr-refresh").disabled = !run.backend;
  if (run.backend) { checkServer(); loadModels(); return; }
  models = [];
  $("#nr-backend-status").textContent = "";
  $("#nr-models").innerHTML = '<div class="empty">No servers yet. <a href="#" data-goto="settings" data-section="set-servers">Add one in Settings</a> to see its models here.</div>';
  updatePlan();
}
const keepServer = () => localStorage.setItem(LAST, JSON.stringify(run.backend));
const showServer = () => { $("#nr-backend-logo").innerHTML = run.backend ? serverLogo(run.backend) : ""; };
function renderSettings() { setEffort(run.effort, true); renderProfiles(); showEdited(); }

function copySettings({ id, config: cfg }) {
  if (CFG.backends.some((b) => b.name === cfg.backend && b.enabled)) { run.backend = cfg.backend; keepServer(); }
  run.selected = new Set(cfg.models || []);
  run.profile = CFG.profiles[cfg.profile] ? cfg.profile : "light";
  run.effort = effLevels().includes(cfg.thinking) ? cfg.thinking : cfg.thinking === "on" ? "medium" : "off";
  run.override = { ...cfg.overrides };
  run.off = new Set(cfg.benchmarks ? CFG.benchmarks.map((b) => b.key).filter((k) => !cfg.benchmarks.includes(k)) : []);
  $("#nr-seed").value = "";
  $("#nr-conc").value = cfg.concurrency ?? 1;
  const b = $("#nr-prefill");
  b.innerHTML = `<span>Settings copied from <b>run #${id}</b>: server, models, profile, thinking and benchmarks, with new random questions${cfg.seed != null ? ` (type ${esc(cfg.seed)} as the seed to repeat its questions)` : ""}. Change anything you like;
    starting creates a new run and run #${id} is kept as it is.</span><button class="btn small-btn" id="nr-fresh">${ICONS.undo}Start from scratch instead</button>`;
  b.classList.remove("hidden");
  $("#nr-fresh").onclick = () => {
    b.classList.add("hidden");
    Object.assign(run, { selected: new Set(), profile: "light", effort: "off", override: {}, off: new Set() });
    $("#nr-seed").value = ""; $("#nr-conc").value = 1;
    renderSettings();
    loadModels();
  };
}

// ---------- settings ----------
function setEffort(e, quiet) {
  run.effort = effLevels().includes(e) ? e : "off";
  const at = effLevels().indexOf(run.effort);
  $("#nr-eff-label").textContent = effLabel(run.effort);
  $("#nr-effort .eff-fill").style.width = `${(at / (effLevels().length - 1)) * 100}%`;
  $$("#nr-effort button").forEach((b, i) => {
    b.classList.toggle("on", i <= at); b.classList.toggle("cur", i === at);
    b.setAttribute("aria-checked", i === at); b.tabIndex = i === at ? 0 : -1;
  });
  $("#nr-eff-note").innerHTML = run.effort === "off"
    ? ""
    : `Up to <b>${CFG.effort.budgets[run.effort].toLocaleString()}</b> thinking tokens per question.
       <a href="#" data-goto="settings" data-section="set-effort">Change</a>`;
  renderNoThinking();
  if (!quiet) updatePlan();
}
function renderNoThinking() {
  const none = run.effort === "off" ? [] : picked().filter((id) => modelNote(run.backend, id)?.no_thinking).map((id) => shortName(id, run.backend));
  $("#nr-no-think").innerHTML = none.length ? `<b>No thinking mode:</b> ${esc(none.join(", "))} ${none.length === 1 ? "runs" : "run"} the same at every level.` : "";
}
function renderProfiles() {
  $("#nr-profiles").innerHTML = Object.entries(CFG.profiles).map(([k, p]) => `<button type="button" class="nr-prof ${k === run.profile ? "active" : ""}" data-p="${esc(k)}" role="radio" aria-checked="${k === run.profile}" ${tip(p.summary)}>
    <span class="nr-radio"></span><b>${esc(p.label)}</b>${profileMark(k)}<span class="nr-more">${!p.builtin ? ' <span class="badge">yours</span>' : p.modified ? ' <span class="badge">edited</span>' : ""}
    <span class="meta">${profileTotal(p).toLocaleString()} q</span></span></button>`).join("");
  $$("#nr-profiles .nr-prof").forEach((d) => (d.onclick = () => { run.profile = d.dataset.p; run.override = {}; renderProfiles(); showEdited(); updatePlan(); }));
}
// Questions asked per benchmark: null = all, 0 = skipped
const countOf = (k) => (k in run.override ? run.override[k] : CFG.profiles[run.profile].counts[k]);
const isAsked = (k) => !run.off.has(k) && countOf(k) !== 0;
const showEdited = () => $("#nr-edited").classList.toggle("hidden", !run.off.size && !Object.keys(run.override).length);
// The pop-up to choose benchmarks and their number of questions. Nothing changes before Save.
function openQuestions() {
  openDrawer(`<h1>Benchmark questions</h1><p class="muted">For this run only. The profile ${esc(profileLabel(run.profile))} stays as it is.</p>
    ${questionInputs((b) => countOf(b.key), (b) => `<input type="checkbox" data-b="${esc(b.key)}" ${isAsked(b.key) ? "checked" : ""}> `)}
    <div class="row end sticky-actions"><button class="btn ghost" id="nq-reset">${ICONS.undo}Back to ${esc(profileLabel(run.profile))}</button><button class="btn" id="nq-cancel">${ICONS.cross}Cancel</button><button class="btn primary" id="nq-save">${ICONS.check}Save</button></div>`, true);
  const usual = CFG.profiles[run.profile].counts, rows = $$("#drawer .bench-item").map((row) => ({ box: $("[data-b]", row), num: $("[data-c]", row) }));
  for (const { box, num } of rows) {
    box.onchange = () => { if (box.checked && num.value === "0") num.value = usual[num.dataset.c] || 5; };        // the profile skips it: ask a few
    num.oninput = () => (box.checked = num.value !== "0");
  }
  $("#nq-reset").onclick = () => rows.forEach(({ box, num }) => { num.value = usual[num.dataset.c] ?? ""; box.checked = num.value !== "0"; });
  $("#nq-cancel").onclick = closeDrawer;
  $("#nq-save").onclick = () => {
    run.off = new Set(rows.filter(({ box, num }) => !box.checked && usual[num.dataset.c] !== 0).map(({ num }) => num.dataset.c));
    run.override = Object.fromEntries(rows.filter(({ box }) => box.checked).map(({ num }) => [num.dataset.c, num.value === "" ? null : Math.max(0, Math.round(+num.value))])
      .filter(([k, count]) => count !== usual[k]));
    closeDrawer(); showEdited(); updatePlan();
  };
}

// ---------- models ----------
const selectionStore = () => `benchlab.models.${run.backend}`;
const saveSelection = () => localStorage.setItem(selectionStore(), JSON.stringify([...run.selected]));

// The ticked models that this server has; before its list arrives there's nothing to tick
const usable = (m) => !m.extra?.partial;
const picked = () => { const ids = new Set(models.filter(usable).map((m) => m.id)); return [...run.selected].filter((id) => ids.has(id)); };

// A server that's off can't be started on. It's asked again every few seconds, so Start comes back by itself.
function setTrouble(why) {
  trouble = why;
  $("#nr-offline").innerHTML = why ? `<span class="status failed">●</span> <b>${esc(why)}</b> ${/offline|answering/.test(why) ? "Start it, and this page will notice." : ""}` : "";
  $("#nr-start").title = why ?? "Checking the server…";
  showStart();
}
const showStart = () => ($("#nr-start").disabled = trouble !== "" || !picked().length || !runConfig().benchmarks.length || plan?.items_per_model === 0);
let checking = false;
async function checkServer() {
  if (checking || !run.backend || document.hidden || !onPage("newrun")) return;
  checking = true;
  const name = run.backend, st = await api(backendUrl(name, "/online")).catch(() => null);      // null: Bench Lab itself is off
  checking = false;
  if (!st || name !== run.backend || st.error === trouble) return;
  const before = trouble;
  setTrouble(st.error);
  if (before !== null) loadModels();       // it went off or came back
}

const modelTurn = latest();
async function loadModels(refresh = false) {
  const current = modelTurn(), unsloth = backendKind(run.backend) === "unsloth", cacheStore = `benchlab.modelcache.${run.backend}`;
  const status = $("#nr-backend-status"), btn = $("#nr-refresh"), cached = readStore(cacheStore)?.models || [];
  if (refresh) { btn.disabled = true; btn.innerHTML = '<span class="spinner sm"></span> Refreshing'; }
  if (cached.length) { // shown at once, then checked against the server
    if (!refresh || !models.length) showModels(cached);
    status.innerHTML = `<span class="spinner sm"></span> ${refresh ? "asking the server for its model list…" : "checking for changes…"}`;
  } else {
    $("#nr-models").innerHTML = skeleton(10, 45, "Fetching the model list");
    status.textContent = unsloth ? "Asking Unsloth Studio. The first time takes about 30 seconds." : "connecting…";
    models = [];
    updatePlan();
  }
  const st = await api(backendUrl(run.backend, `/status${refresh ? "?refresh=true" : ""}`)).catch((e) => ({ ok: false, error: e.message }));
  if (!current()) return; // the user switched server meanwhile
  btn.disabled = false; btn.innerHTML = `${ICONS.rerun}Refresh`;
  setTrouble(st.ok ? "" : st.error);
  if (st.ok) {
    localStorage.setItem(cacheStore, JSON.stringify({ models: st.models }));
    showModels(st.models);
    run.selected = new Set(picked());      // a copied run, or last time's list, can have models this server can't run now
    status.innerHTML = `<span class="status done">● connected</span> ${plural(st.models.length, "model")}${refresh ? " · refreshed" : ""}`;
    return;
  }
  if (st.key) return askForKey(st.key);
  status.innerHTML = `<span class="status failed">● ${esc(st.error)}</span>${cached.length ? " Its last known models are shown." : ""}`;
  if (!cached.length) $("#nr-models").innerHTML = `<div class="empty">Can't reach <b>${esc(run.backend)}</b>, so there are no models to show.<br>
    Start it, or check its address in <a href="#" data-goto="settings" data-section="set-servers">Settings</a>.</div>`;
}
// In place of the models: the server is there, but it needs an API key, or another one
const KEY_ASKS = { missing: "needs an API key", refused: "refused this API key", limited: "needs a key with Full access" };
function askForKey(what) {
  const name = run.backend, server = CFG.backends.find((b) => b.name === name), { file, app } = serverApp(server);
  $("#nr-backend-status").innerHTML = '<span class="status failed">● no access</span>';
  $("#nr-offline").innerHTML = "";       // said once, in the box
  models = [];
  $("#nr-models").innerHTML = `<form class="key-ask">${serverLogo(server)}<h3>${esc(file === "server" ? name : app)} ${KEY_ASKS[what]}</h3>
    ${server.kind === "unsloth" ? '<p class="muted">In Studio: <b>Settings → API keys</b>, with <b>Full</b> access.</p>' : ""}
    <div class="row"><input type="password" placeholder="Paste the key" aria-label="API key" autocomplete="off" required ${tip("Saved on this computer only")}><button class="btn primary">${ICONS.check}Save</button></div></form>`;
  $("#nr-models form").onsubmit = async (e) => {
    e.preventDefault();
    $("button", e.target).disabled = true;
    try { await api(backendUrl(name), { method: "POST", body: { api_key: $("input", e.target).value } }); }
    catch (err) { $("button", e.target).disabled = false; throw err; }       // shown as a message
    await reloadConfig();
    if (run.backend === name) loadModels(true);
  };
  updatePlan();
}
function showModels(list) {
  models = list;
  if (!run.selected.size) { // tick what was ticked last time
    run.selected = new Set(readStore(selectionStore()));
    run.selected = new Set(picked());
  }
  renderModelTable();
}

// Its row on the leaderboard with both filters on Best. Speed is that of its newest run.
const bestRow = (id) => shownRuns().rows.find((r) => r.model === id && r.backend === run.backend && r.overall != null);
const modelTps = (id) => S.lb.find((m) => m.model === id && m.speed.tokens_per_sec)?.speed.tokens_per_sec || GUESS_TPS;
// Rough seconds for one model at the current profile and thinking (needs the plan)
const modelSeconds = (id) => (plan ? plan.est_output_tokens_per_model / modelTps(id) + plan.items_per_model * 0.6 + 30 : null);
const fmtModelTime = (id) => { const t = modelSeconds(id); return t == null ? "" : "~" + fmtDur(t); };

const COLUMNS = [
  { k: "model", label: "Model", val: (m) => (m.label || m.id).toLowerCase() },
  { k: "params", label: "Context", val: (m) => parseFloat(m.params) * (/m/i.test(m.params || "") ? 1000 : 1) || m.size_bytes || 0 },
  { k: "quant", label: "Quant", val: (m) => m.quant || "" },
  { k: "think", label: "Thinking", val: (m) => (thinkTag(m.id) ? 0 : 1) },
  { k: "score", label: "Best overall", num: true, val: (m) => bestRow(m.id)?.overall ?? -1, about: "Its best overall score on the leaderboard, with any profile and thinking level" },
  { k: "time", label: "Duration", num: true, val: (m) => modelSeconds(m.id) ?? 0, about: `Rough time for this model at the chosen profile and thinking, from its measured speed (${GUESS_TPS} tok/s if never tested)` },
];
function thinkTag(id) {
  const n = modelNote(run.backend, id);
  if (n?.thinks_at_off) { const why = `No real Off: ${n.why}.`; return `<span class="eff-cell" ${tip(why)}>${effMark("min", why)}${effLabel("min")}</span>`; }
  if (n?.no_thinking) return `<span class="badge" ${tip("This model has no thinking mode: every level runs the same.")}>no thinking</span>`;
  if (n?.levels?.length) return `<span class="badge" ${tip(`Its own thinking levels: ${n.levels.join(", ")}`)}>levels: ${esc(n.levels.join(" · "))}</span>`;
  return "";
}
function modelRow(m) {
  const partial = !usable(m), on = !partial && run.selected.has(m.id), best = bestRow(m.id);
  const { publisher } = madeBy(m.id), label = (m.label || m.id).replace(/\s+· (LM Studio|incomplete download)/g, "");
  return `<tr class="model-row ${on ? "on" : ""} ${partial ? "partial-dl" : ""}" data-search="${esc((m.id + " " + label).toLowerCase())}" title="${partial ? "Incomplete download - finish or delete it in the server's app first." : esc(m.id)}">
    <td class="ck"><input type="checkbox" data-id="${esc(m.id)}" ${on ? "checked" : ""} ${partial ? "disabled" : ""} aria-label="${esc(label)}"></td>
    <td class="nm">${modelLogo(m.id)}<span>${esc(label)}</span>${m.extra?.source === "lmstudio" ? '<span class="src">LM Studio</span>' : ""}${m.loaded ? ' <span class="badge">loaded</span>' : ""}${partial ? ' <span class="badge">incomplete</span>' : ""}${publisher ? `<span class="by">${esc(publisher)}</span>` : ""}</td>
    <td class="meta">${esc((m.params || "").replace(/\s*ctx$/, ""))}${m.size_bytes ? `<span class="sub">${(m.size_bytes / 2 ** 30).toFixed(1)} GB</span>` : ""}</td>
    <td class="meta">${m.quant ? `<span ${tip(quantTip(m.quant))}>${esc(m.quant)}</span>` : ""}</td>
    <td>${thinkTag(m.id) || '<span class="muted small">—</span>'}</td>
    <td class="num">${best ? `<span class="nr-score">${effMark(shownLevel(best))}<b>${pct(best.overall)}</b></span>` : '<span class="muted small">not tested</span>'}</td>
    <td class="num nr-time" data-time="${esc(m.id)}">${fmtModelTime(m.id)}</td></tr>`;
}
function renderModelTable() {
  if (!models.length) { $("#nr-models").innerHTML = '<div class="empty">Connected, but this server has no models yet. Download or load one there, then press Refresh.</div>'; updatePlan(); return; }
  const { val } = COLUMNS.find((c) => c.k === sort.k);
  const rows = [...models].sort((a, b) => { const x = val(a), y = val(b); return (x < y ? -1 : x > y ? 1 : 0) * sort.dir; });
  $("#nr-models").innerHTML = `<table class="nr-table"><thead><tr><th class="ck"><input type="checkbox" id="nr-all-box" aria-label="Select every model shown"></th>
    ${COLUMNS.map((c) => `<th class="${c.num ? "num" : ""} ${sort.k === c.k ? "sorted" : ""}" data-sort="${c.k}" ${tip(c.about)}><button class="plain">${c.label}${sort.k === c.k ? (sort.dir > 0 ? " ↑" : " ↓") : ""}</button></th>`).join("")}</tr></thead><tbody>${rows.map(modelRow).join("")}</tbody></table>`;
  $$("#nr-models tbody input").forEach((c) => (c.onchange = () => { tick(c, c.checked); selectionChanged(); }));
  $$("#nr-models tbody tr").forEach((tr) => (tr.onclick = (e) => {
    const c = $("input", tr);
    if (c.disabled || e.target.closest("input, .eff-cell, .badge")) return;
    tick(c, !c.checked);
    selectionChanged();
  }));
  $$("#nr-models th[data-sort]").forEach((th) => (th.onclick = () => {
    const k = th.dataset.sort;
    sort = { k, dir: sort.k === k ? -sort.dir : k === "score" ? -1 : 1 };
    renderModelTable();
    $(`#nr-models th[data-sort=${k}] button`).focus({ preventScroll: true });
  }));
  $("#nr-all-box").onchange = (e) => selectShown(e.target.checked);
  applyFilter();
  renderNoThinking();
  updatePlan();
}
function applyFilter() {
  const words = $("#nr-model-filter").value.trim().toLowerCase().split(/\s+/);
  $$("#nr-models .model-row").forEach((r) => r.classList.toggle("hidden", !words.every((w) => r.dataset.search.includes(w))));
  syncAllBox();
}
const shownBoxes = () => $$("#nr-models .model-row:not(.hidden) input:not(:disabled)");
function tick(box, on) {
  box.checked = on;
  box.closest("tr").classList.toggle("on", on);
  if (on) run.selected.add(box.dataset.id); else run.selected.delete(box.dataset.id);
}
function selectShown(on) { shownBoxes().forEach((c) => tick(c, on)); selectionChanged(); }
function selectionChanged() { saveSelection(); syncAllBox(); renderNoThinking(); updatePlan(); }
function syncAllBox() {
  const all = $("#nr-all-box"), shown = shownBoxes(), n = shown.filter((c) => c.checked).length;
  if (!all) return;
  all.checked = n > 0 && n === shown.length;
  all.indeterminate = n > 0 && n < shown.length;
}

// ---------- plan, start, schedule ----------
const runConfig = () => ({ backend: run.backend, models: picked(), profile: run.profile, thinking: run.effort,
  seed: $("#nr-seed").value.trim() === "" ? null : +$("#nr-seed").value, concurrency: +$("#nr-conc").value || 1,
  benchmarks: CFG.benchmarks.map((b) => b.key).filter(isAsked), overrides: run.override });

const planTurn = latest();
async function updatePlan() {
  const current = planTurn(), config = runConfig(), ids = config.models, n = ids.length;
  $("#nr-model-count").textContent = n ? `${n} of ${models.length} selected.` : "";
  showStart();
  if (!run.backend) { $("#nr-plan").innerHTML = ""; return; }
  // The plan is per model whichever it is, but the server wants at least one
  const next = await api("/api/plan", { method: "POST", body: { ...config, models: n ? ids : ["any"] } });
  if (!current()) return;
  plan = next;
  showStart();
  $$("#nr-models [data-time]").forEach((td) => (td.textContent = fmtModelTime(td.dataset.time)));
  const sum = (f) => ids.reduce((a, id) => a + f(id), 0), names = ids.map((id) => shortName(id, run.backend));
  const about = `Assumes ~${n ? Math.round(sum(modelTps) / n) : GUESS_TPS} tok/s (each model's measured speed, or ${GUESS_TPS} if never tested)${run.effort !== "off" ? ` and thinking up to ${(CFG.effort.budgets[run.effort] || 0).toLocaleString()} tokens per question` : ""}. Datasets download on first use.`;
  $("#nr-plan").innerHTML = `
    <div class="kv" ${tip(names.join(", "))}><b>${n ? plural(n, "model") : "No models"}</b><span>${n ? namesHtml(ids, run.backend) : "tick some in the table"}</span></div>
    <div class="kv"><b>${plan.items_per_model.toLocaleString()}</b><span>questions each · ${plan.benchmarks.length} benchmarks</span></div>
    <div class="kv"><b>${esc(profileLabel(run.profile))} · ${esc(effLabel(run.effort))}</b><span>profile · thinking</span></div>
    <div class="kv" ${tip(about)}><b>${n ? "~" + fmtDur(sum(modelSeconds)) : "–"}</b><span>rough time</span></div>`;
}
// Tonight at 23:00, or the next full hour if that's already passed; in the form <input type="datetime-local"> wants
function defaultSchedTime() {
  const d = new Date(), p = (n) => String(n).padStart(2, "0");
  d.setHours(d.getHours() >= 23 ? d.getHours() + 1 : 23, 0, 0, 0);
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}
async function scheduleRun() {
  const when = $("#nr-sched-at").value, err = $("#nr-sched-err"), at = new Date(when).getTime() / 1000;
  err.textContent = !picked().length ? "Tick at least one model first." : !plan?.items_per_model ? "Every benchmark is skipped, so there's nothing to ask." : !when ? "Pick a date and time." : "";
  if (err.textContent) return;
  try {
    await api("/api/schedule", { method: "POST", body: { at, repeat: $("#nr-sched-rep").value, config: runConfig() } });
    $("#nr-sched").open = false;
    showNext();
    toast(`Scheduled for ${fmtSoon(at)}. It's at the top of Runs.`);
  } catch (e) { err.textContent = e.message; }
}
async function startRun() {
  $("#nr-error").textContent = "";
  try { await api("/api/runs", { method: "POST", body: runConfig() }); $("#nr-prefill").classList.add("hidden"); go("live"); }
  catch (e) { $("#nr-error").textContent = e.message; checkServer(); }
}
