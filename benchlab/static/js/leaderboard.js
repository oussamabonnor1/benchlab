// The Leaderboard page: rankings over all runs, the quality vs speed chart, and a pick per kind of task.
import { $, $$, api, asksOf, CFG, effLabel, effLevels, effTxt, esc, loadResults, pct, plural, profileLabel, S, shownLevel, ucShort } from "./core.js";
import { nameHtml } from "./logos.js";
import { limitsKey } from "./limits.js";
import { effMark, ICONS, initHelp, tip, toast } from "./ui.js";
import { byScore, columnsMenu, rankTable, shownRuns, ucScore } from "./ranking.js";
import { renderScatter } from "./scatter.js";
import { openItems, openRunModel, setHidden } from "./models.js";

// The two filters: "best", "latest", or one thinking level / profile, remembered in this browser
const THINK = "benchlab.think", PROFILE = "benchlab.profile";
const view = { uc: "overall", sort: null, think: localStorage.getItem(THINK) || "best", profile: localStorage.getItem(PROFILE) || "best" };
const ANY = { best: ["Best", "Each model's best run. Runs that took all of today's tests come first."], latest: ["Latest", "Each model's newest run, whatever it scored"] };
const anyChips = (data) => Object.entries(ANY).map(([k, [label, about]]) => `<button class="chip" data-${data}="${k}" ${tip(about)}>${label}</button>`).join("");
// The profile comes first and shows its runs whatever their thinking; a thinking level then narrows them down.
// Best and Latest contradict each other, so choosing one moves the other filter along.
function choose(filter, value) {
  const other = filter === "think" ? "profile" : "think";
  view[filter] = value;
  if (filter === "profile" && !(view.think in ANY)) view.think = "best";
  if (value in ANY && view[other] in ANY) view[other] = value;
  localStorage.setItem(THINK, view.think);
  localStorage.setItem(PROFILE, view.profile);
  render();
}
const runOf = (r) => ({ id: r.run, number: r.number, backend: r.backend, profile: r.profile, thinking: r.thinking, onBoard: true });
const openRow = (r) => openRunModel(runOf(r), r.card);

// The parts that depend on the effort levels, drawn once
function setup() {
  $("#lb-think").innerHTML = `<span class="seg-l">Thinking</span>${anyChips("t")}`
    + effLevels().map((k) => `<button class="chip" data-t="${esc(k)}">${effMark(k)}${esc(effLabel(k))}</button>`).join("");
  $$("#lb-think .chip").forEach((c) => (c.onclick = () => choose("think", c.dataset.t)));
}

export async function loadLeaderboard() {
  if (!$("#lb-think").childElementCount) setup();
  const [hidden] = await Promise.all([api("/api/hidden").catch(() => []), loadResults()]);
  await addPlanned();
  const has = S.lb.length > 0;
  $("#lb-empty").classList.toggle("hidden", has);
  $("#lb-main").classList.toggle("hidden", !has);
  renderHidden(hidden);
  if (!has) return;
  $("#lb-key").innerHTML = limitsKey();
  initHelp();
  render();
}
// How many questions the models that haven't finished will get in the end
async function addPlanned() {
  const open = S.lb.filter((r) => r.status !== "done");
  await Promise.all([...new Set(open.map((r) => r.run))].map(async (id) => {
    const data = await api(`/api/runs/${id}/mosaic`).catch(() => null);
    for (const r of open) { const m = r.run === id && data?.models.find((x) => x.model === r.model); if (m) r.planned = asksOf(data, m); }
  }));
}
// The table, the chart and the recommendations all show the same runs
function render() {
  renderProfiles();
  const { rows, partial } = shownRuns(view);
  renderTable(rows.sort(byScore(view.uc)), partial);
  renderScatter({ el: $("#lb-scatter"), rows, uc: view.uc, open: openRow });
  renderRecs(rows);
}
function pickUc(uc) { view.uc = uc; view.sort = null; render(); }

function renderHidden(hidden) {
  const el = $("#lb-hidden");
  el.classList.toggle("hidden", !hidden.length);
  el.innerHTML = `<details><summary>${plural(hidden.length, "model")} hidden from the leaderboard (their results are kept)</summary>
    ${hidden.map((m, i) => `<div class="hid-row"><span>${nameHtml(m.model, m.backend)} <span class="muted small">${esc(m.backend)} · ${esc(effTxt(m.thinking))}</span></span>
      <button class="btn small-btn" data-unhide="${i}">${ICONS.eye}Show again</button></div>`).join("")}</details>`;
  $$("[data-unhide]", el).forEach((b) => (b.onclick = async () => { await setHidden(hidden[+b.dataset.unhide], false); toast("Back on the leaderboard"); }));
}

