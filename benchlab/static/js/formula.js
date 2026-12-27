// Formulas written in LaTeX, as MathML: the browser draws those itself. A formula with anything unknown in it gives null,
// so it can be shown the way it was written instead of wrong.
import { esc } from "./core.js";

const table = (text) => Object.fromEntries(text.trim().split(/\s+/).map((pair) => pair.split("=")));
// Letters and signs that stand on their own
const LETTERS = table(`alpha=α beta=β gamma=γ delta=δ epsilon=ϵ varepsilon=ε zeta=ζ eta=η theta=θ vartheta=ϑ iota=ι kappa=κ lambda=λ mu=μ nu=ν xi=ξ
  pi=π varpi=ϖ rho=ρ varrho=ϱ sigma=σ varsigma=ς tau=τ upsilon=υ phi=ϕ varphi=φ chi=χ psi=ψ omega=ω Gamma=Γ Delta=Δ Theta=Θ Lambda=Λ Xi=Ξ Pi=Π Sigma=Σ
  Upsilon=Υ Phi=Φ Psi=Ψ Omega=Ω infty=∞ partial=∂ nabla=∇ emptyset=∅ varnothing=∅ hbar=ℏ ell=ℓ Re=ℜ Im=ℑ aleph=ℵ angle=∠ triangle=△ square=□ Box=□
  blacksquare=■ checkmark=✓ degree=° circ=∘ prime=′ bot=⊥ top=⊤ dagger=† ddagger=‡ star=⋆ ast=∗ bullet=∙ diamond=⋄ clubsuit=♣ spadesuit=♠ heartsuit=♡
  diamondsuit=♢ sharp=♯ flat=♭ natural=♮ dots=… ldots=… cdots=⋯ vdots=⋮ ddots=⋱ dotsc=… dotsb=⋯ euro=€ pounds=£ S=§ P=¶ copyright=©`);
const SIGNS = table(`times=× cdot=⋅ div=÷ pm=± mp=∓ le=≤ leq=≤ leqslant=≤ ge=≥ geq=≥ geqslant=≥ ne=≠ neq=≠ approx=≈ equiv=≡ sim=∼ simeq=≃ cong=≅ propto=∝ ll=≪
  gg=≫ lt=< gt=> in=∈ notin=∉ ni=∋ subset=⊂ supset=⊃ subseteq=⊆ supseteq=⊇ subsetneq=⊊ cap=∩ cup=∪ setminus=∖ backslash=∖ land=∧ wedge=∧ lor=∨ vee=∨ neg=¬
  lnot=¬ forall=∀ exists=∃ nexists=∄ therefore=∴ because=∵ to=→ rightarrow=→ longrightarrow=⟶ leftarrow=← gets=← longleftarrow=⟵ leftrightarrow=↔
  longleftrightarrow=⟷ Rightarrow=⇒ Longrightarrow=⟹ implies=⟹ Leftarrow=⇐ impliedby=⟸ Leftrightarrow=⇔ iff=⟺ Longleftrightarrow=⟺ mapsto=↦ longmapsto=⟼
  uparrow=↑ downarrow=↓ updownarrow=↕ Uparrow=⇑ Downarrow=⇓ nearrow=↗ searrow=↘ swarrow=↙ nwarrow=↖ hookrightarrow=↪ rightharpoonup=⇀ rightleftharpoons=⇌
  mid=∣ nmid=∤ parallel=∥ nparallel=∦ perp=⊥ oplus=⊕ ominus=⊖ otimes=⊗ odot=⊙ oslash=⊘ vdash=⊢ dashv=⊣ models=⊨ vDash=⊨ colon=: lfloor=⌊ rfloor=⌋ lceil=⌈
  rceil=⌉ langle=⟨ rangle=⟩ lvert=| rvert=| vert=| Vert=‖ lVert=‖ rVert=‖ lbrace={ rbrace=} lbrack=[ rbrack=] prec=≺ succ=≻ preceq=⪯ succeq=⪰ trianglelefteq=⊴
  triangleleft=◁ triangleright=▷ bigtriangleup=△ xor=⊻ veebar=⊻ asymp=≍ doteq=≐ amalg=⨿ wr=≀ lesssim=≲ gtrsim=≳`);
const BIG = table("sum=∑ prod=∏ coprod=∐ bigcup=⋃ bigcap=⋂ bigoplus=⨁ bigotimes=⨂ bigwedge=⋀ bigvee=⋁");
const INTEGRALS = table("int=∫ iint=∬ iiint=∭ oint=∮");
const NAMES = new Set(`sin cos tan cot sec csc sinh cosh tanh coth arcsin arccos arctan log ln lg exp det dim ker deg arg hom max min sup inf lim limsup
  liminf gcd lcm Pr`.split(/\s+/));
