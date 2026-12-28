// The Settings page: servers, profiles, thinking caps, colours, your benchmarks, this computer, languages, appearance, files.
import { $, $$, api, backendUrl, CFG, effLabel, effLevels, esc, oneLine, plural, profileLabel, profileTime, profileTotal, readStore, reloadConfig } from "./core.js";
import { closeDrawer, effMark, icon, ICONS, inputSaved, openDrawer, options, profileMark, questionInputs, tip, toast } from "./ui.js";
import { serverLogo } from "./logos.js";
import { newBenchmark, openBenchmark, unreadable } from "./benchmarks.js";

export async function loadSettings() {
  await reloadConfig();
  $("#srv-add").onclick = () => openServerForm(null);
  $("#prof-add").onclick = () => openProfileForm(null, "medium");
  $("#set-bm-new").onclick = newBenchmark;
  renderServers(); renderProfiles(); renderEffortCaps(); renderLimits(); renderGraph(); renderMyBenchmarks(); renderHardware(); renderLook(); renderPaths();
  loadLanguages();
  markSection();
}

// Cards that only show once there is something in them, along with their link at the top of the page
function showCard(id, on) { $$(`#${id}, [data-jump="${id}"]`).forEach((el) => el.classList.toggle("hidden", !on)); }

// ---------- servers ----------
const onThisComputer = (port) => `http://${CFG.model_host}:${port}`;      // another name in Docker
const PRESETS = [
  { label: "Unsloth Studio", name: "unsloth", kind: "unsloth", port: "8888" },
  { label: "Ollama", name: "ollama", kind: "ollama", port: "11434" },
  { label: "LM Studio", name: "lmstudio", kind: "openai", port: "1234" },
  { label: "llama.cpp server", name: "llamacpp", kind: "openai", port: "8080" },
  { label: "vLLM", name: "vllm", kind: "openai", port: "8000" },
  { label: "Other (OpenAI-compatible)", name: "", kind: "openai", port: "" },
];
const KINDS = { unsloth: "Unsloth Studio", ollama: "Ollama", openai: "OpenAI-compatible" };
const KIND_HINTS = {
  unsloth: "Needs an API key with <b>Full</b> access (Studio → Settings → API keys) so Bench Lab can load models.",
  ollama: "No key needed. Models are loaded and unloaded automatically.",
  openai: "LM Studio: start the server in its Developer tab (default port 1234). It loads models on first use (JIT loading), so turn that on. llama.cpp / vLLM serve the model they were started with.",
};
const serverStatus = (name) => api(backendUrl(name, "/status")).catch((e) => ({ ok: false, error: e.message }));

function renderServers() {
  $("#srv-list").innerHTML = CFG.backends.length ? `<table class="srv"><thead><tr><th>Name</th><th>Type</th><th>Address</th><th>API key</th><th>Status</th><th></th></tr></thead><tbody>
    ${CFG.backends.map((b) => `<tr><td>${serverLogo(b)}<b>${esc(b.name)}</b>${b.enabled ? "" : ' <span class="badge">hidden from New run</span>'}</td><td>${esc(KINDS[b.kind] || b.kind)}</td>
      <td><code>${esc(b.base_url)}</code></td><td>${b.has_key ? "saved" : '<span class="muted">none</span>'}</td>
      <td class="srv-status" data-s="${esc(b.name)}"><span class="spinner sm"></span></td>
      <td class="actions"><button class="btn small-btn" data-edit="${esc(b.name)}">${ICONS.edit}Edit</button><button class="btn small-btn ghost danger" data-del="${esc(b.name)}">${ICONS.trash}Remove</button></td></tr>`).join("")}</tbody></table>`
    : '<p class="muted">No servers yet. Add the app that runs your models to get started.</p>';
  $$("#srv-list [data-edit]").forEach((b) => (b.onclick = () => openServerForm(CFG.backends.find((x) => x.name === b.dataset.edit))));
  $$("#srv-list [data-del]").forEach((b) => (b.onclick = async () => {
    if (!confirm(`Remove the server "${b.dataset.del}"? Its past results stay in Runs.`)) return;
    try { await api(backendUrl(b.dataset.del), { method: "DELETE" }); toast("Server removed"); loadSettings(); } catch (e) { toast(e.message, "bad"); }
  }));
  $$("#srv-list .srv-status").forEach(async (td) => {
    const st = await serverStatus(td.dataset.s);
    td.innerHTML = st.ok ? `<span class="status done">● connected</span> <span class="muted small">${plural(st.models.length, "model")}</span>`
      : `<span class="status failed" title="${esc(st.error)}">● ${esc(oneLine(st.error, 50))}</span>`;
  });
}

