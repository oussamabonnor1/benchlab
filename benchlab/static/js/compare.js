// Two runs side by side, always older → newer: what was set, what they used, and how the scores moved. Either of the models
// that are in both runs, or of any two models you pick, one from each run.
import { CFG, effLabel, esc, fmtDate, fmtDur, pct, plural, profileLabel, shortName, ucShort } from "./core.js";
import { nameHtml } from "./logos.js";
import { ICONS, tip } from "./ui.js";
import { byScore, countedUcs, scoreSE, ucScore, withStandIns } from "./ranking.js";
import { computerName } from "./hardware.js";
import { USAGE } from "./usage.js";

const CLEAR = 10; // percent: a smaller change in time, speed or energy could be chance
const compared = USAGE.filter((x) => x.total);
const sum = (xs) => xs.reduce((a, x) => a + x, 0);
const TOTALS = { sum, mean: (xs) => sum(xs) / xs.length, max: (xs) => Math.max(...xs) };

// A change as an arrow. good: 1 better, -1 worse, 0 neither. sure: too big to be chance, so it gets a filled background
const move = (diff, unit, good, sure) => (!diff ? '<span class="move">=</span>'
  : `<span class="move ${good > 0 ? "good" : good < 0 ? "bad" : ""} ${sure ? "sure" : ""}">${diff > 0 ? "▲" : "▼"}${Number.isFinite(diff) ? ` ${Math.abs(diff)}${unit}` : ""}</span>`); // up from zero has no percentage
const none = '<td class="num muted">–</td>';
// Both runs measured it (a model that failed has no answers, so nothing to compare)
const both = (x, pair) => pair.every((m) => m.speed.items && x.of(m) != null);

// How something moved, from the value of one run to that of the other. n, k: the questions each asked.
// If one asked clearly more, what grows with the questions is shown and compared per question.
function usageMove(x, from, to, n, k) {
  const each = x.perQuestion && Math.max(n, k) / Math.min(n, k) > 1.05, show = each ? x.showEach : x.show;
  const about = each ? `Per question. In total: ${x.show(from)} for ${n.toLocaleString()} questions, then ${x.show(to)} for ${k.toLocaleString()}.` : "";
  const share = x.counted && from / n, diff = Math.round(!x.counted ? (each ? to / k * n : to) / from * 100 - 100 : each ? (to / k - share) * 100 : to - from);
  // The same answer whichever of the two comes first
  const all = (from + to) / (n + k), [low, high] = (each ? [from / n, to / k] : [from, to]).sort((p, q) => p - q);
  const sure = x.counted ? Math.abs(to / k - share) > 1.96 * Math.sqrt(all * (1 - all) * (1 / n + 1 / k)) : Math.round((high / low - 1) * 100) >= CLEAR;
  const unit = x.counted && !each ? "" : "%", gain = diff * x.better;
  return { badge: move(diff, unit, gain, sure && x.better !== 0), gain, from: show(each ? from / n : from), to: show(each ? to / k : to), about, each: each && !x.counted };
}

function settingsCard(A, B, link) {
  const questions = ({ models }) => Math.max(0, ...models.map((m) => m.speed.items || 0));
  const rows = [["Date", ({ run }) => fmtDate(run.created)], ["Duration", ({ run }) => fmtDur(run.elapsed || null)],
    ["Profile", ({ run }) => profileLabel(run.profile)], ["Thinking", ({ run }) => effLabel(run.thinking)], ["Server", ({ run }) => run.backends.join(" + ")],
    ["Computer", ({ run }) => computerName(run.hardware)], ["Seed", ({ run }) => run.seed], ["Questions per model", questions], ["Models", ({ models }) => models.length]];
  return `<div class="card"><h3>Settings</h3><table class="cmp-set"><thead><tr><th></th><th>${link(A.run)}</th><th>${link(B.run)}</th></tr></thead><tbody>
    ${rows.map(([label, of]) => { const x = of(A), y = of(B); return `<tr class="${x !== y && !["Date", "Duration"].includes(label) ? "diff" : ""}"><td class="muted">${label}</td><td>${esc(x)}</td><td>${esc(y)}</td></tr>`; }).join("")}</tbody></table>
    <p class="small muted">Highlighted rows differ. Compare like with like (same profile and thinking) for a fair answer.</p></div>`;
}

