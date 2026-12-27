// Shared interface pieces: toast, tooltip, drawer, help buttons, and the small marks used all over.
import { $, $$, benchGroups, esc, CFG, effLabel, effLevels, effTxt, latest, pct, plural, profileLabel, profileTotal } from "./core.js";

// ---------- toast ----------
let toastTimer = null;
export function toast(msg, kind = "") {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast " + kind;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), kind === "bad" ? 7000 : 3200);
}

// ---------- tooltip ----------
// Tooltips are plain text (data-tip). Only a rich`...` piece is shown as markup (data-tip-html), and it escapes every
// value put into it, so a model or benchmark name can never turn into live HTML.
class Rich { constructor(html) { this.html = html; } }
const safe = (v) => (v instanceof Rich ? v.html : Array.isArray(v) ? v.map(safe).join("") : esc(v));
export const rich = (parts, ...values) => new Rich(parts.reduce((out, part, i) => out + safe(values[i - 1]) + part));
export const lines = (items) => new Rich(items.filter(Boolean).map(safe).join("<br>"));
export const tip = (t) => (!t ? "" : t instanceof Rich ? `data-tip-html="${esc(t.html)}"` : `data-tip="${esc(t)}"`);

const tipBox = $("#tooltip"), TIPS = "[data-tip], [data-tip-html]";
function moveTip(e) {
  const pad = 14, w = tipBox.offsetWidth, h = tipBox.offsetHeight;
  let x = e.clientX + pad, y = e.clientY + pad;
  if (x + w > innerWidth - 8) x = e.clientX - w - pad;
  if (y + h > innerHeight - 8) y = e.clientY - h - pad;
  tipBox.style.left = x + "px"; tipBox.style.top = y + "px";
}
// The browser shows its own tooltip for a title, also for that of the row around a cell. Those are put aside while ours is
// open, so there's never two at once.
const aside = new Map();
function putTitlesAside(from) {
  for (let el = from; el; el = el.parentElement) {
    if (el.hasAttribute("title")) { aside.set(el, el.getAttribute("title")); el.removeAttribute("title"); }
    const drawn = el.querySelector(":scope > title");       // the title inside a drawing
    if (drawn && el instanceof SVGElement) { aside.set(drawn, drawn.textContent); drawn.textContent = ""; }
  }
}
export function hideTip() {
  tipBox.classList.add("hidden");
  aside.forEach((text, el) => { if (el instanceof SVGTitleElement) el.textContent = text; else el.setAttribute("title", text); });
  aside.clear();
}
// A click anywhere else closes an open menu
document.addEventListener("click", (e) => { for (const m of $$(".menu-btn[open]")) if (e.target.isConnected && !m.contains(e.target)) m.open = false; });

document.addEventListener("mouseover", (e) => {
  const t = e.target.closest(TIPS);
  if (!t) return;
  const html = t.dataset.tipHtml;
  if (html) tipBox.innerHTML = html; else tipBox.textContent = t.dataset.tip;
  tipBox.classList.toggle("text", !html);
  tipBox.classList.remove("hidden");
  putTitlesAside(e.target);
  moveTip(e);
});
document.addEventListener("mousemove", (e) => { if (!tipBox.classList.contains("hidden")) moveTip(e); });
document.addEventListener("mouseout", (e) => { if (e.target.closest(TIPS)) hideTip(); });

// ---------- drawer ----------
const drawer = $("#drawer"), drawerBody = $("#drawer-body");
const typedIn = new Set(); // forms someone typed in; one that's no longer on the page has been saved or cancelled
export const drawerTurn = latest(); // take a turn before loading what the drawer will show: opening or closing it ends that turn
export const inputSaved = () => typedIn.clear();

// popup: a window in the middle instead of a panel at the side
export function openDrawer(html, popup = false) {
  drawerTurn(); inputSaved(); hideTip();
  drawerBody.innerHTML = html;
  drawer.classList.toggle("popup", popup);
  if (!drawer.open) drawer.showModal();
  onTop();
  $("#drawer-close").focus();
  $(".drawer-inner").scrollTop = 0;
}
export function closeDrawer() { drawerTurn(); hideTip(); drawer.close(); }
// Tooltips and messages show above a dialog only when they're inside it
const onTop = () => ($$("dialog[open]").at(-1) || document.body).append(tipBox, $("#toast"));
drawer.addEventListener("close", onTop);

