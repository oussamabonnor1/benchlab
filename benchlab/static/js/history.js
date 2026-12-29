// The Runs page: scheduled runs, all runs, one run's report, and two runs side by side.
import { $, $$, api, effLabel, esc, fmtDate, fmtDay, fmtDur, latest, oneLine, profileLabel, shortName } from "./core.js";
import { nameHtml, namesHtml, serverLogo } from "./logos.js";
import { closeDrawer, drawerTurn, hideTip, ICONS, missed, openDrawer, resumable, resumeIcon, resumeText, resumeTip, runPill, statusPill, tip, toast } from "./ui.js";
import { go, onPage, setAddress } from "./nav.js";
import { byScore, columnsMenu, rankTable, withStandIns } from "./ranking.js";
import { computerName, computerTip, hardwareFacts, hardwareLine } from "./hardware.js";
import { bestTwo, compareHtml, shareAnswers } from "./compare.js";
import { USAGE } from "./usage.js";
import { newMosaic, renderMosaic } from "./answers.js";
import { openItems, openRunModel } from "./models.js";
import { resumeRun, showNext } from "./live.js";
import { runFilters } from "./runfilter.js";
import { foldRuns } from "./runfold.js";

const modelNames = (r) => r.models.map((m) => shortName(m.model, r.backend));
const iconButton = (name, label, data, look, about = label) => `<button class="btn icon-btn ${look}" ${data} aria-label="${label}" ${tip(about)}>${ICONS[name]}</button>`;
const editRun = (r) => go("newrun", { copyOf: r });
async function deleteRun(id) {
  if (!confirm(`Delete run #${id} and all its answers? This can't be undone.`)) return false;
  try { await api(`/api/runs/${id}`, { method: "DELETE" }); } catch (e) { toast(e.message, "bad"); return false; }
  toast(`Run #${id} deleted`);
  return true;
}
const REPEAT = { daily: "every day", weekly: "every week" };

const pageTurn = latest(); // the list, a report or a comparison: whichever was asked for last is shown
// Either the list of runs, or one report in its place
function showReport(on) {
  $$("#runs-head, #sched-list, #runs-filter, #runs-list").forEach((el) => el.classList.toggle("hidden", on));
  $("#run-detail").classList.toggle("hidden", !on);
}
const crumbs = (here) => `<nav class="crumbs" aria-label="Where you are"><a href="#" id="back-runs" title="Back to all runs">Runs</a><span aria-hidden="true">›</span>${here}</nav>`;
const wireBack = () => { $("#back-runs").onclick = (e) => { e.preventDefault(); loadRuns(); }; };

// ---------- the list ----------
export async function loadRuns({ run } = {}) {
  const [a, b] = String(run || "").split("-").map(Number);
  if (b) return showCompare(a, b);
  if (a) return showRun(a);
  setAddress("runs");
  pageTurn();
  showReport(false);
  $("#runs-compare").onclick = async () => {
    const a = await pickRun("Compare two runs: pick the first");
    const b = a && await pickRun(`Compare with run #${a}: pick the second`, a);
    if (b) showCompare(a, b);
  };
  renderSchedule();
  const runs = await api("/api/runs");
  $("#runs-compare").classList.toggle("hidden", runs.length < 2);
  runFilters($("#runs-filter"), runs, renderRuns);
  if (!runs.length) { $("#runs-list").innerHTML = '<div class="empty">No runs yet. Start one from <a href="#" data-goto="newrun">New run</a>.</div>'; }
}
const opened = new Set();      // the folded rows you opened, by their newest run
const runRow = (r, fold) => `<tr class="click${fold ? ` in-fold${opened.has(fold) ? "" : " hidden"}` : ""}" ${fold ? `data-in="${fold}" ` : ""}data-run="${r.id}" title="Open run #${r.id}'s report"><td class="muted">${r.id}</td><td>${runPill(r.status, r.models)}</td>
    <td>${esc(profileLabel(r.profile))}</td><td>${esc(effLabel(r.thinking))}</td><td class="seed">${esc(r.seed ?? "–")}</td><td>${missed(r) || r.n_results}</td>
    <td class="wrap" ${tip(modelNames(r).join(", "))}>${namesHtml(r.models.map((m) => m.model), r.backend, 26)}</td>
    <td class="srv-cell">${serverLogo(r.backend)}${esc(r.backend)}</td>
    <td ${tip(fmtDate(r.created))}>${esc(fmtDay(r.created))}</td><td>${fmtDur(r.elapsed || null)}</td>
    <td ${tip(computerTip(r.hardware))}>${esc(computerName(r.hardware))}</td>
    <td class="actions">${iconButton("rerun", "Edit and rerun", `data-edit="${r.id}"`, "quiet")}${iconButton("trash", "Delete this run and its answers", `data-del="${r.id}"`, "quiet danger")}${
      resumable(r) ? iconButton(resumeIcon(r), resumeText(r), `data-resume="${r.id}"`, r.status === "done" ? "attention" : "primary", `${resumeText(r)}. ${resumeTip(r)}.`) : ""}</td>
    <td class="chev"><button class="plain" aria-label="Open run #${r.id}">›</button></td></tr>`;