// Everything the shared models used, added up; or what two different models used
function totalsCard(pairs, link, a, b, pick, two) {
  const row = (x) => {
    const known = pairs.map(([ma, mb]) => [ma, mb]).filter((pair) => both(x, pair));
    if (!known.length) return "";
    const [from, to] = [0, 1].map((i) => TOTALS[x.total](known.map((pair) => x.of(pair[i])))), [n, k] = [0, 1].map((i) => sum(known.map((pair) => pair[i].speed.items)));
    const moved = usageMove(x, from, to, n, k);
    const same = x.label === "Duration" && !pick ? " (same models)" : ""; // the run's own is in the other card
    return `<tr><td class="muted" ${tip(x.about)}>${x.label}${same}${(pairs.length > 1 && { mean: " (average)", max: " (highest)" }[x.total]) || ""}${moved.each ? " per question" : ""}</td><td>${esc(moved.from)}</td><td>${esc(moved.to)}</td><td ${tip(moved.about)}>${moved.badge}</td></tr>`;
  };
  const head = (run, m) => `<th>${link(run)}${two ? `<div class="cmp-name" title="${esc(m.model)}">${nameHtml(m.model, m.backend, 25)}</div>` : ""}</th>`;
  return `<div class="card"><h3>What they used</h3><table class="cmp-set"><thead><tr><th></th>${head(a, pairs[0][0])}${head(b, pairs[0][1])}<th>${two ? "Difference" : "Change"}</th></tr></thead><tbody>${compared.map(row).join("")}</tbody></table>
    ${pick ? "" : `<p class="small muted">Only the ${plural(pairs.length, "model")} in both runs.</p>`}</div>`;
}

// Overall counts only the task types both runs have (shared), or a type that one run skipped would look like a change
const score = (m, uc, shared) => (uc !== "overall" || shared.length === countedUcs(m).length ? ucScore(m, uc)
  : shared.length ? sum(shared.map((u) => ucScore(m, u))) / shared.length : null);
const scoreTd = (v, uc, badge = "", said = "") => `<td class="num" ${said}>${uc === "overall" ? `<b>${pct(v)}</b>` : pct(v)}${badge}</td>`;
// One cell for each of the two models: [of the first, of the second]. Each says how it compares with the other one.
function scoreCells([ma, mb, shared], uc) {
  const x = score(ma, uc, shared), y = score(mb, uc, shared), diff = pct(y) - pct(x);
  const noise = 1.96 * Math.hypot(scoreSE(ma, uc, shared) || 0, scoreSE(mb, uc, shared) || 0) * 100, sure = Math.abs(y - x) * 100 > noise;
  const about = `${sure ? "Bigger than the margin of error" : "Within the margin of error"} (about ±${Math.max(1, Math.round(noise))} points), ${sure ? "so likely a real difference." : "so it could be chance."}`;
  const only = uc === "overall" ? `Average of the ${plural(shared.length, "task type")} both have: ${shared.map(ucShort).join(", ")}.` : "";
  return [[ma, x, diff < 0], [mb, y, diff > 0]].map(([m, mine, ahead]) => {
    const both = x != null && y != null, v = both ? mine : ucScore(m, uc), by = ahead ? Math.abs(diff) : -Math.abs(diff);
    const said = tip(both && [diff && about, only].filter(Boolean).join("\n"));
    return scoreTd(v, uc, both && diff ? move(by, "", by, sure) : "", said);
  });
}
function usageCells([ma, mb], x) {
  if (!both(x, [ma, mb])) return [ma, mb].map((m) => (m.speed.items && x.of(m) != null ? `<td class="num">${esc(x.show(x.of(m)))}</td>` : none));
  const to = (from, m) => usageMove(x, x.of(from), x.of(m), from.speed.items, m.speed.items);
  return [to(mb, ma), to(ma, mb)].map((moved) => `<td class="num" ${tip(moved.about)}>${esc(moved.to)}${moved.each ? " each" : ""}${moved.gain ? moved.badge : ""}</td>`);
}

const inBoth = (A, B) => A.models.map((ma) => [ma, B.models.find((mb) => mb.model === ma.model)]).filter(([, mb]) => mb);
// Is there anything to compare in those? Not if the other run hasn't come to them yet.
export const shareAnswers = (A, B) => inBoth(A, B).some((pair) => pair.every((m) => m.speed.items));
// Two models to start with: the best of each run
export const bestTwo = (A, B) => [A, B].map(({ models }) => models.indexOf([...models].sort(byScore("overall"))[0]));

