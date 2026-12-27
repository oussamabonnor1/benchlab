// The editor for your own benchmarks: name, grading, and a list of questions with their answers.
import { $, $$, api, CFG, esc, plural, reloadConfig } from "./core.js";
import { closeDrawer, ICONS, openDrawer, options, toast } from "./ui.js";
import { refreshPage } from "./nav.js";

const LETTERS = "ABCDEFGHIJ"; // options of a multiple-choice question
let spec = null; // the benchmark being edited (a copy: nothing is kept until it's saved)

// How each kind of grading writes its answers. blank: a new question; read: the fields of one question -> the question
const GRADERS = {
  choice: {
    blank: { question: "", choices: ["", ""], answer: "A" },
    fields: (it, i) => `<div class="ce-choices">${(it.choices || []).map((c, j) => `<label class="ce-choice"><input type="radio" name="ce-right-${i}" data-right="${j}" ${it.answer === LETTERS[j] ? "checked" : ""} title="Correct option">
      <b>${LETTERS[j]}</b><input data-choice value="${esc(c)}" placeholder="Option"></label>`).join("")}
      <button class="btn small-btn ghost" data-addchoice>${ICONS.plus}Option</button><span class="muted small">Tick the correct option.</span></div>`,
    read: (el) => ({ choices: $$("[data-choice]", el).map((c) => c.value), answer: LETTERS[+($("[data-right]:checked", el)?.dataset.right ?? 0)] }),
    // the first pasted option is the correct one; shuffle them so it isn't always A
    paste(rest) {
      const choices = rest.map((text) => ({ text, at: Math.random() })).sort((a, b) => a.at - b.at).map((x) => x.text);
      return { choices, answer: LETTERS[choices.indexOf(rest[0])] };
    },
  },
  python: {
    blank: { question: "", tests: "" },
    fields: (it) => `<textarea data-tests rows="4" class="mono" placeholder="assert slugify('Hello World') == 'hello-world'">${esc(it.tests)}</textarea>`,
    read: (el) => ({ tests: $("[data-tests]", el).value }),
    paste: (rest) => ({ tests: rest.join("\n") }),
  },
  number: {
    blank: { question: "", answer: "" },
    fields: (it) => `<input data-answer value="${esc(it.answer)}" placeholder="Expected number, e.g. 42 or 3.5">`,
    read: (el) => ({ answer: $("[data-answer]", el).value.trim() }),
    paste: (rest) => ({ answer: rest[0] || "" }),
  },
};
const TEXT = { // short answer, contains, pattern: one accepted answer per line
  blank: { question: "", answer: [""] },
  fields: (it) => { const list = answerList(it); return `<textarea data-answer rows="${Math.min(4, Math.max(1, list.length))}" title="One accepted answer per line" placeholder="${spec.grader === "regex" ? "Pattern(s), one per line, e.g. ^\\d{4}$" : "Accepted answer(s), one per line"}">${esc(list.join("\n"))}</textarea>`; },
  read: (el) => ({ answer: $("[data-answer]", el).value.split("\n").map((x) => x.trim()).filter(Boolean) }),
  paste: (rest) => ({ answer: rest.length ? rest : [""] }),
};
const grader = () => GRADERS[spec.grader] || TEXT;
const rightChoice = (it) => it.choices?.[LETTERS.indexOf(it.answer)] || "";
const answerList = (it) => (Array.isArray(it.answer) ? it.answer : [String(it.answer ?? "")]);

// Keep what was typed when the grading type changes
function convertAnswers(from, to) {
  for (const it of spec.items) {
    const list = from === "choice" ? [rightChoice(it)] : answerList(it);
    if (to === "number") it.answer = list[0] ?? "";
    else if (to === "choice") { it.choices = it.choices?.length ? it.choices : [list[0] || "", ""]; it.answer = "A"; }
    else it.answer = list;
    if (to === "python") it.tests ||= "";
  }
}
const hasQuestion = (it) => !!(it.question || "").trim();