const UNDER = new Set("max min sup inf lim limsup liminf gcd det Pr".split(" "));       // what's under it goes below, not beside
const SPACES = { ",": .17, ":": .22, ">": .22, ";": .28, "!": 0, " ": .25, "~": .25, quad: 1, qquad: 2, enspace: .5, thinspace: .17, space: .25 };
const ACCENTS = table("bar=¯ overline=¯ hat=^ widehat=^ tilde=~ widetilde=~ vec=→ overrightarrow=→ overleftarrow=← overleftrightarrow=↔ dot=˙ ddot=¨ check=ˇ overbrace=⏞");
const STRETCHED = new Set("overline widehat widetilde overrightarrow overleftarrow overleftrightarrow overbrace".split(" "));
const UNDERS = table("underline=_ underbrace=⏟ underrightarrow=→");
const FONTS = { mathbb: "double-struck", mathcal: "script", mathscr: "script", mathfrak: "fraktur", mathbf: "bold", boldsymbol: "bold", bm: "bold", mathit: "italic", mathsf: "", mathtt: "" };
const TEXTS = new Set("text textbf textit textrm textsf texttt textnormal mathrm operatorname mbox hbox".split(" "));
const FENCES = { matrix: "", smallmatrix: "", pmatrix: "()", bmatrix: "[]", Bmatrix: "{}", vmatrix: "||", Vmatrix: "‖‖" };
const LINES = new Set("align aligned alignat split eqnarray gather gathered equation multline".split(" "));
const NOTHING = new Set("displaystyle textstyle scriptstyle limits nolimits nonumber notag big Big bigg Bigg bigl bigr Bigl Bigr biggl biggr Biggl Biggr bigm middle".split(" "));
const DEEPEST = 60;

const row = (parts) => (parts.length === 1 ? parts[0] : `<mrow>${parts.join("")}</mrow>`);
const mo = (sign, more = "") => `<mo${more}>${esc(sign)}</mo>`;
const words = (text) => `<mtext>${esc(text.replace(/\\([%$&#_{} ])/g, "$1").replace(/^ | $/g, " ").replace(/[{}]/g, ""))}</mtext>`;

