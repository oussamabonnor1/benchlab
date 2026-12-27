// The About page: how Bench Lab works, drawn from the current settings.
import { $, $$, benchName, CFG, esc, profileTime, profileTotal } from "./core.js";
import { icon, profileMark, tip } from "./ui.js";

// What each leaderboard column is about, and its icon
const UC_LOOK = {
  writing: ["Rewrites, summaries and text that must follow rules", '<path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="M13.5 6.5l4 4"/>'],
  facts: ["Quick lookups and general knowledge", '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>'],
  vision: ["Photos, charts and counting things in pictures", '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>'],
  threed: ["Small three.js scenes and games, opened in a browser", '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>'],
  coding: ["Small functions in Python, Elixir, Rust, Go and JavaScript", '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16"/>'],
  numbers: ["Arithmetic, word problems, competition math", '<path d="M7 4v6M4 7h6M14 7h6M4.5 15.5l5 5M9.5 15.5l-5 5M14 16h6M14 20h6"/>'],
  automation: ["Pulling JSON out of text, calling tools", '<path d="M8 4c-2 0-3 1-3 3v2c0 1.5-1 3-2 3 1 0 2 1.5 2 3v2c0 2 1 3 3 3M16 4c2 0 3 1 3 3v2c0 1.5 1 3 2 3-1 0-2 1.5-2 3v2c0 2-1 3-3 3"/><path d="M12 12h.01"/>'],
  reasoning: ["Dates, weekdays and logic puzzles", '<rect x="3.5" y="5" width="17" height="15" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4M8 14h2M14 14h2M8 17h2"/>'],
  documents: ["Finding and combining facts in long documents", '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h5"/><path d="M14 3l5 5h-5z"/><circle cx="16.5" cy="15.5" r="3"/><path d="M18.7 17.7L21 20"/>'],
};
const NUMBERS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
const capital = (s) => s[0].toUpperCase() + s.slice(1);

export function loadAbout() {
  const n = Object.keys(CFG.use_cases).length, word = NUMBERS[n] || String(n);
  $$(".n-uc").forEach((x) => (x.textContent = x.classList.contains("cap") ? capital(word) : word));
  $("#info-version").textContent = CFG.version;
  renderUseCases(); renderProfiles(); renderMethod(); renderPrivacy();
}

// The leaderboard columns: one tile each, with its benchmark mix as a stacked bar
function renderUseCases() {
  const ucs = Object.entries(CFG.use_cases);
  const shade = (i) => `background:var(--sh${Math.min(i, 4)})`;
  const tile = ([k, u]) => {
    const total = Object.values(u.weights).reduce((x, y) => x + y, 0), [line, drawing] = UC_LOOK[k] || ["", '<circle cx="12" cy="12" r="7"/>'];
    const parts = Object.entries(u.weights).sort((x, y) => y[1] - x[1]).map(([b, w]) => ({ name: benchName(b), share: Math.round((100 * w) / total) }));
    return `<div class="uc-tile"><div class="uc-icon">${icon(drawing)}</div><h3>${esc(u.label)}</h3>${line ? `<p class="uc-for">${esc(line)}</p>` : ""}
      <div class="uc-bar" role="img" aria-label="${esc(parts.map((x) => `${x.name} ${x.share}%`).join(", "))}">${parts.map((x, i) =>
        `<span style="flex:${x.share};${shade(i)}" ${tip(`${x.name} · ${x.share}%`)}></span>`).join("")}</div>
      <ul class="uc-legend">${parts.map((x, i) => `<li><i style="${shade(i)}"></i><span>${esc(x.name)}</span><b>${x.share}%</b></li>`).join("")}</ul></div>`;
  };
  $("#info-uc").innerHTML = ucs.map(tile).join("") + `<div class="uc-tile uc-overall" style="--fill:${4 - (ucs.length % 4)}"><div class="uc-icon">${icon('<path d="M12 3l2.6 5.6 6 .7-4.5 4.1 1.2 6L12 16.4l-5.3 3 1.2-6-4.5-4.1 6-.7z"/>')}</div>
      <h3>Overall</h3><p class="uc-for">One number to sort by</p>
      <div class="uc-bar">${'<span style="flex:1"></span>'.repeat(ucs.length)}</div>
      <p class="uc-avg">The average of all ${ucs.length} columns, each counting the same. Models that can't read pictures have no Vision score, and it isn't held against them.</p></div>`;
}

