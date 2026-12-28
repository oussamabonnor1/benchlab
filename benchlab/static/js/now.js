// "Right now" on the Live page: Unsloth Studio's own live numbers, or what Bench Lab can see by itself with any other server.
import { $, api } from "./core.js";
import { fillText } from "./code.js";

const LONG = 60;      // speeds kept for the line, about a minute and a half
let speeds = [], of = "", shown = "", asking = false;
const n = (x) => Math.round(x).toLocaleString("en-US"), known = (x) => x != null;
const sum = (list, key) => (list.some((x) => known(x[key])) ? list.reduce((a, x) => a + (x[key] || 0), 0) : null);

export async function showNow(state) {
  const box = $("#lv-now"), on = state && !state.finished;
  if (!on) return box.classList.add("hidden");
  if (asking) return;      // it can be slow to answer: the rest of the page doesn't wait for it
  asking = true;
  const now = await api(`/api/live?have=${shown}`).catch(() => ({}));
  asking = false;
  box.classList.toggle("hidden", !now.computer);
  if (now.computer) render(state, now);
}

// ab: "~" in front of numbers that are a guess
function doing(state, answers, ab) {
  if (state.phase.startsWith("loading")) return "loading the model";
  if (state.phase !== "running") return state.phase;
  if (!answers.length) return "checking the answer";
  const busy = answers.filter((a) => a.text || a.thought), many = answers.length > 1 ? `${answers.length} answers at once · ` : "";
  if (!busy.length) {
    const read = sum(answers, "read");
    return `${many}reading the question${read ? ` · ${ab}${n(read)} tokens` : ""}`;
  }
  const tokens = sum(busy, "tokens");
  return `${many}${busy.every((a) => !a.text) ? "thinking" : "writing"}${tokens ? ` · ${ab}${n(tokens)} tokens` : ""}`;
}

const tile = (name, value, share, ...lines) => `<div><span class="now-l">${name}</span><b class="now-v">${value}</b>${
  known(share) ? `<div class="now-bar"><i style="width:${Math.min(100, Math.round(share))}%"></i></div>` : ""}<span class="now-l">${lines.filter(Boolean).join("<br>")}</span></div>`;
const usage = (name, share, ...lines) => (known(share) ? tile(name, `${Math.round(share)}%`, share, ...lines) : "");
const gb = (x) => x.toFixed(1).replace(".0", "");
const full = (name, used, all) => (known(used) && all ? usage(name, (100 * used) / all, `${gb(used)} of ${gb(all)} GB`) : "");

const short = (x) => (x < 1024 ? n(x) : `${(x / 1024).toFixed(1).replace(".0", "")}k`);

// Three quarters of a circle, open at the bottom
function ring(used, all, ab) {
  const share = known(used) && all ? Math.min(100, (100 * used) / all) : null, arc = 'd="M21.7 78.3A40 40 0 1 1 78.3 78.3" pathLength="100"';
  return `<div class="now-ring"><span class="now-l">Context</span><div><svg viewBox="4 4 92 82" aria-hidden="true"><path ${arc}/>${
    share ? `<path class="on" ${arc} stroke-dasharray="${share.toFixed(1)} 200"/>` : ""}</svg><b class="now-v">${
    known(share) ? `${Math.round(share)}%` : "–"}</b><span class="now-l">${all ? `${known(used) ? ab + short(used) : "–"} / ${short(all)}` : ""}</span></div></div>`;
}

// While nothing is being written, between two answers for example, the line rests on zero
function line() {
  const top = Math.max(...speeds, 1) * 1.15, step = 160 / (Math.max(speeds.length, 20) - 1);
  const d = speeds.map((v, i) => `${(i * step).toFixed(1)} ${(31 - ((v || 0) / top) * 30).toFixed(1)}`).join("L");
  return `<svg class="now-line" viewBox="0 0 160 32" preserveAspectRatio="none" aria-hidden="true"><path class="zero" d="M0 31H160"/><path d="M${d}"/></svg>`;
}

function render(state, { answers, computer: c, on_gpu: onGpu, guessed }) {
  const ab = guessed ? "~" : "";
  const about = `${state.run_id} ${state.model}`, speed = sum(answers, "speed"), first = answers[0];
  if (of !== about) [of, speeds] = [about, []];
  speeds = [...speeds, speed].slice(-LONG);
  const used = first && known(first.read) ? first.read + (first.tokens || 0) : null;
  $("#now-doing").textContent = doing(state, answers, ab);
  $("#now-tiles").innerHTML = ring(used, first?.context, ab) + `<div class="now-speed"><span class="now-l">Speed</span><b class="now-v">${known(speed) ? `${ab}${speed.toFixed(1)} tok/s` : "–"}</b>${line()}</div>`
    + usage("CPU load", c.cpu, known(c.threads) && `${n(c.threads)} threads`)
    + usage("GPU load", c.gpu, [known(c.watts) && `${Math.round(c.watts)} W`, known(c.degrees) && `${Math.round(c.degrees)} °C`].filter(Boolean).join(" · "))
    + full("VRAM", c.vram_used, c.vram) + full("RAM", c.ram_used, c.ram);
  const share = known(onGpu) ? Math.round(100 * onGpu) : null;
  $("#now-where").textContent = share == null ? "" : share === 100 ? "All of the model is on the graphics card"
    : `Model: ${share}% on the graphics card, ${100 - share}% in memory`;
  // Without one the last answer stays in view, while it's being checked. Before the first question the model gets a small test
  // (can it read pictures?), which isn't one of the questions.
  if (first && state.phase === "running") read(first);
}

// The whole question and the whole answer so far. The answer follows its last line, unless you scrolled up to read.
function read({ id, question, pictures, text, thought }) {
  const q = $("#now-q"), a = $("#now-a"), end = a.scrollTop + a.clientHeight >= a.scrollHeight - 20;
  if (question != null) {
    fillText(q.children[1], question);
    q.children[0].replaceChildren(...(pictures || []).map((src) => Object.assign(new Image(), { src, alt: "The picture this question is about" })));
  }
  const fresh = id !== shown;
  shown = id;
  fillText(a.children[0], thought);
  fillText(a.children[1], text);
  if (fresh) q.scrollTop = 0;
  if (fresh || end) a.scrollTop = a.scrollHeight;
}