// ---------- rankings ----------
// The four profiles, and any of your own that has a run
function renderProfiles() {
  const used = new Set(S.lb.map((r) => r.profile)), keys = [...new Set([...Object.keys(CFG.profiles).filter((k) => CFG.profiles[k].builtin || used.has(k)), ...used])];
  if (!(view.profile in ANY) && !keys.includes(view.profile)) view.profile = view.think in ANY ? view.think : "best";
  $("#lb-profile").innerHTML = `<span class="seg-l">Profile</span>${anyChips("p")}`
    + keys.map((k) => `<button class="chip" data-p="${esc(k)}">${esc(profileLabel(k))}</button>`).join("");
  $$("#lb-profile .chip").forEach((c) => {
    c.classList.toggle("active", c.dataset.p === view.profile);
    c.onclick = () => choose("profile", c.dataset.p);
  });
}

function renderTable(rows, partial) {
  $$("#lb-think .chip").forEach((c) => c.classList.toggle("active", c.dataset.t === view.think));
  columnsMenu($("#lb-cols"), rows, () => renderTable(rows, partial));
  if (!rows.length) { $("#lb-table").innerHTML = `<div class="empty small">No model has a run with ${[!(view.profile in ANY) && `the ${esc(profileLabel(view.profile))} profile`, !(view.think in ANY) && `thinking ${esc(effLabel(view.think))}`].filter(Boolean).join(" and ")} yet.</div>`; return; }
  rankTable({ el: $("#lb-table"), rows, uc: view.uc, sort: view.sort, partial, open: openRow,
    onUc: pickUc, onSort: (s) => { view.sort = s; renderTable(rows, partial); },
    onCell: (r, test) => openItems(runOf(r), r.card, test.key) });
}

// ---------- recommendations ----------
function renderRecs(rows) {
  if (!rows.length) { $("#lb-recs").innerHTML = '<p class="muted small">Nothing to recommend yet.</p>'; return; }
  const tps = (m) => m.speed.tokens_per_sec || 0;
  const levels = rows.some((m) => m.thinking !== "off"); // name the thinking level only once there is more than Off
  const pick = (m, k, cls, note) => `<button type="button" class="rl-pick ${cls}" data-i="${rows.indexOf(m)}" title="Open ${esc(m.model)}'s full report">
      <span class="rl-m"><b>${nameHtml(m.model, m.backend)}</b><small>${note}</small></span><span class="rl-s">${levels ? effMark(shownLevel(m)) : ""}<strong>${pct(ucScore(m, k))}</strong></span></button>`;
  $("#lb-recs").innerHTML = `<div class="rl-h"><span>Task</span><span>Best pick</span><span ${tip("The fastest model within 5 points that is clearly faster than the best pick, or else the runner-up")}>Backup</span></div>` + Object.entries(CFG.use_cases).map(([k, uc]) => {
    const ranked = rows.filter((m) => m.use_cases[k]).sort((a, b) => ucScore(b, k) - ucScore(a, k) || tps(b) - tps(a));
    if (!ranked.length) return "";
    const best = ranked[0], top = ucScore(best, k);
    // Backup: the fastest model within 5 points that is clearly faster; otherwise the runner-up. Never the same model again.
    const others = ranked.filter((m) => m.model !== best.model || m.backend !== best.backend);
    const second = others.filter((m) => ucScore(m, k) >= top - 0.05 && tps(m) > tps(best) * 1.15).sort((a, b) => tps(b) - tps(a))[0] || others[0];
    let backup = '<span class="rl-none muted small">Test another model to get one</span>';
    if (second) {
      const d = pct(top) - pct(ucScore(second, k)), ratio = tps(best) ? tps(second) / tps(best) : 0;
      backup = pick(second, k, "", `${d <= 0 ? "same score" : `${plural(d, "pt")} lower`}${ratio >= 1.15 ? ` · ${ratio.toFixed(1)}× faster` : ""}`);
    }
    const partial = best.use_cases[k].coverage < 0.6 ? ` <i class="rl-part" ${tip("Some tests of this group have not been run yet: pick a bigger profile for a fuller picture.")}>partial</i>` : "";
    return `<div class="rl-r"><span class="rl-t" title="${esc(uc.label)}">${esc(ucShort(k))}${partial}</span>${pick(best, k, "best", tps(best) ? `${Math.round(tps(best))} tok/s` : "–")}${backup}</div>`;
  }).join("");
  $$("#lb-recs [data-i]").forEach((c) => (c.onclick = () => openRow(rows[+c.dataset.i])));
}
