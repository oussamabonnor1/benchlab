// The rankings table, the same on the Leaderboard and on a run's page, and the score maths behind it.
import { $, $$, benchInfo, benchName, CFG, effLabel, effTxt, esc, fmtDur, fmtTps, pct, plural, profileLabel, quantTip, readStore, S, shortName, shortQuant, shownLevel, ucShort } from "./core.js";
import { modelLogo, serverLogo } from "./logos.js";
import { openBenchmark } from "./benchmarks.js";
import { computerLines, computerTip } from "./hardware.js";
import { energyCell, energyUsed, scoreHeat, speedHeat, timeHeat } from "./limits.js";
import { effMark, hideTip, ICONS, lines, partialIcon, rich, scoreMeter, stateIcon, textWidth, tip } from "./ui.js";

// uc: "overall" or a use case. Missing scores are null or undefined.
export const ucScore = (m, uc) => (uc === "overall" ? m.overall : m.use_cases[uc]?.score);
export const byScore = (uc) => (a, b) => (ucScore(b, uc) ?? -1) - (ucScore(a, uc) ?? -1);

// The use cases that make up a model's Overall
export const countedUcs = (r) => Object.keys(CFG.use_cases).filter((u) => r.use_cases[u]);

// Standard error of a score, from each benchmark's 95% interval and its weight. ucs: what Overall averages
export function scoreSE(r, uc, ucs = countedUcs(r)) {
  const benchSE = (k) => { const x = r.benchmarks[k]; return x?.ci ? (x.ci[1] - x.ci[0]) / 3.92 : null; };
  const ucSE = (u) => {
    let tot = 0, v = 0;
    for (const [k, w] of Object.entries(CFG.use_cases[u].weights)) { const e = benchSE(k); if (e != null) { tot += w; v += w * w * e * e; } }
    return tot ? Math.sqrt(v) / tot : null;
  };
  if (uc !== "overall") return ucSE(uc);
  const es = ucs.map(ucSE).filter((e) => e != null);
  return es.length ? Math.sqrt(es.reduce((t, e) => t + e * e, 0)) / es.length : null;
}

// ---------- which run stands for a model ----------
// A model's results with old tests standing in for the ones that replaced them
export function withStandIns(m) {
  const benchmarks = {};
  for (const [k, x] of Object.entries(m.benchmarks)) {
    const by = CFG.retired?.[k]?.by;
    if (!by || !m.benchmarks[by]) benchmarks[by || k] ??= { key: k, ...x };
  }
  return { ...m, benchmarks };
}

// "Partial": a test the others took is missing, or it has clearly fewer answers than one Easy run asks.
// Only today's tests count (not the retired ones), and running more than Easy never makes the others look partial.
function coverage(rows) {
  const now = new Set(CFG.benchmarks.map((b) => b.key)), easy = CFG.profiles.light?.counts || {}, want = {};
  for (const r of S.lb) for (const [k, x] of Object.entries(r.benchmarks)) if (now.has(k)) want[k] = Math.max(want[k] || 0, x.n || 0);
  for (const k in want) if (easy[k]) want[k] = Math.min(want[k], easy[k]);
  const out = new Map();
  for (const r of rows) {
    const keys = Object.keys(want).filter((k) => !(r.no_vision && benchInfo(k)?.needs_vision) && !(r.no_tools && benchInfo(k)?.needs_tools));
    const n = (k) => Math.min(r.benchmarks[k]?.n || 0, want[k]), sum = (f) => keys.reduce((a, k) => a + f(k), 0);
    const missing = keys.filter((k) => !n(k)), fewer = keys.filter((k) => n(k) && n(k) < 0.8 * want[k]);
    if (missing.length || fewer.length) out.set(r, { items: sum(n), maxItems: sum((k) => want[k]), missing, fewer, old: Object.keys(r.benchmarks).some((k) => CFG.retired[k]) });
  }
  return out;
}

// One run per model: the best one with this thinking level and profile ("best" = any). A run that took all of today's tests
// comes before one that didn't, whatever they scored: fewer or older tests are easier to do well on. "latest": the newest one.
export function shownRuns({ think = "best", profile = "best" } = {}) {
  const any = ["best", "latest"], latest = think === "latest" || profile === "latest";
  const runs = S.lb.filter((r) => (any.includes(think) || r.thinking === think) && (any.includes(profile) || r.profile === profile));
  const partial = coverage(runs), lacks = (r) => { const p = partial.get(r); return p ? p.missing.length + p.fewer.length : 0; };
  const best = new Map();
  for (const r of runs) {
    const k = JSON.stringify([r.backend, r.model]), b = best.get(k);
    if (!b || (latest ? r.run > b.run : lacks(r) - lacks(b) < 0 || (lacks(r) === lacks(b) && byScore("overall")(r, b) < 0))) best.set(k, r);
  }
  const rows = [...best.values()].map((r) => ({ ...withStandIns(r), card: r }));
  return { rows, partial: new Map(rows.filter((r) => partial.has(r.card)).map((r) => [r, partial.get(r.card)])) };
}