// Closed by hand, unlike Cancel or Save: anything typed would be lost without a word
function leaveDrawer() {
  const unsaved = [...typedIn].some((form) => form.isConnected);
  if (!unsaved || confirm("Close without saving? What you typed will be lost.")) closeDrawer();
}
drawerBody.oninput = (e) => { if (!e.target.closest(".q-controls")) typedIn.add(e.target.closest(".q-detail > *") || drawerBody.firstElementChild); };
$("#drawer-close").onclick = leaveDrawer;
drawer.onmousedown = (e) => { if (e.target === drawer) leaveDrawer(); };
drawer.onkeydown = (e) => { if (e.key === "Escape") { e.preventDefault(); leaveDrawer(); } }; // browsers let a second Esc past "cancel"

// ---------- full screen ----------
// Over everything else, the drawer too. What you came from is still there when it closes.
export const full = $("#full");
export function openFull(html) {
  hideTip();
  document.body.append(tipBox, $("#toast"));      // not to be thrown away with the question before
  full.innerHTML = html;
  if (!full.open) full.showModal();
  onTop();
}
export function closeFull() { hideTip(); full.close(); }
full.addEventListener("close", () => { onTop(); full.replaceChildren(); });

// ---------- help ----------
// "?" buttons: each shows or hides its own help text, remembered between visits
export function initHelp() {
  $$("[data-help]").forEach((btn) => {
    const g = btn.dataset.help, store = "benchlab.help." + g;
    const set = (on) => {
      $$(`[data-help-of="${g}"]`).forEach((x) => x.classList.toggle("hidden", !on));
      btn.classList.toggle("on", on); btn.setAttribute("aria-expanded", on);
    };
    set(localStorage.getItem(store) === "1");
    btn.onclick = () => { const on = !btn.classList.contains("on"); set(on); localStorage.setItem(store, on ? "1" : "0"); };
  });
}

