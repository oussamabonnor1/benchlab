// What a model needed in one run, for the run's own page and for comparing two runs.
import { fmtDur, fmtTps } from "./core.js";

const whole = (unit) => (v) => Math.round(v) + unit;
// of: its value (null: not measured), show: as text.
// Only for those that say something when compared: total (how several models add up), better (1: more is better, -1: less is, 0: neither),
// perQuestion (it grows with the number of questions; showEach is then one question's share as text), counted (a number of answers, so the change is one too, not a percentage).
export const USAGE = [
  { label: "Duration", of: (m) => m.speed.time_taken || null, show: fmtDur, about: "Answering, without loading the model", total: "sum", better: -1, perQuestion: true, showEach: (s) => s.toFixed(1) + "s" },
  { label: "Answers", of: (m) => m.speed.items, show: String },
  { label: "Wrong", of: (m) => m.speed.wrong, show: String, about: "Answers that scored nothing", total: "sum", better: -1, perQuestion: true, showEach: (part) => Math.round(part * 100) + "%", counted: true },
  { label: "Partly right", of: (m) => m.speed.partly, show: String },
  { label: "Errors", of: (m) => m.speed.errors, show: String, about: "Questions the server failed to answer. They don't count in the scores." },
  { label: "Speed", of: (m) => m.speed.tokens_per_sec, show: fmtTps, total: "mean", better: 1 },
  { label: "Per answer", of: (m) => m.speed.median_latency, show: (s) => s.toFixed(1) + "s", about: "Median seconds per answer", total: "mean", better: -1 },
  { label: "Load time", of: (m) => m.info.load_seconds, show: whole("s") },
  { label: "Context", of: (m) => m.info.context_length, show: (n) => n.toLocaleString(), about: "The context size the model was loaded with, in tokens. It should be the same for every model, or their speeds don't compare.", total: "max", better: 0 },
  { label: "GPU memory", of: (m) => m.info.gpu_peak_mem_mb || null, show: (mb) => (mb / 1024).toFixed(1) + " GB", about: "The highest it got, for the whole GPU (includes anything else using it)", total: "max", better: 0 },
  { label: "GPU use", of: (m) => m.info.gpu_avg_util, show: whole("%"), about: "Average while answering. Low means the CPU did most of the work.", total: "mean", better: 0 },
  { label: "Energy", of: (m) => m.info.gpu_energy_wh || null, show: whole(" Wh"), about: "Used by the GPU", total: "sum", better: -1, perQuestion: true, showEach: (wh) => Math.round(wh * 1000) + " mWh" },
];
