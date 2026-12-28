// Shared basics: DOM helpers, escaping, the API client, formatting, and lookups in the server's config.
export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];

const ENTITIES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ENTITIES[c]);

export async function api(path, { method = "GET", body } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (method !== "GET") headers["X-Benchlab"] = "1"; // other websites can't send this, so they can't change anything here
  const r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  if (!r.ok) {
    const { detail } = await r.json().catch(() => ({}));
    throw new Error(typeof detail === "string" ? detail : detail ? JSON.stringify(detail) : r.statusText);
  }
  return (r.headers.get("content-type") || "").includes("json") ? r.json() : r.text();
}
// For requests where only the newest one counts. const turn = latest(); then in the handler: const current = turn(); await …; if (!current()) return;
export function latest() {
  let n = 0;
  return () => { const mine = ++n; return () => mine === n; };
}
export const backendUrl = (name, rest = "") => `/api/backends/${encodeURIComponent(name)}${rest}`;
export const benchUrl = (key, rest = "") => `/api/benchmarks/${encodeURIComponent(key)}${rest}`;
// Which answer: the query string /api/result, /api/results, /api/shot and /api/page share
export const answerQuery = ({ run_id, model, bench, item_id }) =>
  new URLSearchParams({ run_id, model, bench, ...(item_id != null && { item_id }) }).toString();

// ---------- formatting ----------
export const pct = (x) => (x == null ? "–" : Math.round(x * 100));
export const plural = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
export const oneLine = (s, n = 160) => { const t = String(s ?? "").replace(/\s+/g, " ").trim(); return t.length > n ? t.slice(0, n) + "…" : t; };
export const fmtDate = (t) => new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
// "yesterday 23:00", "today 23:00", "tomorrow 07:00", "Fri 23:00" in the coming week, or else the date
export function fmtSoon(t) {
  const d = new Date(t * 1000), midnight = (x) => new Date(x).setHours(0, 0, 0, 0), days = Math.round((midnight(d) - midnight(Date.now())) / 864e5);
  if (days > 6 || days < -1) return fmtDate(t);
  const day = ["yesterday", "today", "tomorrow"][days + 1] || d.toLocaleDateString(undefined, { weekday: "short" });
  return `${day} ${d.toLocaleTimeString(undefined, { timeStyle: "short" })}`;
}
export const fmtDay = (t) => { const s = fmtSoon(t); return s[0].toUpperCase() + s.slice(1); };     // the same, to start a line with
export const fmtTps = (x) => (x ? Math.round(x) + " tok/s" : "–");
// Something this browser remembers, or null
export const readStore = (key) => { try { return JSON.parse(localStorage.getItem(key)); } catch { return null; } };

// "9m 5s", "42 min", "7h 31m", "1d 12h", "54 days". core.py's duration() writes the same.
export function fmtDur(s) {
  if (s == null) return "–";
  s = Math.round(s);
  const two = (n, unit, small, smallUnit) => `${n}${unit}${small ? ` ${small}${smallUnit}` : ""}`;
  if (s < 60) return `${s}s`;
  if (s < 600) return `${Math.floor(s / 60)}m ${s % 60}s`;
  const minutes = Math.round(s / 60), hours = Math.round(s / 3600);
  if (minutes < 60) return `${minutes} min`;
  if (minutes < 1440) return two(Math.floor(minutes / 60), "h", minutes % 60, "m");
  return hours < 240 ? two(Math.floor(hours / 24), "d", hours % 24, "h") : `${Math.round(s / 86400).toLocaleString()} days`;
}

// ---------- shared data ----------
export let CFG = null; // what /api/config sent last
export const reloadConfig = async () => { CFG = await api("/api/config"); };
// How many questions a run asks one of its models. mosaic: the run's /mosaic; m: the model's entry in it
export const asksOf = (mosaic, m) => mosaic.benches.filter((b) => !(m.no_vision && b.vision) && !(m.no_tools && b.tools)).reduce((a, b) => a + b.n, 0);
export const S = { lb: [], notes: [] }; // leaderboard rows and what's known about each model's thinking
export async function loadResults() {
  [S.lb, S.notes] = await Promise.all([api("/api/leaderboard"), api("/api/model-notes").catch(() => [])]);
}