// Runs of one model on the same questions: a click shows them
function foldRow(runs) {
  const [r] = runs, ids = runs.map((x) => x.id).reverse(), about = `${runs.length} runs of the same model on the same questions`;
  const times = runs.map((x) => x.elapsed).filter(Boolean).sort((a, b) => a - b), span = new Set([times[0], times.at(-1)].map((t) => fmtDur(t || null)));
  return `<tr class="click fold" data-fold="${r.id}"><td class="muted" ${tip(about)}>${ids.join(", ")}</td><td>${runPill(r.status, r.models)}</td>
    <td>${esc(profileLabel(r.profile))}</td><td>${esc(effLabel(r.thinking))}</td><td class="seed">${esc(r.seed)}</td><td>${runs.length} × ${r.n_results}</td>
    <td class="wrap" ${tip(modelNames(r).join(", "))}>${namesHtml(r.models.map((m) => m.model), r.backend, 26)}</td>
    <td class="srv-cell">${[...new Set(runs.map((x) => x.backend))].map((b) => `<div>${serverLogo(b)}${esc(b)}</div>`).join("")}</td>
    <td ${tip(fmtDate(r.created))}>${esc(fmtDay(r.created))}</td><td>${[...span].join(" – ")}</td>
    <td ${tip(computerTip(r.hardware))}>${esc(computerName(r.hardware))}</td>
    <td class="actions">${runs.length === 2 ? iconButton("compare", "Compare these two runs", `data-compare="${ids.join("-")}"`, "quiet") : ""}</td>
    <td class="chev"><button class="plain" aria-label="${about}" aria-expanded="${opened.has(r.id)}">›</button></td></tr>`;
}
function renderRuns(runs) {
  if (!runs.length) { $("#runs-list").innerHTML = '<div class="empty">No run fits these filters.</div>'; return; }
  $("#runs-list").innerHTML = `<div class="card flush table-wrap"><table class="runs"><thead><tr><th>#</th><th>Status</th><th>Profile</th><th>Thinking</th><th ${tip("Runs with the same profile and seed got the same questions")}>Seed</th><th>Answers</th><th>Models</th><th>Server</th><th>Date</th><th ${tip("Pauses don't count")}>Duration</th><th>Computer</th><th></th><th></th></tr></thead><tbody>
  ${foldRuns(runs).map((f) => (f.length > 1 ? foldRow(f) + f.map((r) => runRow(r, f[0].id)).join("") : runRow(f[0]))).join("")}</tbody></table></div>`;
  $$("#runs-list tr.fold").forEach((tr) => (tr.onclick = (e) => {
    if (e.target.closest(".actions button")) return;
    const id = +tr.dataset.fold, open = !opened.has(id);
    opened[open ? "add" : "delete"](id);
    $("[aria-expanded]", tr).setAttribute("aria-expanded", open);
    $$(`#runs-list [data-in="${id}"]`).forEach((x) => x.classList.toggle("hidden", !open));
  }));
  $$("#runs-list [data-compare]").forEach((b) => (b.onclick = () => { hideTip(); showCompare(...b.dataset.compare.split("-").map(Number)); }));
  $$("#runs-list [data-run]").forEach((tr) => (tr.onclick = (e) => { if (!e.target.closest(".actions button")) showRun(+tr.dataset.run); }));
  $$("#runs-list [data-resume]").forEach((b) => (b.onclick = () => resumeRun(b.dataset.resume)));
  $$("#runs-list [data-edit]").forEach((b) => (b.onclick = () => editRun(runs.find((r) => r.id === +b.dataset.edit))));
  $$("#runs-list [data-del]").forEach((b) => (b.onclick = async () => {
    if (await deleteRun(b.dataset.del) && onPage("runs")) loadRuns();
  }));
}

