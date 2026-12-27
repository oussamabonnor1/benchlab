// The computer a run was made on, in short names.
// A hardware object is {gpu, gpu_memory_gb, cpu, ram_gb, os, label}; any part may be missing.

// "NVIDIA GeForce RTX 4060 Ti" -> "RTX 4060 Ti", "Intel(R) Core(TM) i7-12700K CPU @ 3.60GHz" -> "i7-12700K"
const NOISE = [/\((?:R|TM|C)\)/gi, /@.*$/, /\bwith Radeon.*$/i, /\b\d+th Gen\b/i, /\b\d+-Core\b/i,
  /\b(?:NVIDIA|GeForce|AMD|Intel|Core|CPU|GPU|Processor|Graphics)\b/gi];
const shortPart = (name) => NOISE.reduce((s, junk) => s.replace(junk, " "), String(name ?? "")).replace(/\s+/g, " ").trim();
const gb = (n) => (n ? `${Math.round(n * 10) / 10} GB` : "");
const join = (parts, sep) => parts.filter(Boolean).join(sep);

const gpuName = (hw) => hw.gpu && join([shortPart(hw.gpu), gb(hw.gpu_memory_gb)], " ");
const cpuName = (hw) => shortPart(hw.cpu);

// "RTX 4060 Ti 8 GB · Ryzen 9 5950X · 64 GB"
export const hardwareLine = (hw) => join([gpuName(hw), cpuName(hw), gb(hw.ram_gb)], " · ");
// What sets its speed: the graphics card, if there is one
export const computerName = (hw) => (hw && (gpuName(hw) || cpuName(hw) || hw.label)) || "unknown";
// The same in two lines, with the name you gave it
export const computerLines = (hw) => (hw?.gpu ? [shortPart(hw.gpu), join([gb(hw.gpu_memory_gb), hw.label], " · ")]
  : [computerName(hw), hw?.cpu && hw.label ? hw.label : ""]);
export const computerTip = (hw) => (!hw ? "Not recorded for this run" : hardwareLine(hw)
  || "This model server is on another computer, which Bench Lab can't look inside. Describe it in Settings → Servers → Edit; new runs will show it.");
// [label, value] pairs for a run's details, without what isn't known
export const hardwareFacts = (hw = {}) => [["Graphics card", gpuName(hw)], ["Processor", cpuName(hw)],
  ["Memory", gb(hw.ram_gb)], ["System", hw.os]].filter(([, v]) => v);
