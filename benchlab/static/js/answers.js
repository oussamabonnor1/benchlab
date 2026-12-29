// How answers are shown: the pass/fail mark, one question in full screen, and the mosaic (one square per question).
import { $, $$, answerQuery, api, benchName, esc, latest, oneLine, plural } from "./core.js";
import { nameHtml } from "./logos.js";
import { pieces, richText } from "./code.js";
import { formula } from "./formula.js";
import { closeFull, full, ICONS, openFull, toast } from "./ui.js";

export const isRight = (score) => score >= 0.999;
export const markHtml = (s, err) => (err ? '<span class="mark fail" title="error">!</span>' : isRight(s) ? '<span class="mark pass">✓</span>'
  : s <= 0 ? '<span class="mark fail">✗</span>' : `<span class="mark part">${Math.round(s * 100)}</span>`);

const picture = (url, alt) => `<a class="media" href="${esc(url)}" target="_blank" rel="noopener"><img src="${esc(url)}" alt="${alt}" loading="lazy"></a>`;
export const questionPicture = (url) => (url ? picture(url, "The picture this question is about") : "");
// The picture a Vision question is about, or the screenshot of a 3D page the model wrote
const mediaHtml = (r) => questionPicture(r.picture) + madeHtml(r);
function madeHtml(r) {
  const q = answerQuery(r);
  return (r.shot ? picture(`/api/shot?${q}`, "Screenshot of the page the model made") : "")
    + (r.page ? `<p class="small"><a href="/api/page?${esc(q)}" target="_blank" rel="noopener">Open the page the model made ↗</a></p>` : "");
}