async function renderSchedule() {
  const jobs = await api("/api/schedule").catch(() => []);
  $("#sched-list").innerHTML = !jobs.length ? "" : `<div class="card sched-card"><h3 ${tip("They start on time while Bench Lab is running")}>Scheduled</h3><div class="sched-rows">
    ${jobs.map((j) => {
      const c = j.config, models = c.models || [], names = models.map((m) => shortName(m, c.backend)), next = (j.message || "").startsWith("Due");
      return `<div class="sched-row"><b ${tip(fmtDate(j.at))}>${esc(fmtDay(j.at))}</b>
      <span ${tip(names.length > 1 && names.join(", "))}>${namesHtml(models, c.backend)}</span>
      <span class="muted small">${esc(profileLabel(c.profile))} · thinking ${esc(effLabel(c.thinking).toLowerCase())} · ${esc(c.backend)}${j.repeat ? ` · ${esc(REPEAT[j.repeat] || j.repeat)}` : ""}${j.message ? ` · ${next ? "starts after this run" : esc(j.message)}` : ""}</span>
      <span class="sched-do"><button class="btn small-btn" data-begin="${j.id}" ${tip(j.repeat && "Runs once now, and again at its usual time")}>${ICONS.play}Start now</button><button class="btn small-btn ghost danger" data-unsched="${j.id}">${ICONS.cross}Cancel</button></span></div>`;
    }).join("")}</div></div>`;
  $$("#sched-list [data-begin]").forEach((b) => (b.onclick = async () => {
    b.disabled = true;
    try { await api(`/api/schedule/${b.dataset.begin}/start`, { method: "POST" }); showNext(); go("live"); }
    catch (e) { toast(e.message, "bad"); renderSchedule(); }
  }));
  $$("#sched-list [data-unsched]").forEach((b) => (b.onclick = async () => {
    await api(`/api/schedule/${b.dataset.unsched}`, { method: "DELETE" });
    toast("Scheduled run cancelled");
    showNext();
    renderSchedule();
  }));
}

// Pick a run from a list in the drawer; resolves to its id (or null if closed)
async function pickRun(title, exclude) {
  const current = drawerTurn(), runs = (await api("/api/runs")).filter((r) => r.id !== exclude && r.n_results);
  if (!current()) return null;
  openDrawer(`<h1>${esc(title)}</h1>${runs.length ? `<div class="pick-list">${runs.map((r) => `<button class="pick-run" data-run="${r.id}">
    <b>Run #${r.id}</b><span>${esc(fmtDay(r.created))} · ${esc(profileLabel(r.profile))} · thinking ${esc(effLabel(r.thinking).toLowerCase())}</span>
    <span class="muted small">${namesHtml(r.models.map((m) => m.model), r.backend)}</span></button>`).join("")}</div>`
    : '<p class="muted">There is no other run with results to compare with yet.</p>'}`);
  return new Promise((resolve) => {
    $("#drawer").addEventListener("close", () => resolve(null), { once: true });
    $$(".pick-run").forEach((b) => (b.onclick = () => { resolve(+b.dataset.run); closeDrawer(); }));
  });
}