// server: the one to edit, or null for a new one
function openServerForm(server) {
  const b = server || { name: "", kind: "openai", base_url: onThisComputer(1234), enabled: true, has_key: false };
  openDrawer(`<h1>${server ? `Edit “${esc(b.name)}”` : "Add a server"}</h1>
    ${server ? "" : `<div class="presets"><p class="muted">Pick what you're running; you can change the details below.</p><div class="chips">${PRESETS.map((p, i) => `<button class="chip" data-p="${i}">${serverLogo(p)}${esc(p.label)}</button>`).join("")}</div></div>`}
    <div class="form">
      <label class="field">Name <span class="muted">(how it appears in New run)</span><input id="sv-name" value="${esc(b.name)}" ${server ? "disabled" : ""} placeholder="e.g. lmstudio"></label>
      <label class="field">Type<select id="sv-kind">${options(Object.entries(KINDS), b.kind)}</select></label>
      <label class="field wide">Address<input id="sv-url" value="${esc(b.base_url)}" placeholder="http://127.0.0.1:1234"></label>
      <label class="field wide">API key <span class="muted">${b.has_key ? "(saved - leave blank to keep it)" : "(only if the server asks for one)"}</span>
        <input id="sv-key" type="password" autocomplete="off" placeholder="${b.has_key ? "••••••••" : ""}"></label>
      ${b.has_key ? '<label class="check"><input type="checkbox" id="sv-clear"> Remove the saved key</label>' : ""}
      <label class="check"><input type="checkbox" id="sv-enabled" ${b.enabled ? "checked" : ""}> Show in New run</label>
      <details class="wide" ${Object.keys(b.hardware || {}).length ? "open" : ""}><summary>The computer it runs on</summary>
        <p class="small muted">Shown next to its results. Leave this empty for this computer; fill it in for another one, as Bench Lab can't look inside. Several graphics cards: “2 × RTX 4090”, with their memory added up.</p>
        <div class="form" id="sv-hw">${hardwareFields(b.hardware, b.here ? CFG.hardware.current : {}, "not known")}</div></details>
      <label class="field" id="sv-timeout-f">Give up loading a model after (seconds)<input id="sv-timeout" type="number" min="30" value="${esc(b.load_timeout || 600)}"></label>
    </div>
    <p class="small muted" id="sv-hint"></p>
    <div class="row"><button class="btn primary" id="sv-save">${ICONS.check}${server ? "Save and test" : "Add and test"}</button><button class="btn" id="sv-cancel">${ICONS.cross}Cancel</button><span id="sv-result" class="small"></span></div>`);
  const kindChanged = () => {
    const kind = $("#sv-kind").value;
    $("#sv-timeout-f").classList.toggle("hidden", kind !== "unsloth");
    $("#sv-hint").innerHTML = KIND_HINTS[kind];
  };
  $("#sv-kind").onchange = kindChanged;
  kindChanged();
  let added = !!server;
  const nameTaken = (name) => !added && CFG.backends.some((x) => x.name === name);
  $$(".presets .chip").forEach((c) => (c.onclick = () => {
    const p = PRESETS[+c.dataset.p];
    $$(".presets .chip").forEach((x) => x.classList.toggle("active", x === c));
    if (p.name && !nameTaken(p.name)) $("#sv-name").value = p.name;
    $("#sv-kind").value = p.kind; $("#sv-url").value = onThisComputer(p.port);
    kindChanged();
    $("#sv-url").focus();
  }));
  $("#sv-cancel").onclick = closeDrawer;
  $("#sv-save").onclick = async (e) => {
    const name = $("#sv-name").value.trim().replace(/\s+/g, "-"), res = $("#sv-result"), button = e.currentTarget;
    if (nameTaken(name)) { res.innerHTML = '<span class="bad">That name is taken.</span>'; return; }
    let saved;
    button.disabled = true;
    try {
      saved = await api(backendUrl(name), { method: "PUT", body: { kind: $("#sv-kind").value, base_url: $("#sv-url").value,
        api_key: $("#sv-key").value, clear_key: $("#sv-clear")?.checked, enabled: $("#sv-enabled").checked, load_timeout: +$("#sv-timeout").value, hardware: readHardware("#sv-hw") } });
    } catch (e) { res.innerHTML = `<span class="bad">${esc(e.message)}</span>`; button.disabled = false; return; }
    inputSaved();
    added = $("#sv-name").disabled = true;
    $(".presets")?.remove();
    res.innerHTML = '<span class="spinner sm"></span> Testing the connection…';
    await reloadConfig();
    renderServers();
    const st = await serverStatus(name);
    if (!button.isConnected) return;        // closed meanwhile
    if (st.ok) { closeDrawer(); toast(`${name} is connected · ${plural(st.models.length, "model")}`); return; }
    // Saved, but it doesn't work yet: stay here to put it right
    res.innerHTML = `<span class="status failed">● Saved, but not connected: ${esc(st.error)}</span>`;
    if (saved.key_removed) res.innerHTML += "<br>The address changed, so the saved API key was removed. Enter it again if this server needs one.";
    button.disabled = false;
    button.innerHTML = `${ICONS.rerun}Try again`;
    $("#sv-cancel").innerHTML = `${ICONS.cross}Close`;
  };
}

// ---------- profiles ----------
const profileUrl = (key) => `/api/profiles/${encodeURIComponent(key)}`;
const duration = (p) => { const t = profileTime(p); return t ? `<span><b>${t.time}</b> ${t.unit}</span>` : ""; };
function renderProfiles() {
  $("#prof-list").innerHTML = Object.entries(CFG.profiles).map(([k, p]) => `<div class="prof-card">
    <div class="prof-top" ${tip(`${p.summary}\nLong documents of ${p.needle_sizes.map((x) => x / 1000 + "k").join(", ")} tokens.`)}>${profileMark(k)}<div><b>${esc(p.label)}</b>${p.builtin && !p.modified ? "" : ` <span class="badge">${p.builtin ? "edited" : "yours"}</span>`}
      <div class="prof-nums"><span><b>${profileTotal(p).toLocaleString()}</b> questions</span>${duration(p)}</div></div></div>
    <div class="row"><button class="btn small-btn" data-edit="${esc(k)}">${ICONS.edit}Edit</button><button class="btn small-btn ghost" data-dup="${esc(k)}">${ICONS.copy}Duplicate</button>
      ${!p.builtin ? `<button class="btn small-btn ghost danger" data-del="${esc(k)}">${ICONS.trash}Delete</button>` : p.modified ? `<button class="btn small-btn ghost" data-del="${esc(k)}">${ICONS.undo}Reset to default</button>` : ""}</div></div>`).join("");
  $$("#prof-list [data-edit]").forEach((b) => (b.onclick = () => openProfileForm(b.dataset.edit)));
  $$("#prof-list [data-dup]").forEach((b) => (b.onclick = () => openProfileForm(null, b.dataset.dup)));
  $$("#prof-list [data-del]").forEach((b) => (b.onclick = async () => {
    const p = CFG.profiles[b.dataset.del];
    if (!confirm(p.builtin ? `Reset "${p.label}" to its default settings?` : `Delete the profile "${p.label}"?`)) return;
    await api(profileUrl(b.dataset.del), { method: "DELETE" });
    toast(p.builtin ? "Profile reset" : "Profile deleted");
    loadSettings();
  }));
}
// An id the server accepts, from the profile's name, that isn't used yet
function newProfileKey(label) {
  const base = label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 28) || "profile";
  let key = base;
  for (let i = 2; CFG.profiles[key]; i++) key = `${base}_${i}`;
  return key;
}
// key: the profile to edit; or null to make a new one starting from fromKey
function openProfileForm(key, fromKey) {
  const src = CFG.profiles[key || fromKey];
  openDrawer(`<h1>${key ? `Edit “${esc(src.label)}”` : "New profile"}</h1>
    <p class="muted">${!key ? `Starting from “${esc(src.label)}”.` : src.builtin ? "This is a built-in profile: your changes can be undone with “Reset to default”." : ""}</p>
    <div class="form">
      <label class="field">Name<input id="pf-label" value="${esc(src.label)}${key ? "" : " (copy)"}"></label>
      <label class="field wide">Description<textarea id="pf-sum" rows="2">${esc(src.summary)}</textarea></label>
      <label class="field wide">Long-context document sizes <span class="muted">(tokens, comma-separated; used by “RULER”)</span><input id="pf-sizes" value="${esc(src.needle_sizes.join(", "))}"></label>
    </div>
    <div class="card-head"><h3>Questions per benchmark <span class="muted small" id="pf-total"></span></h3>
      <div class="row"><span class="muted small">Scale all:</span><button class="btn small-btn" data-scale="0.5">½×</button><button class="btn small-btn" data-scale="2">2×</button></div></div>
    ${questionInputs((b) => src.counts[b.key])}
    <div class="row end sticky-actions"><span class="error" id="pf-err"></span><button class="btn" id="pf-cancel">${ICONS.cross}Cancel</button><button class="btn primary" id="pf-save">${ICONS.check}Save profile</button></div>`);
  const inputs = $$("[data-c]");
  const readCounts = () => {
    const counts = Object.fromEntries(inputs.map((i) => [i.dataset.c, i.value === "" ? null : +i.value]));
    $("#pf-total").textContent = `${profileTotal({ counts }).toLocaleString()} per model`;
    return counts;
  };
  inputs.forEach((i) => (i.oninput = readCounts));
  readCounts();
  $$("[data-scale]").forEach((b) => (b.onclick = () => {
    for (const i of inputs) if (+i.value > 0) i.value = Math.max(1, Math.round(+i.value * +b.dataset.scale));
    readCounts();
  }));
  $("#pf-cancel").onclick = closeDrawer;
  $("#pf-save").onclick = async () => {
    const label = $("#pf-label").value.trim(), sizes = $("#pf-sizes").value.split(/[,\s]+/).filter(Boolean).map(Number);
    const err = $("#pf-err");
    err.textContent = !label ? "Give it a name." : sizes.some((x) => !(x >= 500)) ? "Document sizes must be numbers of at least 500 tokens." : "";
    if (err.textContent) return;
    try {
      await api(profileUrl(key || newProfileKey(label)), { method: "PUT", body: { label, summary: $("#pf-sum").value, needle_sizes: sizes, counts: readCounts(),
        thinking_budget: src.thinking_budget, web_max: src.web_max } });
      toast("Profile saved"); closeDrawer(); loadSettings();
    } catch (e) { err.textContent = e.message; }
  };
}

// ---------- thinking ----------
function renderEffortCaps() {
  const { budgets, defaults } = CFG.effort;
  $("#eff-caps").innerHTML = effLevels().filter((k) => k !== "off").map((k) => `<label class="eff-cap"><span class="eff-cap-h">${effMark(k)}${esc(effLabel(k))}</span>
    <input type="number" min="256" step="256" data-k="${esc(k)}" value="${budgets[k]}"><span class="muted small">tokens${defaults[k] !== budgets[k] ? ` · default ${defaults[k].toLocaleString()}` : ""}</span></label>`).join("");
  const save = async (caps, done) => {
    try { await api("/api/effort", { method: "PUT", body: caps }); await reloadConfig(); renderEffortCaps(); $("#eff-msg").textContent = "Saved."; toast(done); }
    catch (e) { $("#eff-msg").textContent = e.message; }
  };
  $("#eff-save").onclick = () => save(Object.fromEntries($$("#eff-caps input").map((x) => [x.dataset.k, +x.value])), "Thinking caps saved");
  $("#eff-reset").onclick = () => save(defaults, "Thinking caps reset");
}
// ---------- colours: what counts as good ----------
// The four table colours: [name in look.js, class in heat.css, label]. Kept in this browser, separately for the light and dark theme.
const HEATS = [["best", "heat-light", "Best"], ["good", "heat-dark", "Good"], ["amber", "heat-amber", "Fair"], ["red", "heat-red", "Weak"]], HEAT = "benchlab.heat";
const themeNow = () => document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
// A colour as it looks on the page, see-through or not, in the #rrggbb a colour picker wants
function solid(el) {
  const ctx = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d", { willReadFrequently: true });
  for (const x of [el.closest(".card"), el]) { ctx.fillStyle = getComputedStyle(x).backgroundColor; ctx.fillRect(0, 0, 1, 1); }
  return "#" + [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3).map((x) => x.toString(16).padStart(2, "0")).join("");
}
function showColours() {
  $$("#lim-form [data-heat]").forEach((x) => { if (x !== document.activeElement) x.value = solid(x.parentElement); });
  $("#heat-reset")?.classList.toggle("hidden", !Object.keys(readStore(HEAT)?.[themeNow()] || {}).length);
}
function wireColours() {
  const save = (mine) => { localStorage.setItem(HEAT, JSON.stringify({ ...readStore(HEAT), [themeNow()]: mine })); dispatchEvent(new Event("benchlab:look")); };
  $$("#lim-form [data-heat]").forEach((x) => (x.oninput = () => save({ ...readStore(HEAT)?.[themeNow()], [x.dataset.heat]: x.value })));
  $("#heat-reset").onclick = () => save({});
  showColours();
}
addEventListener("benchlab:look", showColours);
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", showColours);

function renderLimits(shown = CFG.limits) {
  const field = (path, value, more = "") => `<input type="number" step="any" min="0" data-l="${esc(path)}" value="${value}" ${more}>`;
  const row = (name, body, more = "") => `<b ${more}>${esc(name)}</b><div ${more}>${body}</div>`;
  const step = (color, words, input) => `<label class="lim heat-${color}">${words} ${input}</label>`;
  const steps = (key) => ["light", "dark", "amber"].map((c, i) => step(c, "from", field(`${key}.${i}`, shown[key][i]))).join("") + '<span class="lim heat-red">below</span>';
  const numbers = shown.energy_as === "numbers";
  const range = (path, [low, high], name) => `${field(`${path}.0`, low, `aria-label="${esc(name)}, from"`)} to ${field(`${path}.1`, high, `aria-label="${esc(name)}, to"`)}`;
  const each = (key, show) => Object.entries(shown[key]).map(([k, v]) => step("", esc(profileLabel(k)), show(`${key}.${k}`, v, k))).join("");
  const looks = row("Table", HEATS.map(([name, heat, label]) => `<label class="lim pick ${heat}" title="Pick a colour">${label}<input type="color" data-heat="${name}"></label>`).join("")
      + `<button type="button" class="btn small-btn hidden" id="heat-reset">${ICONS.undo}Reset colours</button>`)
    + row("Overall bars", [4, 3, 2, 1].map((n, i) => step("", `${n} from`, field(`bars.${i}`, shown.bars[i]))).join(""))
    + row("Scores", steps("scores")) + row("Speed (tok/s)", steps("speed"))
    + row("Energy", `<select id="lim-energy" aria-label="Show energy as"><option value="bolts">Bolts</option><option value="numbers" ${numbers ? "selected" : ""}>Numbers and colours</option></select>`)
    + row("One bolt (Wh)", each("bolt", (path, v) => field(path, v)), numbers ? "hidden" : "")
    + row("Expected (Wh)", each("energy", (path, v, k) => range(path, v, `Energy, ${profileLabel(k)}`)), numbers ? 'class="lim-pairs"' : "hidden");
  const durations = Object.entries(shown.time).map(([k, v]) => row(`Duration, ${profileLabel(k)}`, `<span class="lim heat-dark">${range(`time.${k}`, v, `Duration, ${profileLabel(k)}`)} minutes</span>`)).join("")
    + row("With thinking", Object.entries(shown.thinking).map(([k, x]) => step("", `${esc(effLabel(k))} ×`, field(`thinking.${k}`, x))).join(""))
    + row("More than expected", `${step("amber", "up to ×", field("slow", shown.slow))}<span class="lim heat-red">above</span>`);
  $("#lim-form").innerHTML = `<div class="lim-rows">${looks}</div><div class="lim-rows">${durations}</div>`;
  $("#lim-msg").textContent = "";
  wireColours();
  // The form as the server wants it: "time.light.0" goes to time -> light -> first
  const read = () => {
    const { defaults, usual_questions: _, ...now } = structuredClone(CFG.limits);
    for (const x of $$("#lim-form input[data-l]")) {
      const path = x.dataset.l.split("."), last = path.pop();
      path.reduce((o, k) => o[k], now)[last] = x.value === "" ? null : +x.value;
    }
    return { ...now, energy_as: $("#lim-energy").value };
  };
  const save = async (limits, done) => {
    try { await api("/api/limits", { method: "PUT", body: limits }); await reloadConfig(); renderLimits(); toast(done); }
    catch (e) { $("#lim-msg").textContent = e.message; }
  };
  $("#lim-energy").onchange = () => renderLimits(read());
  $("#lim-save").onclick = () => save(read(), "Saved");
  $("#lim-reset").onclick = () => { localStorage.removeItem(HEAT); dispatchEvent(new Event("benchlab:look")); save({ graph: CFG.limits.graph }, "Back to the defaults"); };
}
// ---------- the Quality vs speed graph: where good and fast begin ----------
function renderGraph() {
  const { graph, defaults } = CFG.limits;
  $("#graph-form").innerHTML = `<label class="lim">Good from a score of <input type="number" min="1" max="99" step="any" id="graph-score" value="${graph.score}"></label>
    <label class="lim">Fast from <input type="number" min="1" step="any" id="graph-speed" value="${graph.speed}"> tokens per second</label>`;
  $("#graph-msg").textContent = "";
  $("#graph-reset").disabled = Object.keys(defaults.graph).every((k) => graph[k] === defaults.graph[k]);
  const save = async (next, done) => {
    const { defaults: _, usual_questions: __, ...now } = CFG.limits;
    try { await api("/api/limits", { method: "PUT", body: { ...now, graph: next } }); await reloadConfig(); renderGraph(); toast(done); }
    catch (e) { $("#graph-msg").textContent = e.message; }
  };
  const value = (id) => ($(id).value === "" ? null : +$(id).value);
  $("#graph-save").onclick = () => save({ score: value("#graph-score"), speed: value("#graph-speed") }, "Saved");
  $("#graph-reset").onclick = () => save(defaults.graph, "Back to the defaults");
}
function renderMyBenchmarks() {
  const mine = CFG.benchmarks.filter((b) => b.source === "custom");
  $("#set-bm-list").innerHTML = unreadable() + (mine.map((b) => `<div class="bm-row" data-k="${esc(b.key)}"><div><b><button class="plain">${esc(b.name)}</button></b> <span class="muted small">${b.max_items} questions · ${esc(CFG.categories[b.category])}</span>
    <div class="small muted">${esc(b.reference)}</div></div><span class="chev">›</span></div>`).join("") || '<p class="muted small">None yet.</p>');
  $$("#set-bm-list .bm-row").forEach((r) => (r.onclick = () => openBenchmark(r.dataset.k)));
}

// ---------- this computer ----------
const HARDWARE = [["gpu", "Graphics card"], ["gpu_memory_gb", "Graphics memory (GB)"], ["cpu", "Processor"], ["ram_gb", "Memory (GB)"], ["os", "System"], ["label", "Name for this computer"]];
const isNumber = (k) => k.endsWith("_gb");
const hardwareFields = (values = {}, known = {}, unknown = "not detected") => HARDWARE.map(([k, label]) => `<label class="field">${label}<input data-k="${k}" ${isNumber(k) ? 'type="number" min="0" step="any"' : ""} value="${esc(values[k])}" placeholder="${esc(known[k] ?? (k === "label" ? "optional" : unknown))}"></label>`).join("");
const readHardware = (form) => Object.fromEntries($$(`${form} input`).map((i) => [i.dataset.k, isNumber(i.dataset.k) && i.value ? +i.value : i.value.trim()]));
function renderHardware() {
  showCard("set-hardware", !!CFG.hardware);
  if (!CFG.hardware) return;
  const { detected = {}, custom = {} } = CFG.hardware;
  $("#hw-form").innerHTML = hardwareFields(custom, detected);
  $("#hw-save").onclick = async () => {
    try { CFG.hardware = (await api("/api/hardware", { method: "PUT", body: readHardware("#hw-form") })).hardware; renderHardware(); toast("Computer saved"); }
    catch (e) { toast(e.message, "bad"); }
  };
}

// ---------- languages ----------
const LANGUAGE_STATES = { installed: ["done", "installed"], downloaded: ["done", "downloaded"], missing: ["", "downloads when needed"] };
// Looking for them can take a second or two, so the card appears once the answer is in
async function loadLanguages() {
  const list = await api("/api/languages").catch(() => []);
  showCard("set-languages", list.length > 0);
  $("#lang-list").innerHTML = `<table class="srv"><thead><tr><th>Name</th><th>Status</th><th>Version</th></tr></thead><tbody>${list.map((l) => {
    const [cls, text] = LANGUAGE_STATES[l.state] || ["", l.state];
    return `<tr><td><b>${esc(l.name)}</b></td><td><span class="status ${cls || "muted"}">${cls ? "●" : "○"} ${esc(text)}</span>${l.state === "missing" && l.download_mb ? ` <span class="muted small">· about ${esc(l.download_mb)} MB</span>` : ""}</td>
      <td class="muted">${esc(l.version) || "–"}</td></tr>`;
  }).join("")}</tbody></table>`;
}

// ---------- appearance ----------
const THEME = "benchlab.theme", ACCENT = "benchlab.accent", DEFAULT_ACCENT = "#2470dc"; // read by look.js
const SWATCHES = [["Blue", ""], ["Indigo", "#5b5bd6"], ["Violet", "#8e4ec6"], ["Pink", "#d6409f"], ["Red", "#e5484d"],
  ["Orange", "#ef5f00"], ["Amber", "#ffb224"], ["Green", "#2f9e5b"], ["Teal", "#12a594"], ["Graphite", "#5d6470"]];
function setLook(key, value) {
  if (value) localStorage.setItem(key, value); else localStorage.removeItem(key);
  dispatchEvent(new Event("benchlab:look"));
}
// The theme buttons in the header and here stay in step
export function syncTheme() {
  const theme = localStorage.getItem(THEME) || "system";
  $$("#theme-seg button, #hdr-theme button").forEach((b) => {
    const on = b.dataset.t === theme;
    b.classList.toggle("active", on);
    b.setAttribute("aria-checked", on);
    b.onclick = () => { setLook(THEME, b.dataset.t); syncTheme(); };
  });
}
function renderLook() {
  const accent = localStorage.getItem(ACCENT) || "", custom = accent && !SWATCHES.some(([, v]) => v === accent);
  $("#swatches").innerHTML = SWATCHES.map(([name, v]) => `<button class="swatch ${v === accent ? "active" : ""}" data-v="${v}" title="${name}" style="--sw:${v || DEFAULT_ACCENT}"></button>`).join("") +
    `<label class="swatch custom ${custom ? "active" : ""}" title="Pick any colour" style="--sw:${custom ? esc(accent) : "transparent"}"><input type="color" id="acc-pick" value="${esc(accent || DEFAULT_ACCENT)}"></label>`;
  $$("#swatches button").forEach((s) => (s.onclick = () => { setLook(ACCENT, s.dataset.v); renderLook(); }));
  $("#acc-pick").oninput = (e) => setLook(ACCENT, e.target.value);
  $("#acc-pick").onchange = renderLook;
}

// ---------- files ----------
const FILE_ICONS = [ // in the order of CFG.paths
  '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  '<path d="M4 20h4L19 9l-4-4L4 16v4z"/>',
  '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
  '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16"/>',
  '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.5"/><path d="M4.5 5.5v13c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5v-13M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5"/>',
];
function renderPaths() {
  $("#set-paths").innerHTML = Object.entries(CFG.paths).map(([k, path], i) => {
    const [title, detail] = k.replace(/\)$/, "").split(" (");
    return `<div class="file-row"><div class="fc-icon">${icon(FILE_ICONS[i])}</div><div><b>${esc(title)}</b>${detail ? `<div class="muted small">${esc(detail)}</div>` : ""}</div>
      <div class="fc-path"><code>${esc(path)}</code><button class="fc-copy" data-copy="${esc(path)}" title="Copy path">${ICONS.copy}Copy</button></div></div>`;
  }).join("");
  $$("#set-paths .fc-copy").forEach((btn) => (btn.onclick = async () => {
    try { await navigator.clipboard.writeText(btn.dataset.copy); btn.innerHTML = `${ICONS.check}Copied`; setTimeout(() => (btn.innerHTML = `${ICONS.copy}Copy`), 1400); }
    catch { toast("Couldn't copy - select the path instead"); }
  }));
}

// ---------- the bar at the top ----------
// Marks the section being read: the last one that has passed under the bar. Towards the end of the page that line
// moves down, as the last sections can't get to the top. One you clicked stays marked until you scroll by hand.
let clicked = null;
function markSection() {
  const bar = $("#set-nav"), links = $$("a:not(.hidden)", bar);
  if (!bar.offsetParent) return;
  const top = bar.getBoundingClientRect().bottom + 24, left = document.documentElement.scrollHeight - innerHeight - scrollY;
  const line = top + Math.max(0, innerHeight - top - left);
  const at = links.find((a) => a === clicked) || links.findLast((a) => $(`#${a.dataset.jump}`).getBoundingClientRect().top <= line) || links[0];
  links.forEach((a) => { a.classList.toggle("on", a === at); a.setAttribute("aria-current", a === at); });
}
addEventListener("scroll", markSection, { passive: true });
addEventListener("resize", markSection);
for (const byHand of ["wheel", "touchmove", "keydown", "mousedown"]) addEventListener(byHand, () => (clicked = null), { passive: true });
$("#set-nav").onclick = (e) => { clicked = e.target.closest("a"); markSection(); };