class Reader {
  constructor(text) {
    this.tokens = text.match(/\\[A-Za-z]+\*?|\\[^]|\d(?:[\d.]*\d)?(?:,\d{3})*(?:\.\d+)?|\s+|[^]/g) || [];
    this.at = 0;
    this.depth = 0;
  }
  skip() { while (/^\s/.test(this.tokens[this.at] || "")) this.at++; }
  peek() { this.skip(); return this.tokens[this.at]; }
  next() { this.skip(); if (this.at >= this.tokens.length) throw new Error("it ends too early"); return this.tokens[this.at++]; }
  expect(token) { if (this.next() !== token) throw new Error(`no ${token}`); }
  // { ... } as it was written
  raw() {
    if (this.peek() !== "{") return this.next();
    let open = 0, out = "";
    do {
      const token = this.tokens[this.at++];
      if (token == null) throw new Error("no }");
      open += token === "{" ? 1 : token === "}" ? -1 : 0;
      out += token;
    } while (open);
    return out.slice(1, -1);
  }
  until(...ends) {
    if (++this.depth > DEEPEST) throw new Error("too deep");
    const out = [];
    while (this.peek() != null && !ends.includes(this.peek())) out.push(this.withScripts());
    this.depth--;
    return out;
  }
  group() {
    if (this.peek() !== "{") return this.one();
    this.next();
    const inside = row(this.until("}"));
    this.expect("}");
    return inside;
  }
  // \frac32 is 3 over 2
  digit() {
    const token = this.peek() || "";
    if (/^\d./.test(token)) this.tokens.splice(this.at, 1, token[0], token.slice(1));
    return this.group();
  }
  withScripts() {
    const name = (this.peek() || "").slice(1), below = Object.hasOwn(BIG, name) || UNDER.has(name) || /^(under|over)brace$/.test(name);
    const base = /^[\^_']$/.test(this.peek()) ? "<mrow></mrow>" : this.one();
    let sub = null, sup = null, primes = "";
    if (/^\\(no)?limits$/.test(this.peek())) this.next();
    for (;;) {
      const mark = this.peek();
      if (mark === "'") { this.next(); primes += "′"; }
      else if (mark === "_" && sub == null) { this.next(); sub = this.group(); }
      else if (mark === "^" && sup == null) { this.next(); sup = this.group(); }
      else if (mark === "_" || mark === "^") throw new Error("two of the same");
      else break;
    }
    if (primes) sup = row([mo(primes), sup].filter(Boolean));
    if (sub != null && sup != null) return below ? `<munderover>${base}${sub}${sup}</munderover>` : `<msubsup>${base}${sub}${sup}</msubsup>`;
    if (sub != null) return below ? `<munder>${base}${sub}</munder>` : `<msub>${base}${sub}</msub>`;
    if (sup != null) return below ? `<mover>${base}${sup}</mover>` : `<msup>${base}${sup}</msup>`;
    return base;
  }
  fence() {
    const token = this.next();
    if (token === ".") return "";
    const sign = { "\\{": "{", "\\}": "}", "\\|": "‖", "<": "⟨", ">": "⟩" }[token] || (token[0] === "\\" ? SIGNS[token.slice(1)] : token);
    if (!sign || !/^[()[\]{}|‖⌊⌋⌈⌉⟨⟩/∖↑↓]$/.test(sign)) throw new Error("no bracket");
    return mo(sign, ' stretchy="true"');
  }
  one() {
    const token = this.next();
    if (token === "{") { this.at--; return this.group(); }
    if (/^\d/.test(token)) return `<mn>${token}</mn>`;
    if (/^[A-Za-z]$/.test(token)) return `<mi>${token}</mi>`;
    if (token === "~") return '<mspace width=".25em"/>';
    if (/^[}&]$/.test(token)) throw new Error("out of place");
    if (token[0] !== "\\") return /^[\p{L}]$/u.test(token) ? `<mi>${esc(token)}</mi>` : /^[()[\]|]$/.test(token) ? mo(token, ' stretchy="false"') : mo(token === "-" ? "−" : token === "*" ? "∗" : token);
    return this.command(token.slice(1));
  }
  command(name) {
    const has = (list) => Object.hasOwn(list, name);
    if (has(LETTERS)) return `<mi mathvariant="normal">${LETTERS[name]}</mi>`;
    if (has(SIGNS)) return mo(SIGNS[name], ' stretchy="false"');
    if (has(BIG)) return mo(BIG[name], ' largeop="true" movablelimits="true"');
    if (has(INTEGRALS)) return mo(INTEGRALS[name], ' largeop="true"');
    if (NAMES.has(name)) return `<mi mathvariant="normal">${name}</mi><mspace width=".1em"/>`.replace(/^(.*)(<mspace.*)$/, UNDER.has(name) ? "$1" : "<mrow>$1$2</mrow>");
    if (has(SPACES)) return `<mspace width="${SPACES[name]}em"/>`;
    if (NOTHING.has(name)) return "";
    if (/^[%$#&_{}]$/.test(name)) return mo(name, ' stretchy="false"');
    if (name === "|") return mo("‖", ' stretchy="false"');
    if (TEXTS.has(name.replace("*", ""))) {
      const from = this.at, text = this.raw();
      if (!/\\[A-Za-z]/.test(text)) return words(text);
      if (!/^(mathrm|operatorname)/.test(name)) throw new Error("a formula inside a text");
      this.at = from;      // \mathrm{\mu g}
      return this.group();
    }
    if (has(FONTS)) {
      const inside = this.group();
      return FONTS[name] ? inside.replace(/<m([in])(?: mathvariant="normal")?>([^<]+)</g, (_, kind, text) => `<m${kind} mathvariant="normal">${styled(text, FONTS[name])}<`) : inside;
    }
    if (/^[dtc]?frac$/.test(name)) return `<mfrac>${this.digit()}${this.digit()}</mfrac>`;
    if (/^[dt]?binom$/.test(name)) return `<mrow>${mo("(")}<mfrac linethickness="0">${this.group()}${this.group()}</mfrac>${mo(")")}</mrow>`;
    if (name === "sqrt") {
      if (this.peek() !== "[") return `<msqrt>${this.group()}</msqrt>`;
      this.next();
      const root = row(this.until("]"));
      this.expect("]");
      return `<mroot>${this.group()}${root}</mroot>`;
    }
    if (has(ACCENTS)) return `<mover accent="true">${this.group()}${mo(ACCENTS[name], ` stretchy="${STRETCHED.has(name)}"`)}</mover>`;
    if (has(UNDERS)) return `<munder>${this.group()}${mo(UNDERS[name], ' stretchy="true"')}</munder>`;
    if (name === "overset" || name === "stackrel") { const over = this.group(); return `<mover>${this.group()}${over}</mover>`; }
    if (name === "underset") { const under = this.group(); return `<munder>${this.group()}${under}</munder>`; }
    if (name === "boxed" || name === "fbox") return `<mrow class="boxed">${name === "fbox" ? words(this.raw()) : this.group()}</mrow>`;
    if (name === "phantom") return `<mphantom>${this.group()}</mphantom>`;
    if (name === "pmod") return `<mrow><mspace width=".4em"/>${mo("(", ' stretchy="false"')}<mi mathvariant="normal">mod</mi><mspace width=".25em"/>${this.group()}${mo(")", ' stretchy="false"')}</mrow>`;
    if (name === "bmod" || name === "mod") return '<mrow><mspace width=".25em"/><mi mathvariant="normal">mod</mi><mspace width=".25em"/></mrow>';
    if (name === "tag") return `<mrow><mspace width="2em"/>${words(`(${this.raw()})`)}</mrow>`;
    if (name === "not") {
      const token = this.next(), sign = SIGNS[token.slice(1)] || (/^[=<>]$/.test(token) && token);
      if (!sign) throw new Error("not what");
      return mo((sign + "\u0338").normalize("NFC"));
    }
    if (name === "label") { this.raw(); return ""; }
    if (/^x(right|left)arrow$/.test(name)) { const over = this.group(); return `<mover>${mo(name[1] === "r" ? "→" : "←", ' stretchy="true"')}${over}</mover>`; }
    if (name === "left") {
      const open = this.fence(), inside = this.until("\\right");
      this.expect("\\right");
      return `<mrow>${open}${inside.join("")}${this.fence()}</mrow>`;
    }
    if (name === "begin") return this.environment(this.raw());
    throw new Error(`unknown: ${name}`);
  }
  // Rows split by \\ and cells split by &
  rows(end) {
    const out = [[]];
    let ruled = "";
    for (;;) {
      const cell = this.until("&", "\\\\", "\\hline", end), token = this.peek();
      if (token === "\\hline") { this.next(); ruled = "ruled"; if (cell.length) throw new Error("a line inside a row"); continue; }
      out.at(-1).push(row(cell));
      if (ruled) { out.at(-1).ruled = true; ruled = ""; }
      if (token === end || token == null) break;
      this.next();
      if (token === "\\\\") {
        if (this.peek() === "[" && /^\s*-?[\d.]+\s*(pt|em|ex|mm|cm)\]/.test(this.tokens.slice(this.at + 1, this.at + 8).join(""))) while (this.next() !== "]");
        out.push([]);
      }
    }
    if (out.at(-1).length === 1 && out.at(-1)[0] === "<mrow></mrow>") out.pop();
    return out;
  }
  environment(full) {
    const name = full.replace("*", "");
    if (name === "array" || name === "alignat") this.raw();
    const rows = this.rows("\\end");
    this.expect("\\end");
    if (this.raw() !== full) throw new Error("another end");
    const lines = LINES.has(name), fences = name === "cases" ? "{" : FENCES[name] ?? (lines || name === "array" ? "" : null);
    if (fences == null) throw new Error(`unknown: ${name}`);
    const grid = grids(rows, lines ? "lines" : name === "cases" ? "cases" : "");
    return fences ? `<mrow>${mo(fences[0], ' stretchy="true"')}${grid}${fences[1] ? mo(fences[1], ' stretchy="true"') : ""}</mrow>` : grid;
  }
}
const grids = (rows, cls) => `<mtable class="${cls}">${rows.map((cells) => `<mtr class="${cells.ruled ? "ruled" : ""}">${cells.map((c) => `<mtd>${c}</mtd>`).join("")}</mtr>`).join("")}</mtable>`;
// Letters of another alphabet have their own characters
const START = { "double-struck": [0x1d538, 0x1d552, 0x1d7d8], script: [0x1d49c, 0x1d4b6], fraktur: [0x1d504, 0x1d51e], bold: [0x1d400, 0x1d41a, 0x1d7ce], italic: [0x1d434, 0x1d44e] };
const OWN = { "double-struck": table("C=ℂ H=ℍ N=ℕ P=ℙ Q=ℚ R=ℝ Z=ℤ"), script: table("B=ℬ E=ℰ F=ℱ H=ℋ I=ℐ L=ℒ M=ℳ R=ℛ e=ℯ g=ℊ o=ℴ"), fraktur: table("C=ℭ H=ℌ I=ℑ R=ℜ Z=ℨ"), italic: { h: "ℎ" } };
const styled = (text, font) => [...text].map((c) => {
  if (OWN[font]?.[c]) return OWN[font][c];
  const [from, first] = /[A-Z]/.test(c) ? [START[font][0], 65] : /[a-z]/.test(c) ? [START[font][1], 97] : /\d/.test(c) ? [START[font][2], 48] : [];
  return from ? String.fromCodePoint(from + c.charCodeAt(0) - first) : c;
}).join("");

export function formula(text, block = false) {
  try {
    const reader = new Reader(text.trim()), rows = reader.rows(undefined);
    if (reader.peek() != null || rows.some((cells) => cells.length > 1)) return null;
    const inside = rows.length > 1 ? grids(rows, "lines one") : rows[0]?.[0] || "";
    return `<math${block ? ' display="block"' : ""}>${inside}</math>`;
  } catch { return null; }
}
