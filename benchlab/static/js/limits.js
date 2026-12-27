// What counts as good: the colours, the energy bolts, and the key that explains them. The limits are the user's own (Settings).
import { CFG, esc, fmtDur, fmtTps, pct, plural, profileLabel } from "./core.js";
import { ICONS, scoreMeter } from "./ui.js";

const LIGHT = "heat-light", DARK = "heat-dark", AMBER = "heat-amber", RED = "heat-red";      // classes in heat.css

// The lighter the green, the better; dark green is getting close to amber. Coloured by the rounded number on screen, so
// equal numbers look equal.
const falling = (x, [light, dark, amber]) => (x >= light ? LIGHT : x >= dark ? DARK : x >= amber ? AMBER : RED);
export const scoreHeat = (v) => (v == null ? "" : falling(pct(v), CFG.limits.scores));
export const speedHeat = (tps) => (tps ? falling(Math.round(tps), CFG.limits.speed) : "");

// How much of a usual run this one is, to compare its time and energy with what's expected. Its profile sets that; thinking
// makes it more, and so does asking clearly more or fewer questions (a model that can't read pictures gets a few fewer).
// A profile of your own goes by Medium's questions.
function usualRun({ profile, thinking, speed: { asked } }) {
  const { thinking: more, usual_questions: usual } = CFG.limits, like = usual[profile] ? profile : "medium", share = asked / usual[like];
  return { like, factor: (thinking === "off" ? 1 : more[thinking] ?? more.medium) * (Math.abs(share - 1) < 0.1 ? 1 : share) };
}
// [colour, explanation] of a number against the [lowest, highest] expected of each profile
function expected(x, r, ranges, show) {
  const { like, factor } = usualRun(r), [low, high] = ranges[like].map((v) => v * factor);
  const heat = x < low ? LIGHT : x <= high ? DARK : x <= CFG.limits.slow * high ? AMBER : RED;
  return [heat, `Expected ${show(low)} to ${show(high)} for ${plural(r.speed.asked, "question")} on ${profileLabel(r.profile)}`];
}
export function timeHeat(r) {
  const took = r.speed.time_taken;
  return took && r.speed.asked ? expected(took / 60, r, CFG.limits.time, (minutes) => fmtDur(minutes * 60)) : ["", ""];
}

const BOLTS = 5;
const wh = (x) => `${x < 10 ? +x.toPrecision(2) : Math.round(x).toLocaleString()} Wh`;
// Like a battery: always five bolts, filled in quarters. Red when it took more than five.
function bolts(used, size) {
  const quarters = Math.min(4 * BOLTS, Math.max(used > 0 ? 1 : 0, Math.round((4 * used) / size)));
  return `<span class="bolts ${used > size * BOLTS ? "over" : ""}">${Array.from({ length: BOLTS }, (_, i) =>
    `<i class="bolt b${Math.max(0, Math.min(4, quarters - 4 * i))}"></i>`).join("")}</span>`;
}
const boltSize = (r) => { const { like, factor } = usualRun(r); return CFG.limits.bolt[like] * factor; };
// What to sort by: the same as what's shown
export function energyUsed(r) {
  const { energy_wh: total, asked } = r.speed;
  return total == null || !asked ? null : CFG.limits.energy_as === "bolts" ? total / boltSize(r) : total;
}
// What the graphics card used: {html, heat, about}
export function energyCell(r) {
  const { energy_wh: total, asked } = r.speed;
  if (total == null || !asked) return { html: "–", heat: "", about: "Only measured for NVIDIA cards in the computer Bench Lab runs on" };
  if (CFG.limits.energy_as === "bolts") {
    const size = boltSize(r), about = `${wh(total)}, expected < ${wh(size * BOLTS)}`;
    return { html: `<span role="img" aria-label="${esc(about)}">${bolts(total, size)}</span>`, heat: "", about };
  }
  const [heat, about] = expected(total, r, CFG.limits.energy, wh);
  return { html: wh(total), heat, about };
}

// The key behind the "?" beside Rankings: two columns of scales. What was expected of a run shows on hovering its cell.
export function limitsKey() {
  const { bars, scores, speed, slow, energy_as: as } = CFG.limits;
  const step = (heat, html) => `<span class="${heat}">${html}</span>`, row = (name, ...steps) => `<b>${name}</b><div class="scale">${steps.join("")}</div>`;
  const used = as === "bolts" ? [step("", `${bolts(3, 1)}as expected`), step("", `${bolts(BOLTS + 1, 1)}more`)]
    : [step(LIGHT, "less"), step(DARK, "as expected"), step(AMBER, `up to ${slow}× as much`), step(RED, "more")];
  return `<div>${row("Overall", ...bars.map((from) => step("", `${scoreMeter(from / 100)}${from}+`)))
      + row("Scores", step(LIGHT, `${scores[0]}+`), step(DARK, `${scores[1]}+`), step(AMBER, `${scores[2]}+`), step(RED, "below"))
      + row("Speed", step(LIGHT, fmtTps(speed[0]).replace(" ", "+ ")), step(DARK, `${speed[1]}+`), step(AMBER, `${speed[2]}+`), step(RED, "below"))}</div>
    <div>${row("Duration", step(LIGHT, "faster"), step(DARK, "as expected"), step(AMBER, `up to ${slow}× longer`), step(RED, "slower"))
      + row("Energy", ...used)
      + row("Marks", step("", '<i class="star"></i>best'), step("", '<i class="crown"></i>best in column'), step("", `<i class="state s-running">${ICONS.hourglass}</i>running`), step("", `<i class="state s-partial">${ICONS.attention}</i>incomplete`))}</div>`;
}