// ---------- marks ----------
export const icon = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
export const ICONS = {
  rerun: icon('<path d="M20 11.5a8 8 0 1 1-2.4-5.2"/><path d="M20.5 3v5h-5"/>'),
  trash: icon('<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5.5M14 11v5.5"/>'),
  play: icon('<path d="M7 4.5v15l12-7.5z" fill="currentColor"/>'),
  hourglass: icon('<path d="M6 3h12M6 21h12M7.5 3v3.5c0 2.5 4.5 4 4.5 5.5s-4.5 3-4.5 5.5V21M16.5 3v3.5c0 2.5-4.5 4-4.5 5.5s4.5 3 4.5 5.5V21"/><path d="M9.6 19.4c.6-1.6 4.2-1.6 4.8 0z" fill="currentColor"/>'),
  pause: icon('<path d="M8.5 5v14M15.5 5v14" stroke-width="3"/>'),
  back: icon('<path d="M15 5l-7 7 7 7" stroke-width="2.2"/>'),
  next: icon('<path d="M9 5l7 7-7 7" stroke-width="2.2"/>'),
  cross: icon('<path d="M6 6l12 12M18 6L6 18" stroke-width="2.4"/>'),
  attention: icon('<path d="M12 3.5L21.5 20h-19z"/><path d="M12 10v4.5M12 17.2v.1"/>'),
  plus: icon('<path d="M12 5v14M5 12h14" stroke-width="2.2"/>'),
  check: icon('<path d="M5 12.5l4.5 4.500L19 7.500" stroke-width="2.4"/>'),
  edit: icon('<path d="M4 20h4L19 9l-4-4L4 16v4z"/><path d="M13.500 6.500l4 4"/>'),
  copy: icon('<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15H4V5a1 1 0 0 1 1-1h10v1"/>'),
  paste: icon('<path d="M8 5H6a1 1 0 0 0-1 1v14h14V6a1 1 0 0 0-1-1h-2"/><rect x="8.500" y="3" width="7" height="4" rx="1"/><path d="M9 12h6M9 16h4"/>'),
  undo: icon('<path d="M4 11.500a8 8 0 1 0 2.400-5.200"/><path d="M3.500 3v5h5"/>'),
  search: icon('<circle cx="10.500" cy="10.500" r="6.500"/><path d="M15.500 15.500L21 21"/>'),
  calendar: icon('<rect x="3.500" y="5" width="17" height="15" rx="2.500"/><path d="M3.500 10h17M8 3v4M16 3v4"/>'),
  clock: icon('<circle cx="12" cy="12" r="8.500"/><path d="M12 7v5l3.500 2"/>'),
  bulb: icon('<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.500 10.900c.6.5 1 1.200 1 2.100h5c0-.9.4-1.600 1-2.100A6 6 0 0 0 12 3z"/>'),
  bars: icon('<path d="M5 20v-4M10 20v-8M15 20V8M20 20V4" stroke-width="2.600"/>'),
  compare: icon('<rect x="3.500" y="4" width="7" height="16" rx="1.500"/><rect x="13.500" y="4" width="7" height="16" rx="1.500"/>'),
  columns: icon('<rect x="3.500" y="4.500" width="17" height="15" rx="2"/><path d="M9.200 4.500v15M14.800 4.500v15"/>'),
  download: icon('<path d="M12 4v11M7.500 11l4.500 4.500 4.500-4.500M4.500 20h15"/>'),
  eye: icon('<path d="M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12z"/><circle cx="12" cy="12" r="3"/>'),
  hide: icon('<path d="M2.500 12S6 5.500 12 5.500 21.500 12 21.500 12 18 18.500 12 18.500 2.500 12 2.500 12z"/><path d="M4 20L20 4"/>'),
  tag: icon('<path d="M4 4h8l8.500 8.500-8 8L4 12z"/><path d="M8 8v.1" stroke-width="2.600"/>'),
  all: icon('<path d="M3.500 6.500l2 2 3-3.500M3.500 16.500l2 2 3-3.500M12.500 7H21M12.500 17H21"/>'),
  none: icon('<rect x="4.500" y="4.500" width="15" height="15" rx="3"/>'),
  list: icon('<path d="M9 6h11M9 12h11M9 18h11M4.500 6v.1M4.500 12v.1M4.500 18v.1" stroke-width="2.200"/>'),
  expand: icon('<path d="M4 9.500V4h5.500M20 14.500V20h-5.500M4 4l6 6M20 20l-6-6"/>'),
  open: icon('<path d="M7 9.500l5-5 5 5M7 14.500l5 5 5-5"/>'),
  close: icon('<path d="M7 4.500l5 5 5-5M7 19.500l5-5 5 5"/>'),
  code: icon('<path d="M8 7l-5 5 5 5M16 7l5 5-5 5"/>'),
  dice: icon('<rect x="4" y="4" width="16" height="16" rx="3.500"/><path d="M8.500 8.500v.1M15.500 15.500v.1M12 12v.1M15.500 8.500v.1M8.500 15.500v.1" stroke-width="2.400"/>'),
  same: icon('<path d="M5 9h14M5 15h14" stroke-width="2.400"/>'),
  swap: icon('<path d="M4 8h15M15 4l4 4-4 4M20 16H5M9 12l-4 4 4 4"/>'),
  system: icon('<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>'),
  light: icon('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.900 4.900l1.400 1.400M17.700 17.700l1.400 1.400M2 12h2M20 12h2M4.900 19.100l1.400-1.400M17.700 6.300l1.400-1.400"/>'),
  dark: icon('<path d="M20 14.500A8 8 0 0 1 9.500 4a8 8 0 1 0 10.500 10.500z"/>'),
};
// Buttons written in index.html say which icon they want: data-icon="plus"
$$("[data-icon]").forEach((b) => b.insertAdjacentHTML("afterbegin", ICONS[b.dataset.icon]));
// Effort marker: a small gauge that fills with the level (Off = empty, needle hard left; Min = a sliver)
export function effMark(t, about) {
  const lv = effLevels().indexOf(t), top = effLevels().length - 1, cx = 8, cy = 9.5, r = 6.5;
  const min = t === "min", a = Math.PI * (1 - (min ? 0.13 : (lv < 0 ? top : lv) / top)); // old runs have no level: full, but grey
  const px = (k) => (cx + k * r * Math.cos(a)).toFixed(2), py = (k) => (cy - k * r * Math.sin(a)).toFixed(2);
  return `<i class="emark ${lv === 0 ? "off" : lv < 0 && !min ? "old" : ""}" ${tip(about || (lv >= 0 || min ? `Thinking: ${effLabel(t)}` : effTxt(t)))}>` +
    `<svg viewBox="0 0 16 12" aria-hidden="true"><path class="g-bg" d="M1.5 9.5 A6.5 6.5 0 0 1 14.5 9.5"/>` +
    (lv === 0 ? "" : `<path class="g-fg" d="M1.5 9.5 A6.5 6.5 0 0 1 ${px(1)} ${py(1)}"/>`) +
    `<line class="g-nd" x1="${cx}" y1="${cy}" x2="${px(.62)}" y2="${py(.62)}"/><circle class="g-nd" cx="${cx}" cy="${cy}" r="1.5"/></svg></i>`;
}