// ---------- names ----------
export const benchInfo = (k) => CFG.benchmarks.find((b) => b.key === k) || CFG.retired?.[k]; // retired = replaced since, still in old runs
export const benchName = (k) => benchInfo(k)?.name || k;
// How long it takes per model, from its summary: "Quick check (~15-30 min/model). ..."
export function profileTime(p) {
  const [, from, to, unit] = /~?([\d.]+)\s*-\s*([\d.]+)\s*(min|h)/.exec(p.summary || "") || [];
  return from ? { time: `${from}–${to}`, unit: unit === "h" ? "hours" : "minutes" } : null;
}
// [category, its name, its benchmarks], without the empty ones
export const benchGroups = () => Object.entries(CFG.categories).map(([c, name]) => [c, name, CFG.benchmarks.filter((b) => b.category === c)]).filter(([, , list]) => list.length);
export const profileLabel = (k) => CFG.profiles[k]?.label || k;
export const backendKind = (name) => CFG.backends.find((b) => b.name === name)?.kind;
const UC_SHORT = { writing: "Writing", facts: "Facts", coding: "Coding", numbers: "Math", automation: "Automation", reasoning: "Reasoning", documents: "Long docs", vision: "Vision", threed: "3D" };
export const ucShort = (k) => UC_SHORT[k] || CFG.use_cases[k]?.label || k;
// Unsloth ids are "org/Repo-GGUF[:QUANT]"; show "Repo QUANT". Ollama ids ("gemma4:e2b") are already short.
// Endless names are cut, but not their quant, which tells versions apart. Show the full id in a title.
export function shortName(model, backend, max = 40) {
  if (backendKind(backend) !== "unsloth" && !model.includes("/")) return oneLine(model, max);
  const [base, q] = /^[A-Za-z]:[/\\]/.test(model) ? [model] : model.split(":");
  const name = oneLine(base.split("/").pop().replace(/[-_.]gguf$/i, ""), max);
  return q ? `${name} ${q}` : name;
}

// A file's compression, without the size of its version: "Q4" for UD-Q4_K_XL, "IQ3" for IQ3_XXS. Others stay as they are (MXFP4).
export const shortQuant = (v) => (v || "").replace(/^.*?\b(I?Q\d+).*$/i, "$1");
// What it means, in a few words. The first that fits
const QUANTS = [
  [/^(?:BF|FP?)16$/i, () => "Not compressed: 16 bits for each of the model's numbers"],
  [/^(?:F|FP)32$/i, () => "Not compressed: 32 bits for each of the model's numbers"],
  [/^MXFP(\d+)/i, (n) => `About ${n} bits for each of the model's numbers, kept as small decimals. An open standard`],
  [/^NVFP(\d+)/i, (n) => `About ${n} bits for each of the model's numbers, kept as small decimals. NVIDIA's own type, made for its newer cards`],
  [/^FP?8$/i, () => "8 bits for each of the model's numbers, kept as small decimals"],
  [/\bIQ(\d+)/i, (n) => `About ${n} bits for each of the model's numbers, packed in a smarter way that holds up better when very small`],
  [/\bQ(\d+)/i, (n) => `About ${n} bits for each of the model's numbers`],
  [/^(?:INT)?(\d+)-?(?:bit)?$/i, (n) => `About ${n} bits for each of the model's numbers`],
  [/^([\d.]+)bpw$/i, (n) => `${n} bits for each of the model's numbers, on average`],
  [/^(?:AWQ|GPTQ)$/i, () => "Usually 4 bits for each of the model's numbers"],
  [/^(?:SQ-\d+|Gyro-[SM]|Ultra|Compact|Balanced)$/, () => "Strata's own mix of several types"],
];
export function quantTip(v) {
  const [re, about] = QUANTS.find(([re]) => re.test(v)) || [];
  return `Quantization: ${v}${about ? `. ${about(re.exec(v)[1])}.` : ""}`;
}

// ---------- thinking effort ----------
// off | low | medium | high; runs from before efforts have on | default
export const effLevels = () => CFG.effort.levels;
export const effLabel = (t) => (t === "min" ? "Min" : CFG.effort.labels[t] || t);
export const effTxt = (t) => (t === "min" ? "minimal thinking" : effLevels().includes(t) ? `thinking ${effLabel(t).toLowerCase()}` : t === "on" ? "thinking on" : "thinking: model default");
export const modelNote = (backend, model) => S.notes.find((n) => n.backend === backend && n.model === model);
// The level to show for a run: "min" instead of off for a model that thought anyway, as it has no real Off
export const shownLevel = (r) => (r.thinking === "off" && (r.off_thinking > 0.5 || modelNote(r.backend, r.model)?.thinks_at_off) ? "min" : r.thinking);

// How many questions a profile asks one model
export const profileTotal = (p) => CFG.benchmarks.reduce((sum, b) => {
  const c = p.counts[b.key];
  return sum + (c == null ? b.max_items || 0 : Math.min(c, b.max_items || c));
}, 0);
