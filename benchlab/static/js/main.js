// Starts the page: says which function loads each tab, then opens the first page.
import { $, api, CFG, reloadConfig } from "./core.js";
import { ICONS, toast } from "./ui.js";
import { startPages } from "./nav.js";
import { loadLeaderboard } from "./leaderboard.js";
import { loadNewRun } from "./newrun.js";
import { pollLive } from "./live.js";
import { loadRuns } from "./history.js";
import { loadBenchmarks } from "./benchmarks.js";
import { loadSettings, syncTheme } from "./settings.js";
import { loadAbout } from "./about.js";

// Any failed click or request shows a message instead of silently doing nothing
addEventListener("unhandledrejection", (e) => toast(e.reason?.message || String(e.reason), "bad"));
addEventListener("error", (e) => toast("Something went wrong: " + e.message, "bad"));

syncTheme();
await reloadConfig();
$("#restart").classList.toggle("hidden", CFG.outdated === false);      // an old program doesn't say
$("#restart-go").classList.toggle("hidden", !CFG.can_restart);
$("#restart-how").classList.toggle("hidden", !!CFG.can_restart);
$("#restart-go").onclick = async ({ target: button }) => {
  button.disabled = true;
  button.textContent = "Restarting…";
  try {
    await api("/api/restart", { method: "POST" });
    for (let i = 0; i < 60; i++) {
      await new Promise((r) => setTimeout(r, 500));
      const now = await api("/api/config").catch(() => null);       // not there while it restarts
      if (now?.outdated === false) return location.reload();
    }
    throw new Error("Bench Lab didn't come back. Look at the terminal it runs in.");
  } catch (e) {
    toast(e.message, "bad");
    button.disabled = false;
    button.innerHTML = `${ICONS.rerun}Restart now`;
  }
};
startPages({ leaderboard: loadLeaderboard, newrun: loadNewRun, live: pollLive, runs: loadRuns, about: loadBenchmarks, settings: loadSettings, info: loadAbout });
pollLive();