const checksHtml = (r) => (r.checks?.length ? `<ul class="checks">${r.checks.map(([what, ok]) => `<li class="${ok ? "" : "no"}" title="${ok ? "right" : "wrong"}"><span>${esc(what)}</span></li>`).join("")}</ul>` : "");
const EXPECTED = /expected (.+?), got (.*)$/s, ROOM = 200;
// An answer that is a formula without $ around it, like \\frac{3}{4}
const shortHtml = (text) => (/\\[a-z]|[\^_]\{/i.test(text) && text.length <= ROOM && formula(text.replace(/^\$|\$$/g, ""))) || esc(oneLine(text, ROOM));
const compareHtml = (correct, got, look) => `<div class="det-diff">${[["Correct answer", correct, "e"], ["Model's answer", got || "(nothing)", look]]
  .map(([name, text, cls]) => `<div class="${cls}"><span>${name}</span><b class="${text.length > 24 ? "long" : ""}">${shortHtml(text)}</b></div>`).join("")}</div>`;
// What was right and wrong about an answer, at a glance
function verdictHtml(r) {
  const ok = !r.error && isRight(r.score), bad = r.error || r.score <= 0;
  if (r.error) return `<div class="det-why bad">Error: ${esc(oneLine(r.error, 220))}</div>`;
  if (r.fields?.length && !ok) {
    const [right, wrong] = [true, false].map((x) => r.fields.filter((f) => f[3] === x));
    return `${wrong.map(([name, correct, got]) => `<h4 class="det-wrong">What went wrong: ${esc(name)}</h4>${compareHtml(correct, got, "g")}`).join("")}
      <p class="small muted det-right">${right.length} of ${r.fields.length} fields right${right.length ? `: ${right.map(([name]) => esc(name)).join(", ")}` : ""}</p>`;
  }
  const [, expected, got] = EXPECTED.exec(r.detail || "") || [];
  if (expected != null) return compareHtml(expected, got, ok ? "e" : bad ? "g" : "p");
  return r.checks?.length ? checksHtml(r) : `<div class="det-why ${ok ? "good" : bad ? "bad" : ""}">${/^correct: ./.test(r.detail || "") ? `correct: ${shortHtml(r.detail.slice(9))}` : esc(oneLine(r.detail, 220))}</div>`;
}
const isLong = (text) => text.length > ROOM || text.includes("\n");
// The rule this benchmark goes by, and what the verdict had no room for
function gradingHtml(r) {
  if (r.error) return '<p class="small">It got an error instead of an answer, so it isn\'t counted.</p>';
  const [, expected, got] = EXPECTED.exec(r.detail || "") || [];
  const unseen = r.checks?.some(([what, ok]) => !ok && what.startsWith("you can see")) && r.checks.some(([, ok]) => ok);
  const lines = [expected?.length > ROOM && `Correct answer: ${expected}`, got?.length > ROOM && `Model's answer: ${got}`,
    expected == null && !r.fields?.length && ((r.checks?.length && /\d+ of \d+/.exec(r.detail)?.[0].concat(" right")) || (r.detail?.length > 220 && r.detail)),
    r.extracted && r.extracted !== got && !r.fields?.length && !r.tool_calls && !isLong(r.extracted) && `Read from the answer: ${r.extracted}`,
    `Score: ${Math.round(r.score * 100)} of 100${unseen ? ", at most half because you can't see all of it" : ""}`];
  return `${r.how_graded ? `<p class="small">${esc(r.how_graded)}</p>` : ""}<pre>${lines.filter(Boolean).map(esc).join("\n")}</pre>`;
}

const spent = (r) => [r.total_time != null && `${r.total_time.toFixed(1)} s`, r.completion_tokens && `${esc(r.completion_tokens)} tokens`].filter(Boolean);
const messages = (r) => { try { return JSON.parse(r.prompt || "[]"); } catch { return [{ role: "user", content: r.prompt }]; } };
const WHO = { system: "Instructions", user: "Question", assistant: "Earlier answer" };
// The question as it is on the small card: without the answer-format instructions around it. Of a long one: how it starts, and its last line
function asked(text) {
  const q = String(text).split(/\n(?:Rules:\n|Think it through|Reply with|Return the complete|Answer with|Finish with one final line)/)[0].split("\n\nEMAIL:\n").at(-1).trim();
  if (q.length <= 600) return q;
  if (q.includes("```")) return q.split("\n").slice(0, 20).join("\n").slice(0, 900) + "\n…";
  return `${q.slice(0, 350)}…\n\n${q.length > 700 ? "…" : ""}${q.split("\n").at(-1).slice(-250)}`;
}
export const loadAnswer = (which) => api(`/api/result?${answerQuery(which)}`);

// ---------- one question in full screen ----------
const same = (a, b) => !!a && a.run_id === b.run_id && a.model === b.model && a.bench === b.bench && a.item_id === b.item_id;
const fullTurn = latest();
let step = () => {}, wakeArrows = () => {}, raw = false;      // raw: exactly as it was written, until you switch back
const shown = (text) => (raw ? `<div class="as-is">${esc(text)}</div>` : richText(text));
const section = (title, body) => `<h4>${title}</h4>${body}`;
const json = (text) => { try { return JSON.stringify(JSON.parse(text), null, 2); } catch { return text; } };
// around: gives the questions before and after it, as [{ run_id?, model, bench, item_id, at, of }]; moved: called with the one the arrows went to
export async function openAnswer(run_id, which, around, moved = () => {}) {
  const current = fullTurn();
  let r;
  try { r = await loadAnswer({ run_id: which.run_id ?? run_id, model: which.model, bench: which.bench, item_id: which.item_id }); } catch (e) { return toast(e.message, "bad"); }
  if (!current()) return;
  const said = messages(r), list = around(), i = list.findIndex((x) => same(x, which)), here = list[i];
  const arrow = (by, name, sign) => `<button class="btn icon-btn" data-step="${by}" aria-label="${name} question" title="${name} question (${sign})" ${list[i + by] ? "" : "disabled"}>${ICONS[by < 0 ? "back" : "next"]}</button>`;
  const other = r.extracted && isLong(r.extracted) && !r.fields?.length && !r.tool_calls && !(r.response || "").includes(r.extracted.trim());      // an answer taken from the thinking
  const pressed = document.activeElement?.dataset?.step;
  openFull(`<header class="full-head">${markHtml(r.score, r.error)}<h3>${esc(benchName(r.bench))}</h3>
      <span class="muted small full-about">${[here && `question ${here.at} of ${here.of}`, `<span title="${esc(r.model)}">${nameHtml(r.model, "")}</span>`, ...spent(r)].filter(Boolean).join(" · ")}</span>
      <button class="btn small-btn full-raw" aria-pressed="${raw}" title="Show exactly what was sent and what came back, with every mark in it">${ICONS.code}As written</button>
      <span class="full-go">${arrow(-1, "Previous", "←")}${arrow(1, "Next", "→")}<button class="btn icon-btn" data-close aria-label="Close" title="Close (Esc)">${ICONS.cross}</button></span></header>
    <div class="full-verdict">${verdictHtml(r)}</div>
    <div class="full-two">
      <section tabindex="0" aria-label="Question sent to the model">${section("Question sent to the model", questionPicture(r.picture)
        + said.map((m) => (said.length > 1 ? `<h5>${esc(WHO[m.role] || m.role)}</h5>` : "") + shown(m.content)).join(""))}</section>
      <section tabindex="0" aria-label="Model's answer">${r.tool_calls && !r.response ? "" : section("Model's answer", madeHtml(r) + (r.response || r.error ? shown(r.response || "ERROR: " + r.error) : '<p class="muted">(empty)</p>'))}
        ${other ? section("What was graded", richText(`\`\`\`${pieces(said.at(-1)?.content).find(([code]) => code)?.[2] || ""}\n${r.extracted}\n\`\`\``)) : ""}
        ${r.tool_calls ? section("Tools the model called", richText("```json\n" + json(r.tool_calls) + "\n```")) : ""}
        ${r.reasoning ? section("The model's thinking", `<div class="muted">${shown(r.reasoning)}</div>`) : ""}</section>
    </div>
    <footer class="full-graded"><h4>How it was graded</h4>${gradingHtml(r)}</footer>`);
  step = (by) => {
    const now = around(), to = now[now.findIndex((x) => same(x, which)) + by];
    if (!to || !same(now[now.indexOf(to) - by], which)) return;
    moved(to);
    openAnswer(run_id, to, around, moved);
  };
  $$("[data-step]", full).forEach((b) => (b.onclick = () => step(+b.dataset.step)));
  wakeArrows = () => {      // during a run new answers come in behind it
    const now = around(), at = now.findIndex((x) => same(x, which));
    $$("[data-step]", full).forEach((b) => (b.disabled = at < 0 || !now[at + Number(b.dataset.step)]));
  };
  $(".full-raw", full).onclick = async () => {
    raw = !raw;
    await openAnswer(run_id, which, around, moved);
    $(".full-raw", full)?.focus();
  };
  $("[data-close]", full).onclick = closeFull;
  const again = pressed && $(`[data-step="${pressed}"]:not(:disabled)`, full);
  (again || $("section", full)).focus();
}
full.addEventListener("close", () => {
  fullTurn();      // an answer still on its way doesn't open it again
  if (document.activeElement === document.body) $$(".det-full").find((b) => b.offsetParent)?.focus();      // the button it came from was drawn again
});
document.addEventListener("keydown", (e) => {
  const by = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
  if (!by || !full.open || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  step(by);
});

// ---------- mosaic ----------
// One per place it's shown (el, det: selectors of the squares and of the detail panel).
// live: it follows the latest answer until a square is picked (pinned).
export const newMosaic = (el, det, props) => ({ el, det, live: false, run: null, data: null, sel: null, shown: null, current: null, pinned: false, ...props });
const shortBench = (k) => (k === "threejs" ? "3D" : benchName(k).replace(/\s*\(.*\)\s*$/, ""));

export function renderMosaic(M) {
  const d = M.data, el = $(M.el);
  if (!el || !d?.models.length) return;
  const all = d.benches.reduce((a, b) => a + b.n, 0);
  const focused = el.contains(document.activeElement) && document.activeElement.dataset.at; // drawing it again drops the focus
  el.className = "mosaic " + (all > 900 ? "xs" : all > 300 ? "s" : "");
  const several = new Set(d.models.map((m) => m.run_id)).size > 1;      // one run, on more than one server
  el.innerHTML = d.models.map((m, mi) => {
    let right = 0, n = 0, failed = 0, total = 0;
    const strips = d.benches.map((b, bi) => {
      const name = esc(shortBench(b.key));
      const got = m.cells[b.key] || [], cant = m.no_vision && b.vision ? "read pictures" : m.no_tools && b.tools ? "use tools" : "";
      if (cant) return `<div class="mos-b"><span class="mos-bn">${name}</span><span class="muted small">can't ${cant}</span></div>`;
      total += b.n;
      const cells = got.map(([item_id, s, err], i) => {
        if (err) failed++; else { n++; right += s; }
        const [cls, says] = err ? ["no", "error"] : isRight(s) ? ["", "right"] : s <= 0 ? ["no", "wrong"] : ["part", Math.round(s * 100) + "%"];
        const sel = same(M.sel, { run_id: m.run_id, model: m.model, bench: b.key, item_id });
        return `<button class="cell ${cls} ${sel ? "sel" : ""}" data-at="${mi},${bi},${i}" tabindex="-1" title="${name} · ${says}"></button>`;
      }).join("") + '<i class="cell wait"></i>'.repeat(Math.max(0, b.n - got.length));
      return `<div class="mos-b"><span class="mos-bn" title="${esc(benchName(b.key))}">${name}</span><div class="cells">${cells}</div></div>`;
    }).join("");
    const now = M.current === m.model, st = now ? "answering now" : m.status === "done" ? "finished" : n + failed || m.status === "failed" ? m.status : "waiting";
    return `<div class="mos-model ${now ? "now" : ""}"><div class="mos-h"><b title="${esc(m.model)}">${nameHtml(m.model, "")}</b>
      <span class="small ${st === "failed" ? "bad" : "muted"}">${several ? `${esc(m.backend)} · ` : ""}${esc(st)}${n ? ` · ${Math.round((100 * right) / n)}% right` : ""}${n + failed ? ` · ${n}/${total}` : ""}${failed ? ` · ${plural(failed, "error")}` : ""}</span></div><div class="mos">${strips}</div></div>`;
  }).join("");
  const cells = $$("button.cell", el);
  cells.forEach((c) => (c.onclick = () => {
    const [mi, bi, i] = c.dataset.at.split(","), model = d.models[mi], bench = d.benches[bi].key;
    Object.assign(M, { sel: { run_id: model.run_id, model: model.model, bench, item_id: model.cells[bench][i][0] }, pinned: true });
    renderMosaic(M);
  }));
  // Thousands of squares are one Tab stop; the arrow keys move between them
  const stop = cells.find((c) => c.dataset.at === focused) || $("button.sel", el) || cells[0];
  if (stop) stop.tabIndex = 0;
  if (full.open) wakeArrows();
  if (focused) stop?.focus({ preventScroll: true });
  el.onkeydown = (e) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    if (!step) return;
    e.preventDefault();
    cells[cells.indexOf(document.activeElement) + step]?.focus();
  };
  renderDetail(M);
}

