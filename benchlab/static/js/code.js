// What a model was asked and what it wrote, the way people read it: code between ``` marks in a box with colours and a Copy
// button, the rest as markdown.
import { $, esc } from "./core.js";
import { markdown, plainly } from "./markdown.js";
import { ICONS, toast } from "./ui.js";

const ALIAS = { js: "javascript", jsx: "javascript", mjs: "javascript", ts: "javascript", typescript: "javascript", tsx: "javascript", node: "javascript",
  py: "python", python3: "python", golang: "go", rs: "rust", ex: "elixir", exs: "elixir", htm: "html", xml: "html", svg: "html", json5: "json", jsonc: "json" };
const WORDS = {
  python: "and as assert async await break case class continue def del elif else except finally for from global if import in is lambda match nonlocal not or pass raise return try while with yield",
  javascript: "async await break case catch class const continue default delete do else export extends finally for from function get if import in instanceof interface let new of return set static super switch this throw try type typeof var void while with yield",
  go: "break case chan const continue default defer else fallthrough for func go goto if import interface map package range return select struct switch type var",
  rust: "as async await break const continue crate dyn else enum extern fn for if impl in let loop match mod move mut pub ref return self Self static struct super trait type unsafe use where while",
  elixir: "after and case catch cond def defmodule defp defstruct do else end fn for if import in not or quote raise receive require rescue try unless unquote use when with alias",
  json: "", css: "",
};
const VALUES = new Set("true false True False null undefined nil None NaN Infinity".split(" "));
const HASH = "#.*", SLASH = "\\/\\/.*|\\/\\*[^]*?(?:\\*\\/|$)", DOUBLE = '"(?:\\\\.|[^"\\\\\\n])*"?', SINGLE = "'(?:\\\\.|[^'\\\\\\n])*'?";
const TRIPLE = '"""[^]*?(?:"""|$)', TICKS = "`(?:\\\\[^]|[^`\\\\])*`?";
// language: [comments, texts, words]
const PARTS = {
  python: [HASH, `[rbfuRBFU]{0,2}(?:${TRIPLE}|'''[^]*?(?:'''|$)|${DOUBLE}|${SINGLE})`],
  javascript: [SLASH, `${DOUBLE}|${SINGLE}|${TICKS}`],
  go: [SLASH, `${DOUBLE}|\`[^\`]*\`?|'(?:\\\\.[^'\\n]*|[^'\\\\\\n])'`],
  rust: [SLASH, `b?${DOUBLE}|b?'(?:\\\\[^'\\n]*|[^'\\\\\\n])'`],
  elixir: [HASH, `${TRIPLE}|${DOUBLE}|${SINGLE}`, ":[A-Za-z_]\\w*|@[a-z_]\\w*|"],
  json: ["(?!)", DOUBLE],
  css: ["\\/\\*[^]*?(?:\\*\\/|$)", `${DOUBLE}|${SINGLE}`],
};
const known = Object.fromEntries(Object.entries(PARTS).map(([lang, [comment, text, extra = ""]]) => [lang, {
  words: new Set(WORDS[lang].split(" ")),
  find: new RegExp(`(${comment})|(${text})|(\\b\\d[\\w.]*)|(${extra}[A-Za-z_$][\\w$]*[!?]?)`, "g") }]));
const paint = (kind, text) => (kind ? `<span class="c-${kind}">${esc(text)}</span>` : esc(text));