// ---------- one run ----------
async function showRun(id) {
  setAddress("runs", id);
  const current = pageTurn(), [rep, squares] = await Promise.all([api(`/api/runs/${id}/report`).catch(() => null), api(`/api/runs/${id}/mosaic`).catch(() => null)]);
  if (!current()) return;
  if (!rep) { toast(`There is no run #${id}`, "bad"); setAddress("runs", null, true); return loadRuns(); }
  const r = rep.run, hasSquares = !!squares?.last;
  showReport(true);
  $("#run-detail").innerHTML = `<div class="page-head with-action"><div>${crumbs(`<h1>Run #${r.id} ${runPill(r.status, r.models)}</h1>`)}
    <p class="muted">${fmtDate(r.created)} · profile <b>${esc(profileLabel(r.profile))}</b> · thinking <b>${esc(effLabel(r.thinking))}</b> · ${esc(r.backend)} · seed ${esc(r.seed)}${missed(r) && ` · ${missed(r)} questions answered`}${r.note ? " · " + esc(r.note) : ""}${hardwareLine(r.hardware || {}) ? `<br>Measured on ${esc(hardwareLine(r.hardware))}` : ""}</p></div>
    <div class="row">${resumable(r) ? `<button class="btn ${r.status === "done" ? "ghost" : "primary"}" id="rd-resume" title="${resumeTip(r)}">${ICONS[resumeIcon(r)]}${resumeText(r)}</button>` : ""}<button class="btn" id="rd-edit">${ICONS.rerun}Edit &amp; rerun</button>
      <button class="btn" id="rd-compare" title="Put this run next to another one">${ICONS.compare}Compare…</button>
      <details class="menu-btn"><summary class="btn">${ICONS.download}Export ▾</summary><div class="menu">
        <a href="/api/runs/${r.id}/export?format=html" download><b>HTML page</b><span>One file you can keep, open anywhere or share</span></a>
        <a href="/api/runs/${r.id}/export?format=md" download><b>Markdown</b><span>Tables for notes, docs or a README</span></a>
        <a href="/api/runs/${r.id}/export?format=pdf" target="_blank"><b>PDF</b><span>Opens the page and your browser's print dialog: choose "Save as PDF"</span></a>
      </div></details>${r.status === "running" ? "" : `<button class="btn ghost danger" id="rd-del" title="Delete this run and its answers">${ICONS.trash}Delete</button>`}</div></div>
    ${hasSquares ? `<div class="mos-wrap">
      <div class="card"><div class="card-head"><h3>Every question</h3>
        <span class="mos-key small muted"><i class="cell"></i>right <i class="cell part"></i>partly <i class="cell no"></i>wrong${r.status === "done" ? "" : ' <i class="cell wait"></i>not asked'}</span></div>
        <div id="rd-mosaic"></div></div>
      <div class="card mos-det" id="rd-det"><p class="muted small">Click a square to see that question.</p></div></div>` : ""}
    <div class="sec-head"><h2>Results</h2><div id="rd-cols"></div></div>
    <div class="card flush"><div id="rd-table" class="table-wrap ranktable"></div></div>
    <div class="sec-head"><h2>Run details</h2></div>
    <div class="card">${detailsHtml(rep)}</div>
    <details class="card" id="rd-log"><summary class="h3-summary">Log</summary><pre class="log">Loading…</pre></details>`;

  renderResults(rep);
  if (hasSquares) { // same order as the table below
    const at = (m) => rep.models.findIndex((x) => x.model === m.model);
    squares.models.sort((a, b) => at(a) - at(b));
    renderMosaic(newMosaic("#rd-mosaic", "#rd-det", { run: r.id, data: squares, pinned: true }));
  }
  wireBack();
  if ($("#rd-resume")) $("#rd-resume").onclick = () => resumeRun(r.id);
  $("#rd-edit").onclick = () => editRun(r);
  if ($("#rd-del")) $("#rd-del").onclick = async () => {
    if (!await deleteRun(r.id) || !onPage("runs")) return;
    setAddress("runs", null, true);         // Back shouldn't lead to a run that's gone
    loadRuns();
  };
  $("#rd-compare").onclick = async () => { const b = await pickRun(`Compare run #${r.id} with…`, r.id); if (b) showCompare(r.id, b); };
  $$("#run-detail [data-model]").forEach((tr) => (tr.onclick = () => { hideTip(); openRunModel(r, rep.models[+tr.dataset.model]); }));
  $("#rd-log").ontoggle = async (e) => {
    if (!e.target.open) return;
    const log = await api(`/api/runs/${r.id}/log`).catch(() => []);
    $("pre", e.target).textContent = log.length ? log.join("\n") : "This run is from before logs were kept.";
  };
}