// ---------- columns you can switch off ----------
// What you changed is remembered in this browser, for every rankings table: {column: on or off}.
const COLUMNS = "benchlab.columns", START_OFF = ["wrong", "questions", "profile", "computer"];
function columnsOff() {
  const mine = readStore(COLUMNS) || {};
  return new Set([...START_OFF.filter((k) => !mine[k]), ...Object.keys(mine).filter((k) => !mine[k])]);
}
const EXTRA = [["server", "Server"], ["thinking", "Thinking"], ["wrong", "Wrong answers"], ["speed", "Speed"], ["time", "Duration"], ["energy", "Energy"], ["questions", "Questions"], ["profile", "Profile"], ["computer", "Computer"]];

export function columnsMenu(el, rows, redraw) {
  const off = columnsOff(), tasks = Object.keys(CFG.use_cases).filter((k) => rows.some((r) => r.use_cases[k])).map((k) => [k, CFG.use_cases[k].label]);
  const all = [...tasks, ...EXTRA], count = all.filter(([k]) => off.has(k)).length;
  const asShipped = off.size === START_OFF.length && START_OFF.every((k) => off.has(k));
  const boxes = (list) => list.map(([k, l]) => `<label class="check"><input type="checkbox" value="${esc(k)}" ${off.has(k) ? "" : "checked"}> ${esc(l)}</label>`).join("");
  el.innerHTML = `<details class="menu-btn cols" ${$("details[open]", el) ? "open" : ""}><summary class="btn">${ICONS.columns}Columns${count ? ` · ${count} hidden` : ""} ▾</summary>
    <div class="menu">${boxes(tasks)}<hr>${boxes(EXTRA)}<p class="muted small">Hiding a task type doesn't change Overall.</p>
      <div class="row">${count ? `<button class="btn small-btn" data-cols="all">${ICONS.eye}Show all</button>` : ""}
        <button class="btn small-btn" data-cols="reset" title="Back to the columns Bench Lab starts with" ${asShipped ? "disabled" : ""}>${ICONS.undo}Reset</button></div></div></details>`;
  const store = (mine) => { localStorage.setItem(COLUMNS, JSON.stringify(mine)); redraw(); };
  const save = (keys) => store({ ...readStore(COLUMNS), ...Object.fromEntries(all.map(([k]) => [k, !keys.includes(k)])) });
  $$("input", el).forEach((box) => (box.onchange = () => { box.checked ? off.delete(box.value) : off.add(box.value); save([...off]); $(`[value="${CSS.escape(box.value)}"]`, el)?.focus(); }));
  if (count) $('[data-cols="all"]', el).onclick = () => save([]);
  $('[data-cols="reset"]', el).onclick = () => store({});
}

// Tooltip pieces: which tests a use case mixes, and in what share
const small = (text) => rich`<span class="ci">${text}</span>`;
function mixLines(uc, line) {
  const w = CFG.use_cases[uc].weights, tot = Object.values(w).reduce((a, b) => a + b, 0);
  return Object.keys(w).map((k) => line(k, small(`${Math.round((100 * w[k]) / tot)}%`)));
}
const ucMix = (uc) => lines([rich`<b>${CFG.use_cases[uc].label}</b>`, ...mixLines(uc, (k, share) => rich`${benchName(k)} ${share}`)]);

function cellTip(r, c, showUc) {
  if (showUc) {
    return lines([rich`<b>${CFG.use_cases[c].label}</b>`, ...mixLines(c, (k, share) => {
      const b = r.benchmarks[k];
      return rich`${benchName(k)} ${share}: ${b ? rich`<b>${pct(b.score)}</b> ${small(`${b.n} q`)}` : small("not run")}`;
    })]);
  }
  const b = r.benchmarks[c];
  return b ? rich`${b.name}: <b>${pct(b.score)}</b> ${small(`${b.n} q${b.errors ? `, ${plural(b.errors, "error")}` : ""}`)}` : rich`not run`;
}
const partialTip = (pc) => lines([rich`<b>Partial result</b>: ${pc.items} of the ${pc.maxItems} questions a full Easy run would give.`,
  pc.missing.length && `Not run: ${pc.missing.map(benchName).join(", ")}.`,
  pc.fewer.length && `Fewer questions: ${pc.fewer.map(benchName).join(", ")}.`,
  "Its scores lean on fewer questions, so compare with care."]);