function colour(text, lang) {
  const { words, find } = known[lang];
  let out = "", at = 0;
  for (const m of text.matchAll(find)) {
    const [all, comment, string, number, word] = m, end = m.index + all.length;
    const kind = comment ? "comment" : string ? (lang === "json" && /^\s*:/.test(text.slice(end, end + 20)) ? "name" : "text") : number || VALUES.has(word) ? "value"
      : words.has(word) ? "word" : /^[:@]/.test(word) ? "value" : text[end] === "(" || (lang === "rust" && word.endsWith("!")) ? "name" : "";
    out += esc(text.slice(at, m.index)) + paint(kind, all);
    at = end;
  }
  return out + esc(text.slice(at));
}
// Tags, with the script and style inside them in their own colours
function colourHtml(text) {
  let out = "", at = 0;
  for (const m of text.matchAll(/(<!--[^]*?(?:-->|$))|(<\/?[A-Za-z][\w-]*)((?:"[^"]*"|'[^']*'|[^"'>])*)(>?)/g)) {
    if (m.index < at) continue;      // it was part of a script
    out += esc(text.slice(at, m.index));
    at = m.index + m[0].length;
    if (m[1]) { out += paint("comment", m[1]); continue; }
    out += paint("word", m[2]) + m[3].split(/("[^"]*"|'[^']*')/).map((x, i) => paint(i % 2 ? "text" : "", x)).join("") + paint("word", m[4]);
    const inner = /^<(script|style)$/i.exec(m[2])?.[1].toLowerCase();
    if (!inner || !m[4]) continue;
    const close = text.toLowerCase().indexOf(`</${inner}`, at), end = close < 0 ? text.length : close;
    out += /json|importmap/i.test(m[3]) ? colour(text.slice(at, end), "json") : colour(text.slice(at, end), inner === "script" ? "javascript" : "css");
    at = end;
  }
  return out + esc(text.slice(at));
}
const HUGE = 200_000;      // characters: more than that is shown without colours
export function codeHtml(text, name = "") {
  const lang = ALIAS[name.toLowerCase()] || name.toLowerCase();
  if (text.length > HUGE) return esc(text);
  return lang === "html" ? colourHtml(text) : Object.hasOwn(known, lang) ? colour(text, lang) : esc(text);
}

const isLanguage = (name) => { const lang = name.toLowerCase(); return !lang || Object.hasOwn(ALIAS, lang) || Object.hasOwn(known, lang) || /^(html|bash|sh|shell|text|txt|sql|yaml|toml|c|cpp|c\+\+|java|ruby|php)$/.test(lang); };
// What stands beside the opening marks: a language, but some models put code there too
const COMMAND = /^(?:[=-]|[\w./-]+\.\w+(?:\s|$)|(?:build|run|test|mod|get|install|fmt|vet)\b)/, SETTINGS = /^(?:\{[\d,\s-]*\}|[\w-]+=(?:"[^"]*"|'[^']*')|\s)+$/;
function firstLine(said) {
  const [lang] = /^[\w+#.-]*/.exec(said), more = said.slice(lang.length).trim();
  if (!more || SETTINGS.test(more)) return { lang, code: "" };                    // js title="app.js" {1,3}
  return { lang, code: isLanguage(lang) && !COMMAND.test(more) ? more : said };      // "python main.py" and "c = 5" keep their first word
}
// A text cut into [is it code, text, language]. Code that isn't finished yet runs to the end.
export function pieces(text) {
  const out = [];
  let open = null, lines = [];
  const add = (code) => { if (code || lines.some((l) => l.trim())) out.push([code, lines.join("\n"), open?.lang || ""]); lines = []; };
  for (const line of String(text ?? "").split("\n")) {
    const mark = /^\s*(`{3,}(?!`)|~{3,}(?!~))(.*)$/.exec(line), said = mark?.[2].trim() ?? "";
    if (!open && mark && !said.includes("`")) {
      add(false);
      const { lang, code } = firstLine(said);
      open = { mark: mark[1], lang };
      if (code) lines.push(code);
    } else if (open && mark && !said && mark[1].startsWith(open.mark)) {
      if (!lines.length && !isLanguage(open.lang)) lines.push(open.lang);      // a word between marks and nothing else
      add(true);
      open = null;
    }
    else lines.push(line);
  }
  add(!!open);
  return out;
}
const box = (text, lang) => `<div class="code-box"><button class="code-copy" type="button">${ICONS.copy}Copy</button><pre><code>${codeHtml(text, lang)}</code></pre></div>`;
const DRAWING = /(\[asy\][^]*?(?:\[\/asy\]|$))/;      // the code of a drawing, in questions of MATH-500
const LINE_ENDS = /\r\n?|[\u2028\u2029]/g;
const draw = (text) => pieces(text).flatMap(([code, inside, lang]) => (code ? [box(inside, lang)]
  : inside.split(DRAWING).flatMap((part, i) => (i % 2 ? [box(part, "")] : markdown(part)))));
// Whatever a model comes up with, there is always something to read
function htmls(text) {
  try { return draw(String(text ?? "").replace(LINE_ENDS, "\n")); } catch { return [plainly(text)]; }
}
export const richText = (text) => `<div class="md">${htmls(text).join("")}</div>`;

const onlyText = (el) => (el?.className === "md-p" && el.childNodes.length === 1 && el.firstChild.nodeType === 3 ? el.firstChild : null);
// The same for a text that is still growing: only what changed is drawn again, so a selection above it stays
export function fillText(el, text) {
  const now = htmls(text);
  const old = el.pieces || [];
  now.forEach((html, i) => {
    if (old[i] === html) return;
    const made = document.createElement("template"), before = el.children[i];
    made.innerHTML = html;
    const words = onlyText(before), more = onlyText(made.content.firstElementChild);
    if (words && more && more.data.startsWith(words.data)) words.appendData(more.data.slice(words.data.length));      // keeps what you selected
    else if (before) before.replaceWith(made.content);
    else el.append(made.content);
  });
  while (el.children.length > now.length) el.lastElementChild.remove();
  el.pieces = now;
}

document.addEventListener("click", async (e) => {
  const button = e.target.closest?.(".code-copy");
  if (!button) return;
  try {
    await navigator.clipboard.writeText($("code", button.parentElement).textContent);
    button.innerHTML = `${ICONS.check}Copied`;
    setTimeout(() => (button.innerHTML = `${ICONS.copy}Copy`), 1400);
  } catch { toast("Couldn't copy - select the code instead"); }
});
