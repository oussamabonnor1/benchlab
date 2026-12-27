// The Benchmarks page, and one benchmark in the drawer: how it works, its questions, and your edits to them.
import { $, $$, api, benchGroups, benchUrl, CFG, esc, latest, oneLine, plural, profileLabel, reloadConfig } from "./core.js";
import { richText } from "./code.js";
import { closeDrawer, drawerTurn, ICONS, openDrawer, profileOptions, skeleton, srcBadge, tip, toast } from "./ui.js";
import { refreshPage } from "./nav.js";
import { questionPicture } from "./answers.js";
import { openCustomEditor } from "./editor.js";

const PAGE_SIZE = 50, DEFAULT_SEED = 1234;
const fmtCount = (v) => (v == null ? "all" : v);
// "Easy 10 · Medium 25 · Hard all"
const fmtCounts = (counts) => Object.entries(counts).map(([p, n]) => `${esc(profileLabel(p))} ${esc(fmtCount(n))}`).join(" · ");
const isGenerated = (info) => info.source === "procedural";
// A copy of a built-in benchmark is graded by the original
const copiedFrom = (info) => (info.spec?.grader?.startsWith("bench:") ? info.spec.grader.slice(6) : null);

// Your benchmarks that couldn't be read, and why
export const unreadable = () => CFG.custom_problems.map((p) => `<p class="small bad">Not loaded: ${esc(p)}</p>`).join("");
export const newBenchmark = () => openCustomEditor(null, openBenchmark);

// "161 questions". Generated benchmarks have no total: they make new questions for every seed.
const total = (b) => (b.max_items == null ? "Unlimited" : plural(b.max_items, "question"));
function groupTotal(list) {
  const fixed = list.filter((b) => b.max_items != null), n = fixed.reduce((sum, b) => sum + b.max_items, 0);
  return [n && plural(n, "question"), fixed.length < list.length && (n ? "unlimited generated ones" : "unlimited questions")].filter(Boolean).join(" + ");
}

export async function loadBenchmarks() {
  await reloadConfig();
  $("#bm-new").onclick = newBenchmark;
  const open = new Set($$("#about-list details[open]").map((d) => d.dataset.c));      // redrawn after an edit: as you left it
  $("#about-list").innerHTML = unreadable() + benchGroups().map(([c, name, list]) => `<details class="card bm-group" data-c="${esc(c)}" ${open.has(c) ? "open" : ""}>
      <summary><h3>${esc(name)}</h3><span class="muted small">${plural(list.length, "benchmark")} · ${groupTotal(list)}</span><span class="chev" aria-hidden="true">›</span></summary>${list.map((b) => `<div class="bm-row" data-k="${esc(b.key)}" title="Open ${esc(b.name)}">
      <div><b><button class="plain">${esc(b.name)}</button></b> ${srcBadge(b.source)}${b.n_overrides ? ` <span class="badge">${b.n_overrides} of your edits</span>` : ""}
        <div class="small muted">${esc(b.description)}</div></div>
      <span class="bm-n small muted" ${tip(b.max_items == null ? "Generated: new questions for every seed" : "")}>${total(b)}</span>
      <span class="chev">›</span></div>`).join("")}</details>`).join("");
  const groups = $$("#about-list details"), all = $("#bm-all"), anyClosed = () => groups.some((d) => !d.open);
  const label = () => (all.innerHTML = anyClosed() ? `${ICONS.open}Expand all` : `${ICONS.close}Collapse all`);
  all.onclick = () => { const to = anyClosed(); groups.forEach((d) => (d.open = to)); };
  groups.forEach((d) => (d.ontoggle = label));
  label();
  $$("#about-list .bm-row").forEach((r) => (r.onclick = () => openBenchmark(r.dataset.k)));
}

// ---------- one benchmark ----------
let B = null; // the open one: {info, tab, and which questions are listed}
const bodyTurn = latest(); // what's under the tabs: the questions or the source

