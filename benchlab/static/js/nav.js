// Moving between pages. main.js says which function loads each page, so pages can open each other without importing each other.
import { $$ } from "./core.js";
import { closeDrawer, closeFull } from "./ui.js";

const TITLES = { newrun: "New run", live: "Live", runs: "Runs", about: "Benchmarks", settings: "Settings", info: "About" };
let loaders = {};
let current = "leaderboard";

export const onPage = (tab) => current === tab;
// Load the page again if it's one of these and it's on screen
export const refreshPage = (...tabs) => (tabs.includes(current) ? loaders[current]({}) : undefined);

const scrollToId = (id) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

// Every page has its own address, so reloading stays on it and Back works: #/runs, or #/runs/4 for one run (4-3: two compared)
const PATHS = { leaderboard: "", newrun: "new-run", live: "live", runs: "runs", about: "benchmarks", settings: "settings", info: "about" };
export function setAddress(tab, run, replace = false) {
  const hash = PATHS[tab] && `#/${PATHS[tab]}${run ? `/${run}` : ""}`;
  if (hash !== location.hash) history[replace ? "replaceState" : "pushState"](null, "", hash || location.pathname);
}
function fromAddress() {
  const [, path, run] = /^#\/([a-z-]+)(?:\/(\d+(?:-\d+)?))?$/.exec(location.hash) || [];
  const tab = Object.keys(PATHS).find((k) => PATHS[k] === path) || "leaderboard";
  return [tab, tab === "runs" && run ? { run } : {}];
}

// opts.section: the part of the page to scroll to. Everything else in opts goes to the page itself.
export function go(tab, { section, ...opts } = {}) {
  setAddress(tab, opts.run);
  show(tab, opts, section);
}
function show(tab, opts, section) {
  current = tab;
  $$("#tabs button").forEach((b) => { b.classList.toggle("active", b.dataset.tab === tab); b.ariaCurrent = b.dataset.tab === tab ? "page" : null; });
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + tab));
  closeFull(); closeDrawer();
  document.title = TITLES[tab] ? `${TITLES[tab]} · Bench Lab` : "Bench Lab";
  const loaded = loaders[tab]?.(opts);
  if (section) Promise.resolve(loaded).then(() => scrollToId(section));
  else scrollTo({ top: 0 });
}
show(...fromAddress());     // before the settings are in, this only switches
addEventListener("popstate", () => show(...fromAddress()));

export function startPages(pages) {
  loaders = pages;
  const [tab, opts] = fromAddress();
  setAddress(tab, opts.run, true);        // an address that isn't a page becomes the leaderboard's
  show(tab, opts);
}

$$("#tabs button").forEach((b) => (b.onclick = () => go(b.dataset.tab)));
document.addEventListener("click", (e) => {
  const link = e.target.closest("[data-goto], [data-jump]");
  if (!link) return;
  e.preventDefault();
  if (link.dataset.goto) go(link.dataset.goto, { section: link.dataset.section });
  else scrollToId(link.dataset.jump);
});