// Which models: those in both runs, or one of each. Only there when there is something to choose.
function choice(A, B, pick) {
  if (A.models.length * B.models.length < 2) return "";
  const which = ({ run, models }, side) => (models.length < 2 ? `<span>${nameHtml(models[0].model, models[0].backend)}</span>`
    : `<select data-side="${side}" aria-label="Model of run #${run.id}">${models.map((m, i) => `<option value="${i}" ${i === pick[side] ? "selected" : ""}>${esc(shortName(m.model, m.backend))}${run.backends.length > 1 ? ` (${esc(m.backend)})` : ""}</option>`).join("")}</select>`);
  const chips = inBoth(A, B).length ? `<div class="chips think-seg"><button class="chip ${pick ? "" : "active"}" data-cmp="same">${ICONS.same}Same models</button><button class="chip ${pick ? "active" : ""}" data-cmp="two">${ICONS.swap}Any two models</button></div>` : "";
  return `<div class="cmp-pick">${chips}${pick ? `<span class="muted">#${A.run.id}</span>${which(A, 0)}<span class="muted">with #${B.run.id}</span>${which(B, 1)}` : ""}</div>`;
}

// link: makes a link to one of the runs. pick: which model of each, or null for all that are in both
export function compareHtml(A, B, link, pick) {
  const a = A.run, b = B.run, ucs = Object.keys(CFG.use_cases).filter((u) => [...A.models, ...B.models].some((m) => m.use_cases[u]));
  const two = !!pick && A.models[pick[0]].model !== B.models[pick[1]].model;
  const pairs = (pick ? [[A.models[pick[0]], B.models[pick[1]]]] : inBoth(A, B))
    .map((pair) => { const [ma, mb] = pair.map(withStandIns); return [ma, mb, countedUcs(ma).filter((u) => mb.use_cases[u])]; });
  const heads = (names) => names.map(([label, about]) => `<th class="num" ${tip(about)}>${esc(label)}</th>`).join("");
  const name = (m, run) => `<td><b title="${esc(m.model)}">${nameHtml(m.model, m.backend, 25)}</b></td><td><span class="badge">#${run.id} · ${esc(effLabel(run.thinking))}${run.backends.length > 1 ? ` · ${esc(m.backend)}` : ""}</span></td>`;
  const title = (what) => (pick ? what : `Same models: ${what.toLowerCase()}`);
  // The better one first, and the best pair on top
  const overall = ([ma, mb, shared]) => [ma, mb].map((m) => score(m, "overall", shared) ?? -1);
  const ranked = [...pairs].sort((x, y) => Math.max(...overall(y)) - Math.max(...overall(x)));
  const table = (names, cells, others = "") => `<div class="card flush table-wrap"><table class="cmp-table"><thead><tr><th>Model</th><th>Run</th>${heads(names)}</tr></thead>
    ${ranked.map((pair) => {
      const cols = cells(pair), [x, y] = overall(pair), rows = [0, 1].map((i) => `<tr>${name(pair[i], [a, b][i])}${cols.map((c) => c[i]).join("")}</tr>`);
      return `<tbody>${(y > x ? rows.reverse() : rows).join("")}</tbody>`;
    }).join("")}${others}</table></div>`;
  const shown = new Set(pairs.flatMap(([ma, mb]) => [`a${ma.model}`, `b${mb.model}`]));
  const others = [["a", A], ["b", B]].flatMap(([side, { run, models }]) => models.filter((m) => !shown.has(side + m.model)).map((m) => ({ m, run }))).sort((x, y) => byScore("overall")(x.m, y.m));
  const rest = !others.length ? "" : `<tbody class="cmp-rest"><tr><th colspan="${ucs.length + 3}">Other models in these runs</th></tr>
    ${others.map(({ m, run }) => `<tr>${name(m, run)}${["overall", ...ucs].map((u) => scoreTd(ucScore(m, u), u)).join("")}</tr>`).join("")}</tbody>`;
  return `${choice(A, B, pick)}<div class="cmp-grid">${settingsCard(A, B, link)}
    ${totalsCard(pairs, link, a, b, pick, two)}</div>
    <div class="sec-head"><h2>${title("Scores")}</h2></div>
    ${table([["Overall"], ...ucs.map((u) => [ucShort(u)])], (pair) => ["overall", ...ucs].map((u) => scoreCells(pair, u)), rest)}
    <div class="sec-head"><h2>${title("Speed and use")}</h2></div>
    ${table(compared.map((x) => [x.label, x.about]), (pair) => compared.map((x) => usageCells(pair, x)))}`;
}
