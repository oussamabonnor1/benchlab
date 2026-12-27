// Quality vs speed: a chart of the runs in the rankings table.
import { $, $$, CFG, effTxt, esc, pct, plural, readStore, shortName } from "./core.js";
import { hideTip, ICONS, lines, rich, textWidth, tip } from "./ui.js";
import { modelLogo } from "./logos.js";
import { ucScore } from "./ranking.js";

// Where the chart's four zones begin is the user's choice (Settings), so a model never changes zone because another one was added.
const goodScore = () => CFG.limits.graph.score / 100, fastTps = () => CFG.limits.graph.speed;
const W = 560, H = 360, L = 40, R = 16, T = 30, B = 42, LABEL_SIZE = 12, ZONE_SIZE = 11, LOGO = 16;

// Which names are written next to their dots, remembered in this browser. best: those on the dotted line, else all of them.
// mine: the ones you switched yourself, {model: on or off}. A dot always stays.
const NAMES = "benchlab.names";
const named = () => ({ best: true, mine: {}, ...readStore(NAMES) });
const keyOf = (p) => JSON.stringify([p.m.backend, p.m.model]);
const wants = (p, { best, mine }) => mine[keyOf(p)] ?? (!best || p.front);

function namesMenu(pts, wasOpen, redraw) {
  const now = named(), off = pts.filter((p) => !p.shown).length, onlyBest = pts.every((p) => p.shown === p.front);
  const twice = (p) => pts.some((x) => x !== p && x.name === p.name);
  const html = `<details class="menu-btn cols sc-names" ${wasOpen ? "open" : ""}><summary class="btn small-btn">${ICONS.tag}Names${off ? ` · ${off} hidden` : ""} ▾</summary>
    <div class="menu"><label class="check"><input type="checkbox" data-best ${onlyBest ? "checked" : ""}> Only the best trade-offs</label>
      <p class="muted small">The models on the dotted line, in bold.</p><hr>
      <div class="sc-list">${pts.map((p, i) => `<label class="check" title="${esc(p.m.model)}"><input type="checkbox" data-name="${i}" ${p.shown ? "checked" : ""}>
        <span class="${p.front ? "strong" : ""}">${modelLogo(p.m.model)}${esc(p.name)}${twice(p) ? ` <span class="muted small">${esc(p.m.backend)}</span>` : ""}</span></label>`).join("")}</div>
      <div class="row">${off ? `<button class="btn small-btn" data-names="all">${ICONS.eye}Show all</button>` : ""}
        <button class="btn small-btn" data-names="reset" title="Back to only the best trade-offs" ${now.best && !Object.keys(now.mine).length ? "disabled" : ""}>${ICONS.undo}Reset</button></div></div></details>`;
  const wire = (el) => {
    const save = (next, focus) => { localStorage.setItem(NAMES, JSON.stringify(next)); redraw(); $(focus, el)?.focus(); };
    $("[data-best]", el).onchange = (e) => save({ best: e.target.checked, mine: {} }, "[data-best]");
    $$("[data-name]", el).forEach((box) => (box.onchange = () => {
      const p = pts[+box.dataset.name], mine = { ...now.mine };
      delete mine[keyOf(p)];                      // switched back: it follows the line again
      if (wants(p, { best: now.best, mine }) !== box.checked) mine[keyOf(p)] = box.checked;
      save({ best: now.best, mine }, `[data-name="${box.dataset.name}"]`);
    }));
    if (off) $('[data-names="all"]', el).onclick = () => save({ best: false, mine: {} }, "summary");
    $('[data-names="reset"]', el).onclick = () => save({ best: true, mine: {} }, "summary");
  };
  return { html, wire };
}

export function renderScatter({ el, rows, uc, open }) {
  const pts = rows.map((m) => ({ m, tps: m.speed.tokens_per_sec, score: ucScore(m, uc), name: shortName(m.model, m.backend) }))
    .filter((p) => p.tps && p.score != null);
  if (!pts.length) { el.innerHTML = '<p class="muted small">No speed measured for this yet.</p>'; return; }

  const rawMax = Math.max(fastTps() * 1.5, ...pts.map((p) => p.tps * 1.1)); // always leaves room for the fast zone
  let step = rawMax > 250 ? 50 : rawMax > 100 ? 25 : rawMax > 50 ? 10 : 5;
  while (rawMax / step > 12) step *= 2;
  // the score axis starts just under the lowest score, so close models don't pile up at the edge
  const lo = Math.min(goodScore() - 0.02, ...pts.map((p) => p.score));
  const ystep = lo >= 0.6 ? 0.05 : lo >= 0.3 ? 0.1 : 0.25;
  const axes = { xmax: Math.ceil(rawMax / step) * step, step, ymin: Math.max(0, Math.floor((lo - ystep / 2) / ystep) * ystep), ystep };

  const chart = draw(pts, axes), names = namesMenu(pts, !!$(".sc-names[open]", el), () => renderScatter({ el, rows, uc, open }));
  const scrolled = $(".sc-list", el)?.scrollTop || 0;
  el.innerHTML = `<div class="sc-title"><h3>${uc === "overall" ? "Overall" : esc(CFG.use_cases[uc].label)}</h3><span class="muted small">${plural(pts.length, "model")}</span>${names.html}</div>${chart}`;
  names.wire(el);
  $(".sc-list", el).scrollTop = scrolled;
  $$(".pt", el).forEach((g) => (g.onclick = (e) => { e.preventDefault(); hideTip(); open(pts[+g.dataset.i].m); }));
}

