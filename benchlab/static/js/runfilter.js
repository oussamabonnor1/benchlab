// The filters above the list of runs. They stay as you left them until the page is reloaded.
import { $, $$, CFG, effLabel, effLevels, esc, plural, profileLabel } from "./core.js";
import { ICONS, options, statusName } from "./ui.js";

const NONE = { text: "", status: "", profile: "", thinking: "", date: "", time: "" };
let on = { ...NONE };

const DAY = 86400, HOUR = 3600;
const DATES = { 0: "Today", 7: "Last 7 days", 30: "Last 30 days", 365: "Last 12 months" };      // days back
const TIMES = { "0-0.5": "Under 30 minutes", "0.5-1": "30 minutes to 1 hour", "1-3": "1 to 3 hours", "3-8": "3 to 8 hours", "8-": "Over 8 hours" };
const midnight = () => new Date().setHours(0, 0, 0, 0) / 1000;

// "gemma 4" and "gemma4" both find gemma-4-26B
const plain = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
function saysSo(r, text) {
  if (/^#?\d+$/.test(text)) return r.parts.includes(+text.replace("#", ""));
  const words = text.split(/\s+/).map(plain).filter(Boolean);
  return r.models.some(({ model }) => { const name = plain(model); return words.every((w) => name.includes(w)); });
}
function fits(r) {
  const [from, to] = on.time.split("-").map((h) => h * HOUR);
  return (!on.text || saysSo(r, on.text)) && (!on.status || r.status === on.status) && (!on.profile || r.profile === on.profile)
    && (!on.thinking || r.thinking === on.thinking) && (!on.date || r.created >= midnight() - on.date * DAY)
    && (!on.time || (r.elapsed > 0 && r.elapsed >= from && (!to || r.elapsed < to)));
}

// Draws the filters into el, and gives the runs that fit to show(runs): now, and after every change
export function runFilters(el, runs, show) {
  const inOrder = (key, order) => [...new Set(runs.map((r) => r[key]))].sort((a, b) => order.indexOf(a) - order.indexOf(b));
  const lists = {
    status: ["check", "Any status", inOrder("status", []).map((k) => [k, statusName(k)])],
    profile: ["bars", "Any profile", inOrder("profile", Object.keys(CFG.profiles)).map((k) => [k, profileLabel(k)])],
    thinking: ["bulb", "Any thinking", inOrder("thinking", effLevels()).map((k) => [k, effLabel(k)])],
    date: ["calendar", "Any date", Object.entries(DATES)],
    time: ["clock", "Any duration", Object.entries(TIMES)],
  };
  for (const [k, [, , pairs]] of Object.entries(lists)) if (!pairs.some(([v]) => v === on[k])) on[k] = "";      // the last run with it was deleted
  el.classList.toggle("hidden", runs.length < 2);
  if (runs.length < 2) on = { ...NONE };
  el.innerHTML = `<label class="rf">${ICONS.search}<input type="search" data-f="text" placeholder="Run number or model" aria-label="Run number or model" autocomplete="off" value="${esc(on.text)}"></label>
    ${Object.entries(lists).map(([k, [icon, any, pairs]]) => `<label class="rf">${ICONS[icon]}<select data-f="${k}" aria-label="${any.replace("Any ", "").replace(/^./, (c) => c.toUpperCase())}">${options([["", any], ...pairs], on[k])}</select></label>`).join("")}
    <button type="button" class="btn small-btn ghost" id="rf-clear">${ICONS.cross}Clear</button><span class="muted small" id="rf-count" role="status"></span>`;
  const boxes = $$("[data-f]", el);
  const apply = () => {
    const found = runs.filter(fits), any = Object.values(on).some(Boolean);
    boxes.forEach((b) => b.parentElement.classList.toggle("on", !!on[b.dataset.f]));
    $("#rf-clear").classList.toggle("hidden", !any);
    $("#rf-count").textContent = any ? `${found.length} of ${plural(runs.length, "run")}` : "";
    show(found);
  };
  boxes.forEach((b) => (b.oninput = () => { on[b.dataset.f] = b.value.trim(); apply(); }));
  $("#rf-clear").onclick = () => { on = { ...NONE }; boxes.forEach((b) => (b.value = "")); apply(); boxes[0].focus(); };
  apply();
}
