// Theme, primary colour and table colours. A plain script in <head>, so they apply before the page paints (no flash).
// They are stored in this browser only; settings.js saves them and fires "benchlab:look" to apply them again.
(() => {
  // Until December 2026 this app was called localbench: what was chosen then is kept
  for (const old of Object.keys(localStorage).filter((k) => k.startsWith("localbench."))) {
    const key = old.replace("localbench", "benchlab");
    if (localStorage.getItem(key) === null) localStorage.setItem(key, localStorage.getItem(old));
    localStorage.removeItem(old);
  }

  const LOGO = "/static/logo.svg";

  // The tab icon follows the chosen colour: logo.svg with its two fallback colours swapped.
  async function setIcon(tile, ink) {
    const icon = document.getElementById("favicon");
    if (!tile) { icon.href = LOGO; return; }
    const svg = (await (await fetch(LOGO)).text())
      .replace(/var\(--accent,[^)]*\)/g, tile).replace(/var\(--accent-ink,[^)]*\)/g, ink);
    icon.href = "data:image/svg+xml," + encodeURIComponent(svg);
  }

  const isColour = (c) => /^#[0-9a-f]{6}$/i.test(c || "");
  // How bright a colour is, to pick dark or light text for it
  const brightness = (colour) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(colour.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };

  // Your own table colours, {dark: {red: "#..."}, light: {}}: heat.css falls back to its own for the rest
  function applyTableColours(root) {
    let mine = {};
    try { mine = JSON.parse(localStorage.getItem("benchlab.heat")) || {}; } catch { /* unreadable: the usual colours */ }
    for (const theme of ["light", "dark"]) for (const name of ["best", "good", "amber", "red"]) {
      const colour = mine[theme]?.[name], on = isColour(colour);
      root.style.setProperty(`--${name}-${theme}`, on ? colour : "");
      root.style.setProperty(`--${name}-ink-${theme}`, on ? (brightness(colour) > 0.2 ? "#111111" : "#ffffff") : "");
    }
  }

  function applyLook() {
    const root = document.documentElement;
    applyTableColours(root);
    const theme = localStorage.getItem("benchlab.theme") || "system";
    if (theme === "system") delete root.dataset.theme; else root.dataset.theme = theme;

    const accent = localStorage.getItem("benchlab.accent");
    if (!isColour(accent)) {
      ["--accent", "--accent-ink"].forEach((v) => root.style.removeProperty(v));
      setIcon(null);
      return;
    }
    const ink = brightness(accent) > 0.45 ? "#111111" : "#ffffff"; // dark text on light colours
    root.style.setProperty("--accent", accent);
    root.style.setProperty("--accent-ink", ink);
    setIcon(accent, ink).catch(() => {});
  }

  addEventListener("benchlab:look", applyLook);
  applyLook();
})();