// The Leaderboard's table for this run alone
function renderResults({ run: r, models }) {
  const rows = models.map((m) => ({ ...withStandIns(m), card: m, backend: r.backend, thinking: r.thinking, profile: r.profile, off_thinking: m.info.answers_with_thinking }));
  const draw = (uc, sort = null) => {
    columnsMenu($("#rd-cols"), rows, () => draw(uc, sort));
    rankTable({ el: $("#rd-table"), rows: [...rows].sort(byScore(uc)), uc, sort, open: (x) => openRunModel(r, x.card),
      onCell: (x, test) => openItems(r, x.card, test.key), onUc: (next) => draw(next), onSort: (next) => draw(uc, next) });
  };
  draw("overall");
}

// Totals, the computer, and what each model used
function detailsHtml({ run: r, models }) {
  const secs = (m) => m.speed.time_taken, sum = (f) => models.reduce((a, m) => a + (f(m) || 0), 0);
  const facts = [["Total time", fmtDur(sum((m) => secs(m) + (m.info.load_seconds || 0)))], ["Answers", sum((m) => m.speed.items).toLocaleString()],
    ["Errors", sum((m) => m.speed.errors)], ["Tokens written", sum((m) => m.speed.total_output_tokens).toLocaleString()], ["Started", fmtDate(r.created)],
    [r.status === "done" ? "Finished" : "Stopped", r.finished ? fmtDate(r.finished) : "–"], ["Seed", r.seed], ...hardwareFacts(r.hardware)];
  return `<div class="run-facts">${facts.map(([l, v]) => `<div><span>${esc(l)}</span><b>${esc(v)}</b></div>`).join("")}</div>
    <div class="table-wrap"><table><thead><tr><th>Model</th><th>Status</th>${USAGE.map((x) => `<th class="num" ${tip(x.about)}>${x.label}</th>`).join("")}</tr></thead><tbody>
    ${models.map((m, i) => `<tr class="click" data-model="${i}" title="Everything about this model in this run"><td><b title="${esc(m.model)}"><button class="plain">${nameHtml(m.model, r.backend)}</button></b>${m.info.error ? `<div class="small bad">${esc(oneLine(m.info.error, 120))}</div>` : ""}</td><td>${statusPill(m.status)}</td>${USAGE.map((x) => `<td class="num">${x.of(m) == null ? "–" : esc(x.show(x.of(m)))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

// ---------- two runs ----------
async function showCompare(...ids) {
  ids.sort((x, y) => x - y);
  setAddress("runs", ids.join("-"));
  const current = pageTurn(), [A, B] = await Promise.all(ids.map((id) => api(`/api/runs/${id}/report`).catch(() => null)));
  if (!current()) return;
  if (!A?.models.length || !B?.models.length) { toast(A && B ? "One of these runs has no results" : "One of these runs is gone", "bad"); setAddress("runs", null, true); return loadRuns(); }
  showReport(true);
  $("#run-detail").innerHTML = `<div class="page-head">${crumbs(`<h1>Run #${A.run.id} vs run #${B.run.id}</h1>`)}</div><div id="cmp"></div>`;
  wireBack();
  let last = bestTwo(A, B), pick = shareAnswers(A, B) ? null : last;      // two models, or null: those in both runs
  const el = $("#cmp"), draw = (focus) => {
    last = pick || last;
    el.innerHTML = compareHtml(A, B, (r) => `<a href="#" data-open-run="${r.id}">Run #${r.id}</a>`, pick);
    $$("[data-open-run]", el).forEach((x) => (x.onclick = (e) => { e.preventDefault(); showRun(+x.dataset.openRun); }));
    $$("[data-cmp]", el).forEach((x) => (x.onclick = () => { pick = x.dataset.cmp === "two" ? last : null; draw(`[data-cmp=${x.dataset.cmp}]`); }));
    $$("[data-side]", el).forEach((x) => (x.onchange = () => { pick = pick.map((was, side) => (side === +x.dataset.side ? +x.value : was)); draw(`[data-side="${x.dataset.side}"]`); }));
    if (focus) $(focus, el).focus();
  };
  draw();
}