// How hard a profile is: signal bars, one more for each built-in profile. Your own: as many as the built-in one with as many questions.
export function profileMark(key) {
  const own = CFG.profiles[key], builtin = Object.entries(CFG.profiles).filter(([, p]) => p.builtin);
  const level = own.builtin ? builtin.findIndex(([k]) => k === key) + 1 : Math.max(1, builtin.filter(([, p]) => profileTotal(p) <= profileTotal(own)).length);
  return `<svg class="pmark l${level}" viewBox="0 0 38 31" role="img" aria-label="Difficulty ${level} of ${builtin.length}">` +
    [10, 16, 23, 31].map((h, i) => `<rect class="${i < level ? "on" : ""}" x="${i * 10}" y="${31 - h}" width="8" height="${h}" rx="2.4"/>`).join("") + "</svg>";
}

// Overall score meter in the logo's style, by the score as displayed
export function scoreMeter(x) {
  const from = CFG.limits.bars, n = from.filter((min) => x != null && pct(x) >= min).length;
  return `<svg class="smeter b${n}" viewBox="0 0 24 18" role="img" aria-label="${n} of 4 bars"><title>${n} of 4 bars (from ${[...from].reverse().join(", ")})</title>` +
    [5, 8, 11, 14].map((h, i) => `<rect class="${i < n ? "on" : ""}" x="${1 + i * 6}" y="${14 - h}" width="4" height="${h}" rx="1.2"/>`).join("") +
    `<rect class="plank" x="0" y="15" width="24" height="2.2" rx="1"/></svg>`;
}

const STOPPED = "Every answer so far is kept; Resume continues where it stopped.";
const STATUS = {
  done: ["✓", "Done", "Finished every question."],
  running: ["●", "Running", "In progress right now."],
  paused: ["❚❚", "Paused", `Stopped on purpose. ${STOPPED}`],
  interrupted: ["!", "Interrupted", `The server stopped mid-run (restart or crash). ${STOPPED}`],
  failed: ["✗", "Failed", "Stopped by an error - open the run to see which model. Resume retries what's left."],
  pending: ["○", "Waiting", "Not started yet."],
};
export const statusName = (st) => STATUS[st]?.[1] || st;
// Stopped early, or finished with models or questions that failed: those are asked again
export const resumable = (r) => ["paused", "interrupted", "failed"].includes(r.status)
  || (r.status === "done" && (r.n_errors > 0 || r.models.some((m) => m.status === "failed")));
// A finished run has nothing left to continue: the button only asks again what got an error
export const resumeText = (r) => r.status !== "done" ? "Resume"
  : `Retry ${r.n_errors > 0 && !r.models.some((m) => m.status === "failed") ? plural(r.n_errors, "question") : "failed"}`;