export async function openBenchmark(key) {
  const current = drawerTurn(), info = await api(benchUrl(key)), { custom } = info;
  if (!current()) return;
  B = { info, tab: "questions", seed: DEFAULT_SEED, n: 12, profile: "medium", q: "", offset: 0, items: [], total: 0 };
  openDrawer(`<div class="bm-head"><h1>${esc(info.name)}</h1><div class="row">${srcBadge(info.source)}<span class="badge">${esc(info.category_name)}</span></div></div>
    <p class="muted">${esc(info.reference)}</p>
    <div class="grid2 how"><div class="card"><h3>How it's made</h3><p>${esc(info.how_made)}</p></div>
      <div class="card"><h3>How it's graded</h3><p>${esc(info.how_graded)}</p></div></div>
    <div class="bm-facts small"><span><b>Questions per profile</b> ${fmtCounts(info.counts)}</span>
      ${info.data_path ? `<span><b>Data</b> <code>${esc(info.data_path)}</code></span>` : ""}
      ${info.source_file ? `<span><b>Code</b> <code>${esc(info.source_file)}</code></span>` : ""}</div>
    <div class="row bm-actions">
      ${custom ? `<button id="bm-edit" class="btn">${ICONS.edit}${copiedFrom(info) ? "Edit name & description" : "Edit details & questions"}</button><button id="bm-del" class="btn ghost danger">${ICONS.trash}Delete benchmark</button>`
        : `<button id="bm-copy" class="btn" title="Save these questions as your own benchmark that you can freely edit">${ICONS.copy}Make an editable copy</button>`}
      <span class="row" id="bm-edits"></span>
      ${isGenerated(info) ? `<span class="muted small">Generated questions change with the seed, so they're edited by making a copy.</span>` : ""}
    </div>
    <div class="chips" id="bm-tabs"><button class="chip" data-t="questions">Questions</button><button class="chip" data-t="source">${custom ? "JSON file" : "Source code"}</button></div>
    <div id="bm-body"></div>`);
  $$("#bm-tabs .chip").forEach((c) => (c.onclick = () => { B.tab = c.dataset.t; renderTab(); }));
  if (custom) {
    $("#bm-edit").onclick = () => openCustomEditor(info.spec, openBenchmark);
    $("#bm-del").onclick = async () => {
      if (!confirm(`Delete "${info.name}" and all its questions? Results already recorded stay in Runs.`)) return;
      await api(`/api/custom-benchmarks/${encodeURIComponent(key)}`, { method: "DELETE" });
      await reloadConfig();
      closeDrawer(); toast("Benchmark deleted"); refreshPage("about", "settings");
    };
  } else $("#bm-copy").onclick = () => openCopyDialog(info);
  renderEdits();
  renderTab();
}

// How many questions you edited or excluded, and the way back
function renderEdits() {
  const { key, edited, excluded } = B.info, el = $("#bm-edits");
  el.classList.toggle("hidden", !edited && !excluded);
  el.innerHTML = `<span class="muted small">${edited} edited · ${excluded} excluded</span><button class="btn small-btn ghost">${ICONS.undo}Undo all my changes</button>`;
  $("button", el).onclick = async () => {
    if (!confirm("Undo every edit and exclusion you made to this benchmark?")) return;
    await api(benchUrl(key, "/override"), { method: "DELETE" });
    toast("Back to the original questions");
    openBenchmark(key);
  };
}

async function renderTab() {
  const { info, tab } = B, body = $("#bm-body");
  $$("#bm-tabs .chip").forEach((c) => c.classList.toggle("active", c.dataset.t === tab));
  if (tab === "source") {
    body.innerHTML = skeleton(12, 24);
    const current = bodyTurn(), src = await api(benchUrl(info.key, "/source"));
    if (!current()) return;
    body.innerHTML = `<p class="small muted">${info.custom ? "This is the file that defines your benchmark. Edit it with the buttons above, or by hand in the file."
      : `Read-only here. To change how it works, edit <code>${esc(info.source_file)}</code> and restart Bench Lab, or make an editable copy.`}</p><pre class="code">${esc(typeof src === "string" ? src : JSON.stringify(src, null, 2))}</pre>`;
    return;
  }
  const generated = isGenerated(info);
  body.innerHTML = (generated
    ? `<div class="row q-controls"><label class="field inline">Seed <input id="q-seed" type="number" value="${B.seed}"></label>
        <label class="field inline">How many <input id="q-n" type="number" min="1" max="100" value="${B.n}"></label>
        <label class="field inline">Profile <select id="q-prof">${profileOptions(B.profile)}</select></label>
        <button class="btn" id="q-go">${ICONS.dice}Generate</button></div>
       <p class="small muted">A run with this seed, profile and number of questions asks exactly these${info.key === "ruler" ? " (the profile sets the document sizes)" : ""}.</p>`
    : `<div class="row q-controls"><input id="q-search" type="search" placeholder="Search questions…" value="${esc(B.q)}"><span id="q-range" class="muted small"></span>
        <button class="btn small-btn" id="q-prev">${ICONS.back}Prev</button><button class="btn small-btn" id="q-next">${ICONS.next}Next</button></div>`)
    + '<div id="q-list" class="q-list">' + skeleton(12, 41, "Loading questions") + "</div>";
  const list = (changes) => { Object.assign(B, changes); loadQuestions(); };
  if (generated) {
    $("#q-go").onclick = () => list({ seed: +$("#q-seed").value || DEFAULT_SEED, n: Math.min(100, +$("#q-n").value || 12), profile: $("#q-prof").value });
  } else {
    let typing = null;
    $("#q-search").oninput = (e) => { clearTimeout(typing); typing = setTimeout(() => list({ q: e.target.value, offset: 0 }), 250); };
    $("#q-prev").onclick = () => list({ offset: Math.max(0, B.offset - PAGE_SIZE) });
    $("#q-next").onclick = () => list({ offset: B.offset + PAGE_SIZE });
  }
  loadQuestions();
}

// ---------- questions ----------
const shortAnswer = (v) => (v == null ? "(checked by tests)" : Array.isArray(v) ? v.join(" / ") : typeof v === "object" ? "{…}" : String(v));
async function loadQuestions() {
  const { info, seed, n, offset, q, profile } = B, current = bodyTurn();
  const d = await api(benchUrl(info.key, `/items?${new URLSearchParams({ seed, n, offset, limit: PAGE_SIZE, q, profile })}`)).catch((e) => ({ error: e.message }));
  if (!current() || !$("#q-list")) return; // the drawer moved on meanwhile
  if (d.error) { $("#q-list").innerHTML = `<p class="error">${esc(d.error)}</p>`; return; }
  Object.assign(B, d);
  if (!isGenerated(info)) {
    const last = Math.min(offset + PAGE_SIZE, d.total);
    $("#q-range").textContent = d.total ? `${offset + 1}–${last} of ${d.total}` : "no matches";
    $("#q-prev").disabled = offset === 0; $("#q-next").disabled = last >= d.total;
  }
  $("#q-list").innerHTML = d.items.map((it, i) => `<div class="q-row ${it.excluded ? "excluded" : ""}" data-i="${i}">
      <button class="plain q-top" title="Click to see the full question"><code class="q-id">${esc(it.id)}</code>
        ${it.edited ? '<span class="badge">edited</span>' : ""}${it.excluded ? '<span class="badge">excluded</span>' : ""}
        <span class="q-text">${esc(oneLine(it.prompt, 200))}</span><span class="q-exp" title="Expected answer">${esc(oneLine(shortAnswer(it.expected), 40))}</span></button>
      <div class="q-detail hidden"></div></div>`).join("") || '<p class="muted small">No questions.</p>';
  $$("#q-list .q-row").forEach((row) => ($(".q-top", row).onclick = () => {
    const det = $(".q-detail", row);
    if (det.classList.contains("hidden")) renderQuestion(det, B.items[+row.dataset.i]);
    det.classList.toggle("hidden");
  }));
}
// After a change: the new counts and list, keeping the place in it
async function refreshQuestions() {
  const { info } = B, fresh = await api(benchUrl(info.key));
  if (B.info !== info) return;
  B.info = fresh;
  renderEdits();
  loadQuestions();
}

const overrideItem = (body) => api(benchUrl(B.info.key, "/override"), { method: "PUT", body });
const saveSpec = (spec) => api("/api/custom-benchmarks", { method: "PUT", body: spec });

function renderQuestion(det, it) {
  const { info } = B, original = copiedFrom(info), pre = (title, text, cls = "") => `<h4>${title}</h4><pre class="${cls}">${esc(text)}</pre>`;
  const button = (action, label, cls = "") => `<button class="btn small-btn ${cls}" data-a="${action}">${ICONS[{ editor: "edit", delete: "trash", exclude: label.startsWith("Include") ? "eye" : "hide" }[action] || action]}${label}</button>`;
  const buttons = isGenerated(info) ? "" : info.custom && !original ? button("editor", "Edit in the benchmark editor")
    : button("edit", "Edit") + (info.custom ? button("delete", "Delete question", "ghost danger")
      : button("exclude", it.excluded ? "Include in runs again" : "Exclude from runs", "ghost") + (it.edited ? button("undo", "Undo my edit", "ghost") : ""));
  det.innerHTML = `${questionPicture(it.picture && `/api/picture/${encodeURIComponent(original || info.key)}/${encodeURIComponent(it.id)}`)}${it.system ? pre("system", it.system) : ""}
    <h4>question sent to the model${it.context_tokens ? ` · ~${esc(it.context_tokens.toLocaleString())} tokens` : ""}</h4><div class="q-asked">${richText(it.prompt)}</div>
    ${it.tools?.length ? pre("tools offered", it.tools.join(", ")) : ""}
    ${pre("expected answer", typeof it.expected === "string" ? it.expected : JSON.stringify(it.expected, null, 2))}
    ${Object.keys(it.meta || {}).length ? `<details><summary class="small">grading details (meta)</summary><pre>${esc(JSON.stringify(it.meta, null, 2))}</pre></details>` : ""}
    <div class="row q-actions">${buttons}</div>`;
  const actions = {
    editor: () => openCustomEditor(info.spec, openBenchmark),
    edit: () => editQuestion(det, it),
    async exclude() { await overrideItem({ item_id: it.id, excluded: !it.excluded }); toast(it.excluded ? "Included again" : "Excluded from future runs"); refreshQuestions(); },
    async undo() { await overrideItem({ item_id: it.id, reset: true }); toast("Edit undone"); refreshQuestions(); },
    async delete() {
      if (!confirm("Delete this question?")) return;
      await saveSpec({ ...info.spec, items: info.spec.items.filter((x) => x.id !== it.id) });
      toast("Question deleted"); refreshQuestions();
    },
  };
  $$("[data-a]", det).forEach((b) => (b.onclick = actions[b.dataset.a]));
}

function editQuestion(det, it) {
  const { info } = B;
  det.innerHTML = `<label class="field">Question sent to the model<textarea id="qe-prompt" rows="10">${esc(it.prompt)}</textarea></label>
    <label class="field">Expected answer ${it.expected_editable ? '<span class="muted">(JSON - keep the same shape as before, e.g. "B", ["Paris", "Paris, France"] or a number)</span>' : '<span class="muted">(not editable for this benchmark: checked by its tests)</span>'}
      <textarea id="qe-exp" rows="4" class="mono" ${it.expected_editable ? "" : "disabled"}>${esc(JSON.stringify(it.expected, null, 2))}</textarea></label>
    <div class="row"><button class="btn primary" id="qe-save">${ICONS.check}Save</button><button class="btn" id="qe-cancel">${ICONS.cross}Cancel</button><span class="error" id="qe-err"></span></div>`;
  $("#qe-cancel").onclick = () => renderQuestion(det, it);
  $("#qe-save").onclick = async () => {
    const changes = { prompt: $("#qe-prompt").value };
    if (it.expected_editable) {
      try { changes.expected = JSON.parse($("#qe-exp").value); }
      catch { $("#qe-err").textContent = "The expected answer isn't valid JSON (text needs \"quotes\")."; return; }
    }
    if (info.custom) { // a copy: change the question itself
      const raw = info.spec.items.find((x) => x.id === it.id), asked = raw.messages.findLast((m) => m.role === "user");
      if (asked) asked.content = changes.prompt;
      if (it.expected_editable) raw.expected = changes.expected;
      await saveSpec(info.spec);
    } else await overrideItem({ item_id: it.id, ...changes });
    toast("Saved - future runs use your version");
    refreshQuestions();
  };
}

function openCopyDialog(info) {
  const generated = isGenerated(info);
  openDrawer(`<p><a href="#" id="cp-back">← ${esc(info.name)}</a></p><h1>Make an editable copy</h1>
    <p class="muted">Saves ${generated ? "a batch of generated questions" : "these questions"} as your own benchmark. It's graded exactly like “${esc(info.name)}”, and you can
      edit or delete any question. The original stays as it is.</p>
    <div class="form">
      <label class="field">Name<input id="cp-name" value="${esc(info.name)} (my copy)"></label>
      <label class="field">How many questions<input id="cp-n" type="number" min="1" placeholder="${generated ? "" : "all"}" value="${generated ? 20 : ""}"></label>
      ${generated ? `<label class="field">Seed<input id="cp-seed" type="number" value="${DEFAULT_SEED}"></label>
        <label class="field">Profile <span class="muted">(sets things like document sizes)</span><select id="cp-prof">${profileOptions("medium")}</select></label>` : ""}
    </div>
    <div class="row"><button class="btn primary" id="cp-go">${ICONS.copy}Create copy</button><span class="error" id="cp-err"></span></div>`);
  $("#cp-back").onclick = (e) => { e.preventDefault(); openBenchmark(info.key); };
  $("#cp-go").onclick = async () => {
    $("#cp-go").disabled = true;
    try {
      const r = await api(benchUrl(info.key, "/copy"), { method: "POST", body: { name: $("#cp-name").value, n: $("#cp-n").value || null,
        seed: +($("#cp-seed")?.value ?? DEFAULT_SEED), profile: $("#cp-prof")?.value ?? "medium" } });
      await reloadConfig();
      toast(`Created “${r.name}”`);
      openBenchmark(r.key);
      refreshPage("about", "settings");
    } catch (e) { $("#cp-err").textContent = e.message; $("#cp-go").disabled = false; }
  };
}