// edited: the benchmark to change, or null for a new one. open(key): shows a benchmark's page.
export function openCustomEditor(edited, open) {
  spec = edited ? structuredClone(edited) : { name: "", category: "knowledge", description: "", grader: "alias", items: [{ id: "q1", question: "", answer: [""] }], shuffle: true };
  const copied = spec.grader?.startsWith("bench:"); // graded by a built-in benchmark; its questions are edited on its own page
  const back = edited ? () => open(edited.key) : closeDrawer;
  openDrawer(`${edited ? `<p><a href="#" id="ce-back">← ${esc(edited.name)}</a></p>` : ""}<h1>${edited ? "Edit benchmark" : "New benchmark"}</h1>
    <p class="muted">${copied ? "This is a copy of a built-in benchmark, graded like the original. Edit its questions from its Questions tab."
      : "Write questions and the answers you expect. Bench Lab grades them automatically, with no AI judge involved."}</p>
    <div class="form">
      <label class="field">Name<input id="ce-name" value="${esc(spec.name)}" placeholder="e.g. Company facts"></label>
      <label class="field">Category<select id="ce-cat">${options(Object.entries(CFG.categories), spec.category)}</select></label>
      <label class="field wide">Description<textarea id="ce-desc" rows="2" placeholder="What does it test?">${esc(spec.description)}</textarea></label>
      ${copied ? "" : `<label class="field">Grading<select id="ce-grader">${options(Object.entries(CFG.graders).map(([k, v]) => [k, v.split(":")[0]]), spec.grader)}</select><span class="muted small" id="ce-ghint"></span></label>
      <label class="field">Answer length limit (tokens)<input id="ce-max" type="number" min="16" value="${esc(spec.max_tokens || (spec.grader === "python" ? 1536 : 512))}"></label>`}
    </div>
    ${copied ? "" : `<details class="adv"><summary>Advanced: instruction, system prompt, order</summary><div class="form">
      <label class="field wide">Instruction added after every question <span class="muted">(blank = the default for this grading type)</span><textarea id="ce-instr" rows="2">${esc(spec.instruction)}</textarea></label>
      <label class="field wide">System prompt <span class="muted">(optional)</span><textarea id="ce-sys" rows="2">${esc(spec.system)}</textarea></label>
      <label class="check"><input type="checkbox" id="ce-shuffle" ${spec.shuffle !== false ? "checked" : ""}> Shuffle question order per seed (so a smaller profile count samples different questions)</label></div></details>
    <div class="card-head"><h3>Questions <span class="muted small" id="ce-count"></span></h3>
      <div class="row"><button class="btn small-btn" id="ce-paste">${ICONS.paste}Paste many…</button><button class="btn small-btn" id="ce-add">${ICONS.plus}Add question</button></div></div>
    <div id="ce-paste-box" class="hidden card inset"><p class="small muted">One question per line: <code>question | answer | another accepted answer</code>. For multiple choice:
      <code>question | correct option | other option | other option</code> (options are shuffled).</p>
      <textarea id="ce-paste-text" rows="6" class="mono"></textarea><div class="row"><button class="btn" id="ce-paste-go">${ICONS.plus}Add these</button></div></div>
    <div id="ce-items"></div>`}
    <div class="row end sticky-actions"><span class="error" id="ce-err"></span><button class="btn" id="ce-cancel">${ICONS.cross}Cancel</button><button class="btn primary" id="ce-save">${ICONS.check}Save benchmark</button></div>`);
  if (edited) $("#ce-back").onclick = (e) => { e.preventDefault(); back(); };
  $("#ce-cancel").onclick = back;
  if (!copied) wireQuestions();
  $("#ce-save").onclick = async () => {
    Object.assign(spec, { name: $("#ce-name").value.trim(), category: $("#ce-cat").value, description: $("#ce-desc").value.trim() });
    if (!copied) {
      readItems();
      if (spec.grader === "choice") for (const { choices } of spec.items) while (choices.length > 2 && !choices.at(-1).trim()) choices.pop();
      Object.assign(spec, { max_tokens: +$("#ce-max").value || undefined, instruction: $("#ce-instr").value.trim() || undefined,
        system: $("#ce-sys").value.trim() || undefined, shuffle: $("#ce-shuffle").checked, items: spec.items.filter(hasQuestion) });
    }
    const problem = findProblem(copied);
    $("#ce-err").textContent = problem;
    if (problem) return;
    try {
      const r = await api("/api/custom-benchmarks", { method: "PUT", body: spec });
      await reloadConfig();
      toast("Benchmark saved");
      open(r.key);
      refreshPage("about", "settings");
    } catch (e) { $("#ce-err").textContent = e.message; }
  };
}
function findProblem(copied) {
  const { items } = spec;
  if (!spec.name) return "Give it a name.";
  if (!items.length) return "Add at least one question.";
  if (copied) return "";
  if (spec.grader === "python") return items.every((it) => (it.tests || "").trim()) ? "" : "Every question needs test code.";
  if (!items.every((it) => (spec.grader === "choice" ? [rightChoice(it)] : answerList(it)).some((a) => String(a).trim()))) return "Every question needs an answer.";
  if (spec.grader === "choice" && items.some((it) => it.choices.length < 2 || it.choices.some((c) => !c.trim()))) return "Multiple-choice questions need at least two options, all filled in.";
  return "";
}

