// Everything about one model in one run, in the drawer, down to each answer.
import { $, $$, answerQuery, api, benchInfo, CFG, effTxt, esc, fmtDur, fmtTps, pct, profileLabel, shortName } from "./core.js";
import { modelLogo } from "./logos.js";
import { closeDrawer, drawerTurn, ICONS, openDrawer, toast } from "./ui.js";
import { go, refreshPage } from "./nav.js";
import { openBenchmark } from "./benchmarks.js";
import { isRight, markHtml, openAnswer } from "./answers.js";

const bar = (v) => `<div class="overall"><div class="bar"><div style="width:${v * 100}%"></div></div><b>${pct(v)}</b></div>`;
const useCases = (m) => `<div class="card"><h3>Use cases</h3><table>${Object.values(m.use_cases).map((u) => `<tr><td>${esc(u.label)}</td><td style="width:55%">${bar(u.score)}</td></tr>`).join("")}</table></div>`;
const factRows = (rows) => rows.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${esc(v)}</td></tr>`).join("");
const speedTable = (s) => `<table>
    <tr><td>Generation speed</td><td class="num"><b>${fmtTps(s.tokens_per_sec)}</b></td></tr>
    ${factRows([["Median time per answer", s.median_latency ? s.median_latency.toFixed(1) + " s" : "–"],
      ["Median time to first token", s.median_ttft != null ? s.median_ttft.toFixed(2) + " s" : "–"],
      ["Output tokens / items", `${s.total_output_tokens.toLocaleString()} / ${s.items}`],
      ["Total generation time", fmtDur(s.total_time)], ["Errors", s.errors]])}</table>`;
const benchTable = (m) => `<table><thead><tr><th>Benchmark</th><th>Category</th><th>Score</th><th class="num">95% CI</th><th class="num">Questions</th><th class="num">avg tokens</th><th class="num">avg time</th><th></th></tr></thead><tbody>
  ${Object.entries(m.benchmarks).sort(([, a], [, b]) => a.category.localeCompare(b.category)).map(([k, b]) => `<tr class="click" data-bench="${esc(k)}"><td><button class="plain">${esc(b.name)}</button>${b.errors ? ` <span class="badge bad">${b.errors} err</span>` : ""}</td>
    <td class="muted">${esc(CFG.categories[b.category] || b.category)}</td><td style="width:28%">${bar(b.score)}</td>
    <td class="num ci">${pct(b.ci[0])}–${pct(b.ci[1])}</td><td class="num">${b.n}</td>
    <td class="num">${Math.round(b.avg_tokens)}</td><td class="num">${b.avg_time.toFixed(1)}s</td><td class="chev">›</td></tr>`).join("")}</tbody></table>`;

function openCard(m, { name, about, resources, benchHint, onBench, footer }) {
  openDrawer(`<h1>${modelLogo(m.model)}${esc(name)}</h1><p class="muted"><code>${esc(m.model)}</code> · ${about}</p>
    <div class="grid2">${useCases(m)}<div class="card"><h3>Speed & resources</h3>${speedTable(m.speed)}${resources}</div></div>
    <div class="card"><h3>Benchmarks <span class="muted small">${benchHint}</span></h3>${benchTable(m)}</div>${footer}`);
  $$("#drawer-body tr[data-bench]").forEach((tr) => (tr.onclick = () => onBench(tr.dataset.bench)));
}

export async function setHidden({ backend, model, thinking }, hidden) {
  await api("/api/hidden", { method: "PUT", body: { backend, model, thinking, hidden } });
  await refreshPage("leaderboard");
}

// run.onBoard: opened from the leaderboard, where it can be hidden
export function openRunModel(run, m) {
  const i = m.info || {}, gb = (mb) => (mb / 1024).toFixed(1), unit = (v, u) => (v != null ? v + u : null);
  const resources = [["Load time", unit(i.load_seconds, " s")], ["Context", i.context_length],
    ["Model memory", i.model_mem_mb ? `${gb(i.model_mem_mb)} GB${i.model_vram_mb != null ? ` (${gb(i.model_vram_mb)} GB on GPU)` : ""}` : null],
    ["GPU", i.gpu_name], ["Peak GPU memory", i.gpu_peak_mem_mb ? `${gb(i.gpu_peak_mem_mb)} / ${gb(i.gpu_total_mb)} GB` : null],
    ["Avg GPU utilisation", unit(i.gpu_avg_util, "%")], ["Avg GPU power", unit(i.gpu_avg_power_w || null, " W")],
    ["GPU energy", unit(i.gpu_energy_wh || null, " Wh")], ["Wall time", i.bench_seconds ? fmtDur(i.bench_seconds) : null], ["Error", i.error]]
    .filter(([, v]) => v != null && v !== "");
  openCard(m, { name: shortName(m.model, run.backend), about: `${run.onBoard ? `<a href="#" id="mc-run">run #${run.number}</a>` : `run #${run.number}`} · ${esc(profileLabel(run.profile))} · ${esc(effTxt(run.thinking))}`,
    resources: `<table>${factRows(resources)}</table>`, benchHint: "click one to see every answer", onBench: (k) => openItems(run, m, k),
    footer: run.onBoard ? `<div class="row hide-row"><button class="btn ghost" id="mc-hide">${ICONS.hide}Hide from leaderboard</button>
      <span class="muted small">Its results are kept. Show it again from the bottom of the leaderboard.</span></div>` : "" });
  if (!run.onBoard) return;
  $("#mc-run").onclick = (e) => { e.preventDefault(); go("runs", { run: run.number }); };
  $("#mc-hide").onclick = async () => {
    closeDrawer();
    await setHidden({ ...run, model: m.model }, true);
    toast(`${shortName(m.model, run.backend)} hidden - undo at the bottom of the leaderboard`);
  };
}

// Every answer one model gave to one benchmark in a run
export async function openItems(run, m, bench) {
  const which = { run_id: run.id, model: m.model, bench }, name = shortName(m.model, run.backend);
  const current = drawerTurn(), rows = await api(`/api/results?${answerQuery(which)}`);
  if (!current()) return;
  openDrawer(`<p><a href="#" id="items-back">← ${esc(name)}</a></p><h1>${esc(benchInfo(bench)?.name || bench)}</h1>
    <p class="muted">${modelLogo(m.model)}${esc(name)} · run #${run.number} · ${rows.filter((r) => isRight(r.score)).length} of ${rows.length} fully correct · <a href="#" id="items-bench">how this benchmark works</a></p>
    <div class="card"><div class="items">${rows.map((r) => `<button class="plain item" data-item="${esc(r.item_id)}">${markHtml(r.score, r.error)}<span class="detail">${esc(r.error ? "error: " + r.error : r.detail)}</span>
      <span class="num small muted">${esc(r.completion_tokens ?? "")} tok</span><span class="num small muted">${(r.total_time ?? 0).toFixed(1)}s</span></button>`).join("")}</div></div>`);
  $("#items-back").onclick = (e) => { e.preventDefault(); openRunModel(run, m); };
  $("#items-bench").onclick = (e) => { e.preventDefault(); openBenchmark(bench); };
  const list = rows.map((r, i) => ({ model: which.model, bench, item_id: r.item_id, at: i + 1, of: rows.length }));
  $$("#drawer-body .item").forEach((el, i) => (el.onclick = () => openAnswer(run.id, list[i], () => list)));
}
