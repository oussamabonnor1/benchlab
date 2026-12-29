// The logo of a model's maker, beside its name everywhere. A model that someone else changed (uncensored, say) also gets that
// publisher's first letter on the corner. An unknown maker gets its first letter only. Model servers have their logo too.
import { CFG, esc, shortName } from "./core.js";
import { tip } from "./ui.js";

// [picture in static/logos, maker, words in the model's name, accounts it publishes under]. The first word in a name decides:
// DeepSeek-R1-Distill-Qwen is DeepSeek's.
const MAKERS = [
  ["google", "Google", "gemma|gemini|paligemma|codegemma|medgemma", "google"],
  ["qwen", "Qwen (Alibaba)", "qwen|qwq|qvq", "qwen|alibaba"],
  ["openai", "OpenAI", "gpt-?oss|gpt", "openai"],
  ["meta", "Meta", "llama|codellama|muse|meta", "meta-llama|meta|facebook"],
  ["mistral", "Mistral", "mistral|mixtral|ministral|magistral|devstral|codestral|pixtral|voxtral|mathstral", "mistralai"],
  ["deepseek", "DeepSeek", "deepseek", "deepseek-ai"],
  ["microsoft", "Microsoft", "phi|wizardlm|bitnet", "microsoft"],
  ["nvidia", "NVIDIA", "nemotron|nvidia|minitron", "nvidia"],
  ["minimax", "MiniMax", "minimax", "minimaxai"],
  ["zai", "Z.ai", "glm|chatglm|codegeex", "zai-org|thudm"],
  ["kimi", "Moonshot AI", "kimi|moonlight", "moonshotai"],
  ["ibm", "IBM", "granite", "ibm-granite|ibm"],
  ["cohere", "Cohere", "command|aya|c4ai|cohere", "coherelabs|cohereforai"],
  ["baidu", "Baidu", "ernie", "baidu"],
  ["bytedance", "ByteDance", "seed|bytedance", "bytedance-seed|bytedance"],
  ["hunyuan", "Tencent", "hunyuan|hy", "tencent"],
  ["huggingface", "Hugging Face", "smollm|smolvlm|zephyr", "huggingfacetb|huggingfaceh4"],
  ["liquid", "Liquid AI", "lfm", "liquidai"],
  ["ai21", "AI21", "jamba", "ai21labs"],
  ["grok", "xAI", "grok", "xai-org"],
  ["nousresearch", "Nous Research", "hermes|nous|deephermes", "nousresearch"],
  ["stepfun", "StepFun", "step|stepfun", "stepfun-ai"],
  ["internlm", "Shanghai AI Lab", "internlm|internvl|intern", "internlm|opengvlab"],
  ["yi", "01.AI", "yi", "01-ai"],
  ["tii", "TII", "falcon", "tiiuae"],
  ["ai2", "Ai2", "olmo|olmoe|molmo|tulu", "allenai"],
  ["lg", "LG", "exaone", "lgai-exaone"],
  ["upstage", "Upstage", "solar", "upstage"],
  ["inkling", "Thinking Machines", "inkling", "thinkingmachines"],
].map(([file, name, words, homes]) => ({ file, name, words: new RegExp(`(?<![a-z])(?:${words})(?![a-z])`, "i"), homes: homes.split("|") }));
// One colour, so they take the colour of the text
const PLAIN = new Set(["ai21", "grok", "ibm", "inkling", "kimi", "liquid", "llamacpp", "lmstudio", "nousresearch", "ollama", "openai", "server", "yi", "zai"]);
// They repackage models without changing them
const PACKERS = new Set(["unsloth", "lmstudio-community", "ggml-org", "bartowski", "mradermacher", "thebloke", "maziyarpanahi", "mlx-community", "quantfactory", "library", "koboldcpp"]);
const CHANGED = /uncensored|abliterat|heretic|decensor|unfiltered|jailbr/i;

// Who made a model, and who changed it: {maker, by}
export function madeBy(model) {
  const file = /^([/.~\\]|[A-Za-z]:[/\\])|\.gguf$/i.test(model);      // where a file is says nothing about who made it
  const parts = (file ? model : model.split(":")[0]).split(/[/\\]/), name = parts.pop(), by = (!file && parts.pop()) || "";
  let maker = null, first = Infinity;
  for (const m of MAKERS) { const at = name.search(m.words); if (at >= 0 && at < first) { first = at; maker = m; } }
  const home = by.toLowerCase(), untouched = !by || PACKERS.has(home) || maker?.homes.includes(home);
  return { maker, name, publisher: by, by: maker && by && (!untouched || CHANGED.test(name)) ? by : "" };
}

export function modelLogo(model) {
  const { maker, name, publisher, by } = madeBy(model), letter = (s) => (s.match(/[\p{L}\p{N}]/u)?.[0] || "?").toUpperCase();
  if (!maker) return `<span class="mlogo" aria-hidden="true"><i class="mlogo-letter" data-l="${esc(letter(PACKERS.has(publisher.toLowerCase()) ? name : publisher || name))}"></i></span>`;
  return `<span class="mlogo" aria-hidden="true" ${by ? `data-by="${esc(letter(by))}"` : ""} ${tip(by ? `${maker.name}, changed by ${by}` : maker.name)}>${drawing(maker.file)}</span>`;
}
function drawing(file) {
  const url = `/static/logos/${file}.svg`;
  return PLAIN.has(file) ? `<i class="mlogo-plain" style="--logo: url(${url})"></i>` : `<img src="${url}" alt="">`;
}

// [picture in static/logos, app, words in the name the user gave it]
const SERVERS = [
  ["unsloth", "Unsloth Studio", /sloth/i],
  ["ollama", "Ollama", /ollama/i],
  ["lmstudio", "LM Studio", /lm[ ._-]?studio/i],
  ["llamacpp", "llama.cpp", /llama[ ._-]?(cpp|server)/i],
  ["vllm", "vLLM", /vllm/i],
  ["server", "Strata", /strata/i],
];
// Several apps are "OpenAI-compatible": the name says which, or LM Studio's own port. A run keeps only its server's name.
export function serverApp({ name = "", kind, base_url: url = "" }) {
  const [file, app] = SERVERS.find(([k]) => k === kind) || SERVERS.find(([, , words]) => words.test(name)) || (/:1234(\/|$)/.test(url) ? SERVERS[2] : ["server", "Another server"]);
  return { file, app };
}
export function serverLogo(server) {
  const { file, app } = serverApp(typeof server === "string" ? CFG.backends.find((b) => b.name === server) || { name: server } : server);
  return `<span class="mlogo" aria-hidden="true" ${tip(app)}>${drawing(file)}</span>`;
}

export const nameHtml = (model, backend, max) => modelLogo(model) + esc(shortName(model, backend, max));
// The first of them, and how many more there are
export const namesHtml = (models, backend, max) => models.slice(0, 1).map((m) => `<span class="mname-in">${nameHtml(m, backend, max)}</span>`).join("") + (models.length > 1 ? ` +${models.length - 1}` : "");
