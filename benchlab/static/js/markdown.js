// Markdown the way people read it: bold, lists, tables, formulas. Made for looking at what a model was asked and what it wrote,
// so it never changes more than the looks: lists keep the numbers they were given, a line break stays one, pictures and HTML
// stay text, and what isn't clearly markdown (money, __init__, 2 * 3) is left alone.
import { esc } from "./core.js";
import { formula } from "./formula.js";

const KEPT = /\uE000(\d+)\uE001/g;       // the place of a formula or piece of code that is already done
const ENVIRONMENT = /^\\begin\{((?:align|gather|equation|eqnarray|multline)\*?)\}[^]*?\\end\{\1\}/;
const SENTENCE = /(?:^|[\s,.])[A-Za-z]{3,} +[A-Za-z]{2,}/;
// A literal \n is a line break, but not when it starts the name of a sign (\neq) or stands in quotes ("\n")
const COMMAND = /^\\n(?:e|eq|eg|u|i|ot|otin|abla|mid|parallel|exists|earrow|warrow|atural|onumber|otag|olimits)(?![a-z])/;

// ... nor in a pattern ([^\n]) or a folder (C:\Users\nick)
const inName = (before, rest) => /\[\^$/.test(before) || (/^\\n[a-z]/.test(rest) && /(?<![A-Za-z])[A-Za-z]:\\\S*$/.test(before))
  || (/^\\n[a-z]\w*\\(?!n)\w/.test(rest) && /(?<![A-Za-z])[A-Za-z]:$/.test(before));

// $...$ is a formula, unless it's money ("$5 now and $6 later") or names in a program ("$HOME/$USER", "${a}-${b}")
function dollars(text) {
  const [, inside, after] = /^\$((?:\\[^]|[^$\\])+)\$(?![\d{])((?!(?:th|st|nd|rd|s)\b)[A-Za-z_])?/.exec(text) || [];
  if (after && !/^(?:[A-Za-z]|[\d.,]+)$|[\\^]/.test(inside)) return null;      // $10$km is one, $HOME/$USER isn't
  if (!inside || /^[\s)]|^\{\w+\}(?![\^_]|$)|\s$|\n\s*\n/.test(inside)) return null;
  return SENTENCE.test(inside.replace(/\\[a-z]+\*?\s*\{[^{}]*\}/gi, "").replace(/\\[a-z]+/gi, "")) ? null : inside;
}

// Takes out what must not be read as markdown: code, formulas, escaped marks
function takeOut(text, done) {
  const keep = (html) => `\uE000${done.push(html) - 1}\uE001`;
  const written = (source) => keep(`<span class="md-as-is">${esc(source)}</span>`);
  let out = "";
  for (let i = 0; i < text.length;) {
    const next = text.slice(i).search(/[`$\\<]/);
    if (next < 0) { out += text.slice(i); break; }
    out += text.slice(i, i + next);
    i += next;
    const rest = text.slice(i);
    let m;
    if ((m = /^(`+)(?!`)([^]*?[^`])\1(?!`)/.exec(rest)) && !/\n\s*\n/.test(m[2])) out += keep(`<code>${esc(m[2].replace(/^ (.*[^ ].*) $/, "$1"))}</code>`);
    else if ((m = /^`+/.exec(rest))) out += m[0];
    else if ((m = /^\$\$([^]+?)\$\$/.exec(rest) || /^\\\[([^]+?)\\\]/.exec(rest)) && m[1].trim()) { const math = formula(m[1], true); out += math ? keep(math) : written(m[0]); }
    else if ((m = ENVIRONMENT.exec(rest))) { const math = formula(m[0], true); out += math ? keep(math) : written(m[0]); }
    else if ((m = /^\\\(([^]+?)\\\)/.exec(rest))) { const math = formula(m[1]); out += math ? keep(math) : written(m[0]); }
    else if (rest[0] === "$") {
      const inside = dollars(rest);
      m = [inside == null ? "$" : `$${inside}$`];
      const math = inside != null && formula(inside);
      out += inside == null ? "$" : math ? keep(math) : written(m[0]);
    } else if ((m = /^<br ?\/?>/i.exec(rest))) out += "\n";
    else if (rest.startsWith("\\n") && !COMMAND.test(rest) && !inName(text.slice(Math.max(0, i - 200), i), rest) && !/["'`]/.test(rest[2] || "") && !/(?:^|[^\w)])["'`]$/.test(text.slice(Math.max(0, i - 2), i))) { m = ["\\n"]; out += "\n"; }
    else if ((m = /^\\([*_#$`~])/.exec(rest))) out += keep(esc(m[1]));
    else { m = [rest[0]]; out += rest[0]; }
    i += m[0].length;
  }
  return out;
}

const MARKS = [
  [/(?<![\w*)])\*\*\*(?=[^\s*])([^]*?[^\s*])\*\*\*(?!\*)/g, "<b><i>$1</i></b>"],
  [/(?<![\w*)])\*\*(?=[^\s*])([^]*?[^\s])\*\*(?!\*)/g, "<b>$1</b>"],
  [/(?<![\w*)\\])\*(?=[^\s*])([^*\n]*[^\s*])\*(?![\w*])/g, "<i>$1</i>"],
  [/(?<![\w~])~~(?=\S)([^~\n]*\S)~~(?![\w~])/g, "<s>$1</s>"],
  [/(?<![!\w\]])\[([^\][\n]+)\]\((https?:\/\/[^\s()<>"&\uE000]+)\)/g, '<a href="$2" title="$2" target="_blank" rel="noopener noreferrer">$1</a>'],
];
const inline = (text) => MARKS.reduce((html, [find, into]) => html.replace(find, into), esc(text));

const HEADING = /^ {0,3}(#{1,6})\s+(.*)$/, RULE = /^ {0,3}(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/, QUOTE = /^ {0,3}>(?!>) ?/;
const ITEM = /^(\s*)([-*+•]|\d{1,9}[.)])\s+(?=\S)/, EDGE = /^\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?$/;
const cellsOf = (line) => line.trim().replace(/^\||\|$/g, "").split(/(?<!\\)\|/).map((c) => c.trim().replace(/\\\|/g, "|"));
const DEEPEST = 20;      // quotes in quotes; a model that got stuck can write thousands
export const plainly = (text) => `<div class="as-is">${esc(text)}</div>`;
const wide = (space) => space.replace(/\t/g, "    ").length;

// One piece of html for every heading, paragraph, item, table...
function blocks(lines, depth = 0) {
  if (depth > DEEPEST) return [plainly(lines.join("\n"))];
  const out = [], starts = (line, after) => !line.trim() || HEADING.test(line) || RULE.test(line) || QUOTE.test(line) || ITEM.test(line) || isTable(line, after);
  const isTable = (line, after) => line.includes("|") && after?.includes("|") && EDGE.test(after.trim()) && cellsOf(line).length === cellsOf(after).length;
  for (let i = 0; i < lines.length;) {
    const line = lines[i];
    let m;
    if (!line.trim()) i++;
    else if ((m = HEADING.exec(line))) { out.push(`<div class="md-h ${m[1].length < 3 ? "big" : ""}">${inline(m[2].trimEnd().replace(/(^|\s)#+$/, "").trimEnd())}</div>`); i++; }
    else if (RULE.test(line)) { out.push("<hr>"); i++; }
    else if (isTable(line, lines[i + 1])) {
      const head = cellsOf(line), rows = [];
      for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i++) rows.push(cellsOf(lines[i]));
      const tr = (cells, tag) => `<tr>${cells.map((c) => `<${tag}>${inline(c)}</${tag}>`).join("")}</tr>`;
      out.push(`<table class="md-table"><thead>${tr(head, "th")}</thead><tbody>${rows.map((r) => tr(r, "td")).join("")}</tbody></table>`);
    } else if (QUOTE.test(line)) {
      const quoted = [];
      for (; i < lines.length && QUOTE.test(lines[i]); i++) quoted.push(lines[i].replace(QUOTE, ""));
      out.push(`<blockquote>${blocks(quoted, depth + 1).join("")}</blockquote>`);
    } else {
      m = ITEM.exec(line);
      const said = [m ? line.slice(m[0].length) : line];
      for (i++; i < lines.length && !starts(lines[i], lines[i + 1]); i++) said.push(m ? lines[i].trimStart() : lines[i]);
      const text = inline(said.join("\n").trimEnd());
      out.push(m ? `<div class="md-li" style="--in:${Math.min(8, Math.round(wide(m[1]) / 2))}"><span>${/\d/.test(m[2]) ? m[2] : "•"}</span><div>${text}</div></div>` : `<div class="md-p">${text}</div>`);
    }
  }
  return out;
}

export function markdown(text) {
  if (/[\uE000\uE001]/.test(text)) return [plainly(text)];
  const done = [], put = (html) => html.replace(KEPT, (_, i) => put(done[i]));
  return blocks(takeOut(text, done).split("\n")).map(put);
}