// Profiles side by side, numbers first
function renderProfiles() {
  const profiles = Object.entries(CFG.profiles).map(([key, p]) => {
    const took = profileTime(p);
    return { mark: profileMark(key), label: p.label, tag: (p.summary || "").split(" (")[0].replace(/\.$/, ""), questions: profileTotal(p),
      time: took?.time || "–", unit: took ? `${took.unit} per model` : "per model",
      doc: Math.max(0, ...(p.needle_sizes || [])) };
  });
  const meter = (key) => { const max = Math.max(1, ...profiles.map((p) => p[key])); return (p) => `<div class="pc-meter"><span style="width:${Math.max(3, (100 * p[key]) / max)}%"></span></div>`; };
  const questionMeter = meter("questions"), docMeter = meter("doc");
  $("#info-prof").innerHTML = profiles.map((p) => `<div class="pc">
      ${p.mark}<div class="pc-name">${esc(p.label)}</div><div class="pc-tag">${esc(p.tag)}</div>
      <div class="pc-stat"><b>${p.questions.toLocaleString()}</b><span>questions per model</span>${questionMeter(p)}</div>
      <div class="pc-stat"><b>${p.time}</b><span>${p.unit}</span></div>
      <div class="pc-stat"><b>${p.doc ? `${Math.round(p.doc / 1000)}k` : "–"}</b><span>longest document, in tokens</span>${docMeter(p)}</div>
    </div>`).join("");
}

const CLAIMS = [
  ["0", "AI judges", "Every answer is checked by code: exact values, unit tests, JSON shapes, word limits. The same answer always gets the same score."],
  ["100%", "of answers inspectable", "Open any run to read each question, the model's answer, and why it got its score."],
  ["95%", "confidence range", "On every score. Open a model to see how sure they are."],
  ["1", "model on the GPU at a time", "Same questions, same order, temperature 0 for everyone."],
  ["tok/s", "measured, not quoted", "Speed and GPU use come from the run itself, on your hardware."],
  ["Seeded", "same questions on every rerun", "Generated questions come from a seed, with the answer worked out in code, so two runs with the same seed compare like for like."],
];
function renderMethod() {
  $("#info-trust").innerHTML = CLAIMS.map(([n, label, text]) => `<div class="bt"><b>${n}</b><div><span class="bt-l">${label}</span><p>${text}</p></div></div>`).join("");
}

// This computer (Bench Lab and the servers on it), and what's elsewhere: other servers and the internet
function renderPrivacy() {
  const host = (url) => { try { return new URL(url).host; } catch { return url; } };
  const chip = icon('<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9 9h6v6H9zM9 1v3M15 1v3M9 20v3M15 20v3M1 9h3M1 15h3M20 9h3M20 15h3"/>');
  const node = (drawing, title, text, cls = "") => `<div class="lm-node ${cls}">${drawing}<div><b>${title}</b><code>${esc(text)}</code></div></div>`;
  const servers = CFG.backends.filter((b) => b.enabled), here = servers.filter((b) => b.here), away = servers.filter((b) => !b.here);
  $("#info-privacy").textContent = away.length ? "Your questions only go to the servers you add." : "Nothing leaves this computer.";
  $("#info-here").classList.toggle("hidden", away.length > 0);
  $("#info-map").innerHTML = `<div class="lm-box"><span class="lm-cap">This computer</span>
      ${servers.length && !here.length ? "" : `<div class="lm-col">${here.map((b) => node(chip, "Local AI server", host(b.base_url))).join("") || '<div class="lm-node muted">No servers yet</div>'}</div>
      <div class="lm-link"><span>local API</span></div>`}
      ${node('<svg class="about-logo sm" viewBox="0 0 32 32" aria-hidden="true"><use href="/static/logo.svg#logo"/></svg>', "Bench Lab", location.host, "lm-main")}
    </div>
    <div class="lm-link dashed"><span>${away.length ? "questions, downloads" : "downloads, once"}</span></div>
    <div class="lm-col">${away.map((b) => node(chip, "AI server elsewhere", host(b.base_url))).join("")}${node(icon('<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.5 3.8 5.5 3.8 9s-1.3 6.5-3.8 9c-2.5-2.5-3.8-5.5-3.8-9S9.5 5.5 12 3z"/>'), "Internet", "Hugging Face, GitHub, npm…", "lm-net")}</div>`;
}
