// The Live page, and the header's "Run #n · x%" pill, which keeps polling on every page.
import { $, api, asksOf, benchName, effTxt, esc, fmtDur, fmtSoon, latest, pct, profileLabel } from "./core.js";
import { nameHtml } from "./logos.js";
import { ICONS, failedPill, statusPill, toast } from "./ui.js";
import { go, onPage } from "./nav.js";
import { newMosaic, renderMosaic } from "./answers.js";
import { showNow } from "./now.js";

let timer = null;
const liveTurn = latest();
export async function pollLive() {
  clearTimeout(timer);
  const current = liveTurn(), now = await api("/api/state").catch(() => ({ busy: false, state: null }));
  try {
    if (current()) await showLive(now, current);
  } finally {      // also when Bench Lab was away for a moment
    if (current()) timer = setTimeout(pollLive, now.busy ? 1500 : 8000);
  }
}
async function showLive({ busy, state }, current) {
  $("#live-dot").classList.toggle("hidden", !busy);
  const pill = $("#live-pill");
  pill.classList.toggle("hidden", !busy || !state);
  if (busy && state) pill.innerHTML = `<span class="dot"></span>Run #${state.run_id} · ${Math.floor(progress(state))}%`;
  showNext();
  if (onPage("live")) {
    const [s, run] = busy ? [state, null] : await onHold(state);
    if (!current()) return;
    $("#live-idle").classList.toggle("hidden", !!s);
    $("#live-box").classList.toggle("hidden", !s);
    if (s) renderState(s, run);
    showNow(run ? null : s);
  }
}
// Nothing running: only a run that's paused still belongs here, a finished one is on the Runs page. [its state, the run]
async function onHold(state) {
  const runs = await api("/api/runs").catch(() => []), last = (state && runs.find((r) => r.id === state.run_id)) || runs[0];
  if (!last || !["paused", "interrupted"].includes(last.status)) return [null, null];
  return [await stateOf(last), last];
}
// The same facts as the server gives while a run is going, from what was saved
let saved = {};
async function stateOf(run) {
  const key = [run.id, run.status, run.n_results].join();
  if (saved.key === key) return saved.state;
  const [data, log, report] = await Promise.all(["mosaic", "log", "report"].map((what) => api(`/api/runs/${run.id}/${what}`)));
  const cells = (m) => Object.values(m.cells).flat(), sum = (list) => list.reduce((a, b) => a + b, 0);
  const asks = (m) => asksOf(data, m);
  const at = Math.max(0, data.models.findIndex((m) => m.model === data.last?.model)), m = data.models[at], scores = cells(m).filter(([, , err]) => !err).map(([, score]) => score);
  const state = { run_id: run.id, finished: true, log, seed: run.seed, models: run.models, profile: run.profile, thinking: run.thinking, backend: run.backend,
    elapsed: report.run.elapsed, total: sum(data.models.map(asks)), done: sum(data.models.map((x) => cells(x).length)), model: m.model, bench: data.last ? benchName(data.last.bench) : "–",
    model_index: at + 1, model_count: data.models.length, model_done: cells(m).length, model_items: asks(m), running_score: scores.length ? sum(scores) / scores.length : null };
  saved = { key, state };
  return state;
}
// "Next run: today 23:00", only when something is scheduled
export async function showNext() {
  const jobs = await api("/api/schedule").catch(() => []), pill = $("#next-pill"), next = Math.min(...jobs.map((j) => j.at));
  pill.classList.toggle("hidden", !jobs.length);
  if (jobs.length) pill.textContent = next * 1000 <= Date.now() ? "Next run: soon" : `Next run: ${fmtSoon(next)}`;
}
const progress = (s) => (s.total ? (100 * s.done) / s.total : 0);

// run: only when it's paused
function renderState(s, run) {
  const pausing = !run && !!s.paused;
  $("#lv-run").innerHTML = `#${s.run_id}${run ? ` ${statusPill(run.status)}` : ""}`;
  $("#lv-model").innerHTML = !s.model ? "–" : nameHtml(s.model, s.backend || "")
    + (s.model_index ? `<div class="muted small">model ${s.model_index} of ${s.model_count} · ${s.model_done ?? 0}/${s.model_items ?? "?"} answered</div>` : "");
  $("#lv-model").title = s.model || "";
  $("#lv-bench").textContent = s.bench || s.phase;
  $("#lv-score").innerHTML = s.running_score != null ? pct(s.running_score) : run ? "–" : '<span class="muted small">waiting for its first answer</span>';
  $("#lv-time").textContent = `${s.elapsed == null ? "–" : fmtDur(s.elapsed)}${run ? "" : ` / ${s.eta ? `~${fmtDur(s.eta)} left` : "estimating…"}`}`;
  const bar = $("#lv-bar");
  bar.style.width = progress(s) + "%";
  bar.classList.toggle("paused", pausing || !!run);
  bar.classList.toggle("moving", pausing);
  $("#lv-count").textContent = [`${s.done} / ${s.total} questions`, `profile ${profileLabel(s.profile)}`, effTxt(s.thinking), `${s.models.length} model(s)`,
    s.seed != null && `seed ${s.seed}`].filter(Boolean).join(" · ");
  $("#lv-open").classList.toggle("hidden", !run);
  $("#lv-open").onclick = (e) => { e.preventDefault(); go("runs", { run: s.run_id }); };
  const log = $("#lv-log"), atBottom = log.scrollTop + log.clientHeight >= log.scrollHeight - 20;
  log.textContent = s.log.join("\n");
  if (atBottom) log.scrollTop = log.scrollHeight;
  // One button: pause, pausing, resume
  const btn = $("#lv-pause"), look = pausing ? "pausing" : run ? "primary" : "",
    text = pausing ? '<span class="spinner sm"></span> Pausing' : run ? `${ICONS.play}Resume` : `${ICONS.pause}Pause`;
  btn.className = `btn ${look}`;
  btn.disabled = pausing;
  if (btn.dataset.text !== text) btn.innerHTML = btn.dataset.text = text;      // only when it changes, so the spinner turns evenly
  btn.onclick = run ? () => resumeRun(run.id) : pause;
  updateMosaic(s);
}
async function pause() {
  await api("/api/pause", { method: "POST" }).catch((e) => toast(e.message, "bad"));
  pollLive();
}

let mosaic = null, shown = ""; // shown: how far the run was when it was drawn
async function updateMosaic(s) {
  const now = [s.run_id, s.done, s.model, s.finished].join();
  if (shown === now) return;
  if (mosaic?.run !== s.run_id) mosaic = newMosaic("#lv-mosaic", "#lv-det", { live: true, run: s.run_id });
  const M = mosaic, data = await api(`/api/runs/${s.run_id}/mosaic`).catch(() => null);
  if (!data || M !== mosaic) return;
  shown = now;
  $("#lv-failed").innerHTML = failedPill(data.models);
  Object.assign(M, { data, current: s.finished ? null : s.model });
  if (!M.pinned && data.last) M.sel = data.last;
  renderMosaic(M);
}

export async function resumeRun(id) {
  try { await api(`/api/runs/${id}/resume`, { method: "POST" }); go("live"); }
  catch (e) { toast(e.message, "bad"); }
}