// The thinking level of a run
function thinkingCell(r) {
  const level = shownLevel(r), share = Math.round(100 * (r.off_thinking ?? 0));
  const why = level === "min" && `This model has no real Off: it thought anyway${share > 50 ? ` (in ${share}% of its answers)` : ""}. Compare it with other models at Low.`;
  return `<td class="eff-c"><span class="eff-cell" ${tip(why)}>${effMark(level, why)}${esc(effLabel(level))}</span></td>`;
}

const isWhole = (r, pc) => (!r.status || r.status === "done") && (!pc || pc.old);
// Before a model's name: how it's going if it hasn't finished, a warning if the run left questions out, or a star for the best
function nameIcon(r, pc, star) {
  if (isWhole(r, pc)) return star;
  return r.status && r.status !== "done" ? stateIcon(r.status) : partialIcon(partialTip(pc));
}
// How many questions it took: "178 q", or "24 of 178 q" while some are missing. A column of its own replaces the plain count.
function questionsText(r, pc, column) {
  const asked = r.speed.asked && !column ? `<span ${tip(plural(r.speed.asked, "question"))}>${r.speed.asked.toLocaleString()} q</span>` : "";
  if (pc?.old) return `${asked && `${asked} · `}<span class="partial" ${tip("This run took tests that have been replaced since, and not all of today's. Its scores don't compare with newer runs.")}>older tests</span>`;
  const going = r.status !== "done" && r.planned > r.speed.items, [n, all] = going ? [r.speed.items, r.planned] : [pc?.items, pc?.maxItems];
  return all ? `<span class="so-far s-${r.status && r.status !== "done" ? esc(r.status) : "partial"}" ${tip(pc ? partialTip(pc) : `${n} of ${all} questions so far`)}>${n.toLocaleString()} of ${all.toLocaleString()} q</span>` : asked;
}
const quantText = ({ info }) => info?.gguf_variant && `<span ${tip(quantTip(info.gguf_variant))}>${esc(shortQuant(info.gguf_variant))}</span>`;