// The answers of one model, in the order of the squares
const cellsOf = (M, sel, bench) => M.data.models.find((x) => x.model === sel.model && x.run_id === sel.run_id)?.cells[bench] || [];
const inOrder = (M, sel) => M.data.benches.flatMap((b) => cellsOf(M, sel, b.key)
  .map(([item_id], i) => ({ run_id: sel.run_id, model: sel.model, bench: b.key, item_id, at: i + 1, of: b.n })));

async function renderDetail(M) {
  const box = $(M.det);
  if (!box || !M.sel) return;
  const { sel, pinned } = M;
  if (same(M.shown, sel) && M.shown.pinned === pinned) return;
  let r;
  try { r = await loadAnswer({ ...sel, run_id: sel.run_id ?? M.run }); } catch { return; }
  if (!same(M.sel, sel)) return; // another square was picked meanwhile
  M.shown = { ...sel, pinned };
  const held = box.contains(document.activeElement) && document.activeElement.matches(".det-full");
  const bench = esc(shortBench(r.bench));
  const question = asked(messages(r).findLast((m) => m.role === "user")?.content || "");
  const pos = cellsOf(M, sel, sel.bench).findIndex((c) => c[0] === sel.item_id) + 1;
  box.innerHTML = `<div class="det-top">${markHtml(r.score, r.error)}<span class="pill-b">${bench}</span>
      ${!M.live ? "" : pinned ? '<button class="link-btn det-follow">Back to latest ›</button>' : '<span class="muted small det-follow">latest answer</span>'}</div>
    <h4 class="det-model" title="${esc(r.model)}">${nameHtml(r.model, "")}</h4>
    <div class="muted small">${[pos && `question ${pos} of ${bench}`, ...spent(r)].filter(Boolean).join(" · ")}</div>
    ${mediaHtml(r)}
    <div class="det-q">${richText(question)}</div>
    ${verdictHtml(r)}
    <button class="btn det-full">${ICONS.expand}Open full details</button>`;
  $(".det-full", box).onclick = () => openAnswer(M.run, sel, () => inOrder(M, sel), (to) => {
    Object.assign(M, { sel: { run_id: to.run_id, model: to.model, bench: to.bench, item_id: to.item_id }, pinned: true });
    renderMosaic(M);
  });
  if (held) $(".det-full", box).focus({ preventScroll: true });      // drawing it again drops the focus
  const follow = $("button.det-follow", box);
  if (follow) follow.onclick = () => { Object.assign(M, { pinned: false, sel: M.data.last }); renderMosaic(M); };
}