// ---------- questions ----------
function wireQuestions() {
  $("#ce-grader").onchange = (e) => {
    readItems();
    const from = spec.grader;
    spec.grader = e.target.value;
    convertAnswers(from, spec.grader);
    renderItems();
  };
  $("#ce-add").onclick = () => { changeItems((items) => items.push(structuredClone(grader().blank))); $("#ce-items .ce-item:last-child textarea").focus(); };
  $("#ce-paste").onclick = () => $("#ce-paste-box").classList.toggle("hidden");
  $("#ce-paste-go").onclick = () => {
    const rows = $("#ce-paste-text").value.split("\n").map((l) => l.split("|").map((x) => x.trim())).filter(([q]) => q);
    changeItems((items) => {
      items.push(...rows.map(([question, ...rest]) => ({ question, ...grader().paste(rest) })));
      if (rows.length) spec.items = items.filter(hasQuestion); // drops the empty one a new benchmark starts with
    });
    $("#ce-paste-text").value = "";
    $("#ce-paste-box").classList.add("hidden");
    toast(`Added ${plural(rows.length, "question")}`);
  };
  renderItems();
}
// What's typed is read back first, since drawing the list again replaces the fields
function changeItems(change) { readItems(); change(spec.items); renderItems(); }
function readItems() {
  $$("#ce-items .ce-item").forEach((el, i) => Object.assign(spec.items[i], { question: $("[data-question]", el).value }, grader().read(el)));
}
function renderItems() {
  $("#ce-ghint").textContent = CFG.graders[spec.grader];
  $("#ce-count").textContent = plural(spec.items.length, "question");
  $("#ce-items").innerHTML = spec.items.map((it, i) => `<div class="ce-item">
    <div class="ce-num">${i + 1}</div>
    <div class="ce-fields">
      <textarea data-question rows="2" placeholder="${spec.grader === "python" ? "Describe the function to write, e.g. Write slugify(s) that…" : "Question"}">${esc(it.question)}</textarea>
      ${grader().fields(it, i)}
    </div>
    <button class="btn icon-btn ghost danger" data-rm title="Remove this question" aria-label="Remove this question">${ICONS.trash}</button></div>`).join("");
  $$("#ce-items .ce-item").forEach((el, i) => {
    $("[data-rm]", el).onclick = () => changeItems((items) => { items.splice(i, 1); if (!items.length) items.push(structuredClone(grader().blank)); });
    const add = $("[data-addchoice]", el);
    if (add) add.onclick = () => changeItems((items) => { if (items[i].choices.length < LETTERS.length) items[i].choices.push(""); });
  });
}
