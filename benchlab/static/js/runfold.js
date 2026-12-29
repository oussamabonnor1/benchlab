// Runs of the same model on the same questions are one row in the list of runs, which opens to show each of them.
import { CFG } from "./core.js";
import { resumable } from "./ui.js";

const QUANT = /[\s:](\S*\bI?Q\d\w*|MXFP\d+|(?:BF|FP?)(?:16|32)|SQ-\d+|Gyro-[SM]|Ultra|Compact|Balanced)$/i;
// Servers name one model differently: "unsloth/Qwen4-35B-A3B-GGUF" is "Qwen Qwen4-35B-A3B UD-Q4_K_XL" in Strata
function modelKey({ model, info }) {
  const quant = info?.gguf_variant || QUANT.exec(model)?.[1] || "";
  const name = model.replace(QUANT, "").split("/").pop().replace(/[-_.]gguf$/i, "");
  const words = name.split(/\s+/).filter((w) => /^[a-z].*-/i.test(w));      // the file's own name, after its maker's
  return `${words.pop() || name} ${quant}`.toLowerCase();
}
function testsOf({ profile, config = {} }) {
  const counts = CFG.profiles[profile]?.counts || {}, own = config.overrides || {};
  return (config.benchmarks || Object.keys(counts)).map((k) => `${k}:${own[k] ?? counts[k]}`).sort();
}
const foldKey = (r) => JSON.stringify([r.profile, r.thinking, r.seed, r.config?.temperature || 0, testsOf(r), r.models.map(modelKey).sort()]);

// [[run], [run, run], ...] in the order of the list. A run that isn't finished, or has questions to retry, stays on its own
export function foldRuns(runs) {
  const folds = new Map();
  for (const r of runs) {
    const key = r.status === "done" && r.seed != null && !resumable(r) ? foldKey(r) : r.id;
    folds.set(key, [...(folds.get(key) || []), r]);
  }
  return [...folds.values()];
}