// rows: best first in this view (that order gives the rank).
// uc: "overall" (one column per use case) or one use case (then one column per test).
// sort: {k, up} changes only the order on screen; null is the normal ranking. An arrow goes best first, reversed, then back to normal.
// partial: row -> what it's missing. onCell(row, test): what clicking a test's score does.
export function rankTable({ el, rows, uc, sort, partial = new Map(), open, onUc, onSort, onCell }) {
  const showUc = uc === "overall", off = columnsOff();
  if (!rows.some((r) => r.run) && new Set(rows.map((r) => r.backend)).size < 2) off.add("server");       // a run's own page: all on the same one
  const on = (k) => !off.has(k);
  if (sort && off.has(sort.k)) sort = null;
  const rank = new Map(rows.map((r, i) => [r, i + 1]));
  const cols = showUc ? Object.keys(CFG.use_cases).filter((k) => on(k) && rows.some((r) => r.use_cases[k]))
    : Object.keys(CFG.use_cases[uc].weights).filter((b) => rows.some((r) => r.benchmarks[b]));
  const colName = (c) => (showUc ? ucShort(c) : benchName(c).split(" (")[0]);
  const colVal = (r, c) => (showUc ? r.use_cases[c]?.score : r.benchmarks[c]?.score);

  // Columns where everyone scores within 5 points don't separate the models: fade them. Otherwise one
  // crown: of the finished models that show the best score, the highest in this ranking gets it.
  const colInfo = Object.fromEntries(cols.map((c) => {
    const v = rows.map((r) => colVal(r, c)).filter((x) => x != null).sort((x, y) => y - x), flat = v.length >= 3 && v[0] - v[v.length - 1] <= 0.05;
    const whole = rows.filter((r) => colVal(r, c) != null && isWhole(r, partial.get(r))), top = pct(Math.max(...whole.map((r) => colVal(r, c))));
    return [c, { flat, winner: !flat && v.length >= 2 ? whole.find((r) => pct(colVal(r, c)) === top) : null }];
  }));
  const headTip = (c) => {
    const base = showUc ? ucMix(c) : lines([rich`<b>${benchName(c)}</b>`, benchInfo(c)?.description && small(benchInfo(c).description)]);
    const { flat } = colInfo[c];
    return !flat ? base : rich`${base}<br>${small("Faded: every model scores about the same here")}`;
  };

  // Missing values always go last
  // Of all questions, or of the task type that is open
  const count = (r, k) => (showUc ? r.speed[k] : cols.reduce((sum, c) => sum + (r.benchmarks[c]?.[k === "items" ? "n" : k] || 0), 0));
  const fewest = (x) => (x == null ? null : -x);
  const special = { score: (r) => ucScore(r, uc), speed: (r) => r.speed.tokens_per_sec || null, time: (r) => fewest(r.speed.time_taken), questions: (r) => r.speed.asked || null,
    energy: (r) => fewest(energyUsed(r)), wrong: (r) => fewest(count(r, "wrong")) };
  const val = (r, k) => (special[k] ? special[k](r) : colVal(r, k));
  const shown = !sort ? rows : [...rows].sort((a, b) => {
    const x = val(a, sort.k), y = val(b, sort.k);
    return (x == null) - (y == null) || (x == null ? 0 : sort.up ? x - y : y - x) || rank.get(a) - rank.get(b);
  });
  const cur = sort || { k: "score", up: false };
  const arrow = (k, name) => {
    const active = cur.k === k, says = !active ? `Sort by ${name}, ${{ speed: "fastest", time: "shortest", energy: "least", wrong: "fewest", questions: "most" }[k] || "best"} first` : cur.up ? "Back to the normal ranking" : "Reverse the order";
    return `<button type="button" class="sort-btn ${active ? "on" : ""}" data-sort="${esc(k)}" aria-label="Sort by ${esc(name)}" ${tip(says)}>${!active ? "↕" : cur.up ? "▲" : "▼"}</button>`;
  };

  const best = rows.length > 1 ? ucScore(rows[0], uc) : null;
  const names = rows.map((r) => shortName(r.model, r.backend)), cut = rows.map((r) => shortName(r.model, r.backend, 24));      // 25 with the …
  const nameOf = (i) => (cut.filter((x, j) => x === cut[i] && names[j] !== names[i]).length ? names[i] : cut[i]);      // whole if cutting makes two models look alike
  const scoreName = showUc ? "Overall" : ucShort(uc);

  // Score columns are all equally wide, with titles of one size: the longest has to fit, and a very long one gets two lines
  const ONE_LINE = 10, extra = START_OFF.some(on), share = Math.min(12, (extra ? 47 : 57) / cols.length);
  const ems = (name) => textWidth(name, 100, 700) / 100; // width in letters of size 1
  const longest = Math.max(...cols.map((c) => colName(c)).map((name) => (name.length <= ONE_LINE ? ems(name) : Math.max(ems(name) * 0.6, ...name.split(" ").map(ems)))));
  const headCell = (c) => `<th class="col" style="width:${share}%; --ems:${longest.toFixed(2)}"><span class="th-in"><button class="th-t ${colInfo[c].flat ? "flat" : ""} ${colName(c).length > ONE_LINE ? "wrap" : ""}" ${tip(headTip(c))} data-${showUc ? "uc" : "bk"}="${esc(c)}">${esc(colName(c))}</button>${arrow(c, colName(c))}</span></th>`;
  const scoreCell = (r, c) => {
    const v = colVal(r, c), top = r === colInfo[c].winner, about = cellTip(r, c, showUc);
    const test = !showUc && v != null;
    return `<td class="heat ${v == null ? "na" : scoreHeat(v)} ${top ? "top" : ""}" ${test ? `data-b="${esc(c)}"` : ""} ${tip(about)}>${top ? '<i class="crown"></i>' : ""}${pct(v)}</td>`;
  };
  const twoLines = (main, under, about = "", kind = "num") => `<td class="two ${kind}" ${tip(about)}><b>${esc(main)}</b><span class="under">${esc(under)}</span></td>`;
  const numKind = (heat) => (heat ? `num heat ${heat}` : "num");
  const timeCell = (r) => {
    const took = r.speed.time_taken, [heat, about] = timeHeat(r);
    return `<td class="${numKind(heat)}" ${tip(about)}>${took ? fmtDur(took) : "–"}</td>`;
  };
  const energy = (r) => { const { html, heat, about } = energyCell(r); return `<td class="${numKind(heat)}" ${tip(about)}>${html}</td>`; };
  const wrongCell = (r) => twoLines(count(r, "wrong") ?? "–", `of ${count(r, "items")}`, count(r, "partly") ? `And ${count(r, "partly")} partly right` : "");
  const lastCells = (r, { speed: s } = r) => [
    on("wrong") && wrongCell(r),
    on("speed") && `<td class="${numKind(speedHeat(s.tokens_per_sec))}">${fmtTps(s.tokens_per_sec)}</td>`,
    on("time") && timeCell(r),
    on("energy") && energy(r),
    on("questions") && `<td class="num">${r.speed.asked?.toLocaleString() ?? "–"}</td>`,
    on("profile") && `<td>${esc(profileLabel(r.profile))}</td>`,
    on("computer") && twoLines(...computerLines(s.hardware), computerTip(s.hardware), "computer"),
  ].filter(Boolean).join("");
  const row = (r) => {
    const i = rank.get(r) - 1, name = names[i], sc = ucScore(r, uc), pc = partial.get(r);
    const scoreTip = sc != null && `Tested on ${plural(r.speed.asked || r.speed.items, "question")}`;
    const twin = names.filter((n) => n === name).length > 1;
    const under = [r.run && !on("profile") && esc(profileLabel(r.profile)), r.run && `run #${r.number}`, questionsText(r, pc, on("questions")), quantText(r)].filter(Boolean).join(" · ");
    return `<tr class="click" data-i="${i}" title="Open ${esc(name)} (${esc(effTxt(shownLevel(r)))}) - full report">
      <td class="rank"><span class="star-slot">${nameIcon(r, pc, best != null && sc === best ? `<i class="star" ${tip(showUc ? "Best overall" : `Best in ${scoreName}`)}></i>` : "")}</span><span ${tip(scoreTip)}>${sc == null ? "–" : "#" + rank.get(r)}</span></td>
      <td><div class="mname" title="${esc(r.model)} · ${esc(r.backend)} server">${modelLogo(r.model)}<button class="plain">${esc(nameOf(i))}</button>${twin && !on("server") ? `<span class="srv">${esc(r.backend)}</span>` : ""}</div>
        ${under ? `<span class="under of-run">${under}</span>` : ""}</td>
      ${on("server") ? `<td class="srv-cell">${serverLogo(r.backend)}${esc(r.backend)}</td>` : ""}
      ${on("thinking") ? thinkingCell(r) : ""}
      <td ${tip(scoreTip)}><div class="overall meter ${pc ? "is-partial" : ""}">${scoreMeter(sc)}<b>${pct(sc)}</b></div></td>
      ${cols.map((c) => scoreCell(r, c)).join("")}${lastCells(r)}
      <td class="chev">›</td></tr>`;
  };

  const sortHead = (k, name, about) => `<th class="num"><span class="th-in"><span ${tip(about)}>${name}</span>${arrow(k, name)}</span></th>`;
  const heads = ['<th class="rank-h">Rank</th><th>Model</th>', on("server") && `<th ${tip("The app that ran the model. The same model can answer differently in another one.")}>Server</th>`,
    on("thinking") && '<th class="eff-h">Thinking</th>',
    `<th><span class="th-in">${esc(scoreName)}${arrow("score", scoreName)}</span></th>`, ...cols.map(headCell),
    on("wrong") && sortHead("wrong", "Wrong", "Answers that scored nothing"),
    on("speed") && sortHead("speed", "Speed", "Tokens per second"),
    on("time") && sortHead("time", "Duration", "Without loading the model. The colour compares it with what's expected."),
    on("energy") && sortHead("energy", "Energy", "Used by the graphics card, compared with what's expected"),
    on("questions") && sortHead("questions", "Questions", ""),
    on("profile") && "<th>Profile</th>",
    on("computer") && `<th class="computer" ${tip("The computer that ran the model. Change it in Settings.")}>Computer</th>`, "<th></th>"].filter(Boolean).join("");
  el.innerHTML = `${showUc ? "" : `<div class="drill"><button class="btn small-btn" data-uc="overall">${ICONS.back}All task types</button><b>${esc(CFG.use_cases[uc].label)}</b>
      <span class="muted small">Each column is one of its tests</span></div>`}
    <table class="${extra ? "tight" : ""}"><thead><tr>${heads}</tr></thead><tbody>${shown.map(row).join("")}</tbody></table>`;

  $$("tr.click", el).forEach((tr) => (tr.onclick = (e) => {
    hideTip();
    const r = rows[+tr.dataset.i], test = onCell && e.target.closest("td[data-b]");
    if (test) onCell(r, r.benchmarks[test.dataset.b]); else open(r);
  }));
  $$("[data-uc]", el).forEach((x) => (x.onclick = () => { hideTip(); onUc(x.dataset.uc); }));
  $$("[data-bk]", el).forEach((x) => (x.onclick = () => { hideTip(); openBenchmark(x.dataset.bk); }));
  $$("[data-sort]", el).forEach((b) => (b.onclick = () => {
    hideTip();
    const k = b.dataset.sort;
    onSort(cur.k !== k ? { k, up: false } : cur.up ? null : { k, up: true });
  }));
}