// "1057 of 1058", only when some questions of a finished run got an error instead of an answer
export const missed = (r) => (r.status === "done" && r.n_errors > 0 ? `${r.n_results - r.n_errors} of ${r.n_results}` : "");
export const resumeTip = (r) => r.status !== "done" ? "Continue where it stopped" : "Asks again only what got an error instead of an answer";
export const resumeIcon = (r) => r.status !== "done" ? "play" : "attention";
// The same as one small icon, for a model that hasn't finished
const STATE_ICONS = { running: "hourglass", pending: "hourglass", paused: "pause", failed: "cross" };
export const stateIcon = (st) => `<i class="state s-${esc(st)}" role="img" aria-label="${esc(STATUS[st]?.[1] || st)}" ${tip(lines([rich`<b>${STATUS[st]?.[1] || st}</b>`, STATUS[st]?.[2]]))}>${ICONS[STATE_ICONS[st] || "attention"]}</i>`;
export const partialIcon = (about) => `<i class="state s-partial" role="img" aria-label="Partial result" ${tip(about)}>${ICONS.attention}</i>`;
export function statusPill(st) {
  const [icon, label, about] = STATUS[st] || ["?", st, ""];
  return `<span class="pill st-${esc(st)}" ${tip(about)}><i>${icon}</i>${esc(label)}</span>`;
}

// "2 failed" after a run's status, when some models stopped by an error and the rest went on
export function failedPill(models) {
  const failed = models.filter((m) => m.status === "failed");
  return failed.length ? ` <span class="pill st-failed" ${tip(`Stopped by an error: ${failed.map((m) => m.model).join(", ")}`)}>${failed.length} failed</span>` : "";
}
export const runPill = (status, models) => statusPill(status) + (status === "failed" ? "" : failedPill(models));

const SOURCES = { procedural: "generated", curated: "hand-written", dataset: "public dataset", custom: "yours" };
const ABOUT_SOURCE = { procedural: "New questions from a seed, with the answers worked out in code: no model can have memorised them", curated: "Written for Bench Lab, never published",
  dataset: "A standard research benchmark, downloaded once" };
export const srcBadge = (s) => `<span class="src ${s === "custom" ? "yours" : ""}" ${ABOUT_SOURCE[s] ? tip(ABOUT_SOURCE[s]) : ""}>${esc(SOURCES[s] || s)}</span>`;
const yoursBadge = (b) => (b.source === "custom" ? " " + srcBadge("custom") : "");

// Grey rows in the shape of what's coming, so nothing jumps when it arrives
export const skeleton = (rows, height, label = "Loading") =>
  `<div class="skel" role="status" aria-label="${esc(label)}">${`<div style="height:${height}px"><i></i><i></i></div>`.repeat(rows)}</div>`;

// ---------- form pieces ----------
export const options = (pairs, selected) =>
  pairs.map(([v, label]) => `<option value="${esc(v)}" ${v === selected ? "selected" : ""}>${esc(label)}</option>`).join("");
// How many questions to ask of every benchmark. count(b): the number to start with; lead(b): what goes before its name
export const questionInputs = (count, lead = () => "") => `<p class="small muted">Blank = every question the benchmark has. 0 = skip it.</p>
  <div class="pf-counts">${benchGroups().map(([, name, list]) => `<div class="pf-cat"><h4>${esc(name)}</h4>${list.map((b) => `<label class="bench-item"><span>${lead(b)}${esc(b.name)}${yoursBadge(b)}</span>
    <span class="muted small">${b.max_items ? "of " + b.max_items : "generated"}</span><input type="number" min="0" data-c="${esc(b.key)}" value="${esc(count(b))}" placeholder="all"></label>`).join("")}</div>`).join("")}</div>`;
export const profileOptions = (selected) => options(Object.keys(CFG.profiles).map((k) => [k, profileLabel(k)]), selected);

// How wide a text is, in the page's own font
let measureCtx = null;
export function textWidth(t, size, weight = 400) {
  measureCtx ||= document.createElement("canvas").getContext("2d");
  measureCtx.font = `${weight} ${size}px ${getComputedStyle(document.body).fontFamily}`;
  return measureCtx.measureText(t).width;
}