// Score runs along the bottom, speed up the side. Each model is its logo, with a ring around it if it was thinking.
function draw(pts, { xmax, step, ymin, ystep }) {
  const sx = (score) => L + ((score - ymin) / (1 - ymin)) * (W - L - R), sy = (tps) => T + (1 - tps / xmax) * (H - T - B);
  pts.forEach((p) => { p.px = sx(p.score); p.py = sy(p.tps); p.front = false; });

  // Pareto frontier: no other model in this chart is both faster and better
  let best = -1;
  [...pts].sort((a, b) => b.tps - a.tps || b.score - a.score).forEach((p) => { if (p.score > best + 1e-9) { p.front = true; best = p.score; } });
  const front = pts.filter((p) => p.front).sort((a, b) => a.tps - b.tps), names = named();
  pts.forEach((p) => { p.shown = wants(p, names); });

  // Everything placed so far; names and zone titles look for a spot that touches none of it
  const boxes = pts.map((p) => ({ x1: p.px - 9, y1: p.py - 9, x2: p.px + 9, y2: p.py + 9 }));
  const hits = (a) => boxes.some((b) => a.x1 < b.x2 + 2 && a.x2 + 2 > b.x1 && a.y1 < b.y2 + 1 && a.y2 + 1 > b.y1);
  const zones = placeZones(sx(goodScore()), sy(fastTps()), boxes, hits);
  placeLabels(pts, boxes, hits);

  const gx = sx(goodScore()), gy = sy(fastTps());
  let g = `<rect class="zone-best" x="${gx}" y="${T}" width="${W - R - gx}" height="${gy - T}"/>`;
  for (let v = 0; v <= xmax + 1e-9; v += step) g += `<line class="grid" x1="${L}" x2="${W - R}" y1="${sy(v)}" y2="${sy(v)}"/><text x="${L - 8}" y="${sy(v) + 4}" text-anchor="end">${v}</text>`;
  for (let v = ymin; v <= 1.0001; v += ystep) g += `<text x="${sx(v)}" y="${H - B + 18}" text-anchor="middle">${Math.round(v * 100)}</text>`;
  g += `<line class="zone-line" x1="${gx}" x2="${gx}" y1="${T}" y2="${H - B}"/><line class="zone-line" x1="${L}" x2="${W - R}" y1="${gy}" y2="${gy}"/>`;
  g += zones.map((z) => z.words.map((t, i) => `<text class="zone ${z.best ? "best" : ""}" x="${z.x}" y="${z.y + 10 + i * 13}" text-anchor="${z.anchor}">${esc(t)}</text>`).join("")).join("");
  g += `<text x="${(L + W - R) / 2}" y="${H - 6}" text-anchor="middle">score →</text><text x="${L - 8}" y="12" text-anchor="start">↑ tokens / second</text>`;
  if (front.length > 1) {      // a wide see-through line on top, to make it easy to point at
    const points = front.map((p) => `${p.px},${p.py}`).join(" ");
    g += `<polyline class="frontier" points="${points}"/><polyline class="frontier-hit" points="${points}" ${tip("Best trade-offs: no other model is both faster and better")}/>`;
  }
  g += pts.map((p, i) => {
    const about = lines([rich`<b>${p.m.model}</b>`, `${p.m.backend} · ${effTxt(p.m.thinking)}`, rich`score <b>${pct(p.score)}</b> · ${Math.round(p.tps)} tok/s`,
      rich`<span class="ci">median ${p.m.speed.median_latency?.toFixed(1)}s per answer${p.front ? " · best trade-off" : ""}</span>`]);
    return `<a class="pt" href="#" aria-label="${esc(p.name)}" ${tip(about)} data-i="${i}"><circle cx="${p.px}" cy="${p.py}" r="14" fill="transparent"/>
      ${p.label?.far ? `<line class="to-name" x1="${p.px}" y1="${p.py}" x2="${p.label.x}" y2="${p.label.y - 4}"/>` : ""}
      <circle class="dotmark ${p.m.thinking === "off" ? "" : "ring"}" cx="${p.px}" cy="${p.py}" r="10"/>
      <foreignObject x="${p.px - LOGO / 2}" y="${p.py - LOGO / 2}" width="${LOGO}" height="${LOGO}">${modelLogo(p.m.model)}</foreignObject>
      ${p.label ? `<text class="label ${p.front ? "front" : ""}" x="${p.label.x1}" y="${p.label.y}">${esc(p.name)}</text>` : ""}</a>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Speed versus score per model">${g}</svg>`;
}

// Zone names go in the outer corner of their zone, or another corner if a dot is in the way
function placeZones(gx, gy, boxes, hits) {
  return [["Fast", true, gx, W - R, T, gy], ["Slow", true, gx, W - R, gy, H - B], ["Fast", false, L, gx, T, gy], ["Slow", false, L, gx, gy, H - B]]
    .map(([speed, good, x1, x2, y1, y2]) => {
      const split = [speed, good ? "& good" : "& bad"];
      const words = textWidth(split.join(" "), ZONE_SIZE) * 1.1 + 16 > x2 - x1 ? split : [split.join(" ")];
      const w = Math.max(...words.map((t) => textWidth(t, ZONE_SIZE))) * 1.1, h = words.length * 13;
      const pad = words.length > 1 ? 3 : 8, right = [x2 - pad, "end"], left = [x1 + pad, "start"], top = y1 + 6, bottom = y2 - 6 - h;
      const xs = good ? [right, left] : [left, right], ys = speed === "Fast" ? [top, bottom] : [bottom, top];
      const spots = ys.flatMap((y) => xs.map(([x, anchor]) => ({ x, y, anchor, box: { x1: anchor === "end" ? x - w : x, x2: anchor === "end" ? x : x + w, y1: y, y2: y + h } })));
      const spot = spots.find((s) => !hits(s.box)) || spots[0];
      boxes.push(spot.box);
      return { ...spot, words, best: speed === "Fast" && good };
    });
}

// Model names: frontier first, then by score. First everyone who fits right by its dot, then the others a bit further away, with a
// thin line to the dot. A spot is only good if no other dot is nearer to it, so you can always tell whose name it is.
const NEAR = [[14, 0, "start"], [-14, 0, "end"], [0, -20, "middle"], [0, 21, "middle"], [10, -18, "start"], [-10, -18, "end"], [10, 19, "start"], [-10, 19, "end"]];
const FAR = Array.from({ length: 13 }, (_, i) => 28 + i * 12).flatMap((r) => Array.from({ length: 16 }, (_, i) => {
  const x = r * Math.cos((i * Math.PI) / 8), y = -r * Math.sin((i * Math.PI) / 8);
  return [x, y, x > 1 ? "start" : x < -1 ? "end" : "middle", r];
}));
function placeLabels(pts, boxes, hits) {
  const gap = (p, b) => Math.hypot(Math.max(b.x1 - p.px, 0, p.px - b.x2), Math.max(b.y1 - p.py, 0, p.py - b.y2));
  // how many names and dots a line from the dot to its name would run through
  const crossed = (p, x, y) => boxes.filter((b) => !(p.px > b.x1 && p.px < b.x2 && p.py > b.y1 && p.py < b.y2)
    && [.2, .35, .5, .65, .8, .95].some((t) => { const at = [p.px + (x - p.px) * t, p.py + (y - p.py) * t]; return at[0] > b.x1 && at[0] < b.x2 && at[1] > b.y1 && at[1] < b.y2; })).length;
  const order = pts.filter((p) => p.shown).sort((a, b) => b.front - a.front || b.score - a.score);
  pts.forEach((p) => { p.label = null; });
  for (const far of [false, true]) {
    for (const p of order.filter((x) => !x.label)) {
      const w = textWidth(p.name, LABEL_SIZE, p.front ? 700 : 400);
      let best = null;
      for (const [dx, dy, anchor, r] of far ? FAR : NEAR) {
        const x = p.px + dx, y = p.py + dy + LABEL_SIZE * 0.35, x1 = anchor === "start" ? x : anchor === "end" ? x - w : x - w / 2;
        const box = { x1, y1: y - LABEL_SIZE + 1, x2: x1 + w, y2: y + 3 };
        if (box.x1 < L + 2 || box.x2 > W - 4 || box.y1 < 2 || box.y2 > H - B + 4 || hits(box)) continue;
        if (!far && pts.some((o) => o !== p && gap(o, box) < gap(p, box))) continue;
        const cost = far ? r + 60 * crossed(p, x, y - 4) : 0;
        if (!best || cost < best.cost) best = { cost, box, label: { x, y, x1, far } };
        if (!far) break;
      }
      if (best) { boxes.push(best.box); p.label = best.label; }
    }
  }
}
