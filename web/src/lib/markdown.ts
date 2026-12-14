// A small, safe markdown reader for answers. It returns a tree (never HTML strings), so
// nothing from a model can inject markup. Supports what answers use: ## and ### headings,
// paragraphs, - and 1. lists, simple | tables |, **bold**, *italic*, `code`, [text](url) (shown as text), and
// source chips: [[record:ID]] and [[ref:ID]] (several ids may be comma separated).
// While streaming, a half-written chip at the end is hidden rather than shown raw.

import { ANSWER_CARD_FENCE, ANSWER_SECTIONS } from "../api/types";

export type Inline =
  | { t: "text"; text: string }
  | { t: "strong"; children: Inline[] }
  | { t: "em"; children: Inline[] }
  | { t: "code"; text: string }
  | { t: "link"; text: string; href: string }
  | { t: "chip"; source: "record" | "ref"; id: string }
  /** A line break inside a paragraph ("**Patient:** …" then "**Visit:** …"). */
  | { t: "br" };

export type Block =
  | { t: "heading"; level: 2 | 3; children: Inline[] }
  | { t: "paragraph"; children: Inline[] }
  | { t: "list"; ordered: boolean; items: Inline[][] }
  | { t: "code"; text: string }
  | { t: "table"; head: Inline[][]; rows: Inline[][][] }
  | { t: "rule" };

const INLINE_RE =
  /\[\[(record|ref):([^\]\n]+)\]\]|`([^`\n]+)`|\*\*([^\n]+?)\*\*|__([^\n]+?)__|(?<![\w*])\*(?!\s)([^*\n]+?)\*(?![\w*])|(?<![\w_])_(?!\s)([^_\n]+?)_(?![\w_])|\[([^\]\n]+)\]\(([^)\s]+)\)/g;

export function parseInline(src: string): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  const push = (text: string) => {
    if (!text) return;
    const prev = out[out.length - 1];
    if (prev && prev.t === "text") prev.text += text;
    else out.push({ t: "text", text });
  };
  for (const m of src.matchAll(INLINE_RE)) {
    const at = m.index ?? 0;
    push(src.slice(last, at));
    last = at + m[0].length;
    if (m[1]) {
      const source = m[1] as "record" | "ref";
      for (const id of m[2]!.split(",").map((s) => s.trim()).filter(Boolean)) {
        out.push({ t: "chip", source, id });
      }
    } else if (m[3] !== undefined) out.push({ t: "code", text: m[3] });
    else if (m[4] !== undefined) out.push({ t: "strong", children: parseInline(m[4]) });
    else if (m[5] !== undefined) out.push({ t: "strong", children: parseInline(m[5]) });
    else if (m[6] !== undefined) out.push({ t: "em", children: parseInline(m[6]) });
    else if (m[7] !== undefined) out.push({ t: "em", children: parseInline(m[7]) });
    else if (m[8] !== undefined) out.push({ t: "link", text: m[8], href: m[9] ?? "" });
  }
  push(src.slice(last));
  return out;
}

/** Remove what must never be shown: the answer-card fence (server strips it, but a stream
 * can be cut mid-block) and, while streaming, a chip or fence that is still being written. */
export function cleanStreaming(md: string, streaming: boolean): string {
  let s = md;
  const fence = s.indexOf("```" + ANSWER_CARD_FENCE);
  if (fence !== -1) {
    const close = s.indexOf("```", fence + 3 + ANSWER_CARD_FENCE.length);
    s = close === -1 ? s.slice(0, fence) : s.slice(0, fence) + s.slice(close + 3);
  }
  if (streaming) {
    const open = s.lastIndexOf("[[");
    if (open !== -1 && s.indexOf("]]", open) === -1) s = s.slice(0, open);
    // a lone "[" or "[[re" at the very end
    s = s.replace(/\[\[?[a-z:]*$/i, "");
    // an unfinished fence opener
    s = s.replace(/`{1,3}[\w-]*$/, "");
  }
  return s;
}

export function parseMarkdown(md: string): Block[] {
  const lines = md.replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let para: string[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;

  const flushPara = () => {
    // Lines inside a paragraph stay lines: briefs put one fact per line, and answers do too.
    if (para.length) {
      const children: Inline[] = [];
      para.map((l) => l.trim()).filter(Boolean).forEach((l, i) => {
        if (i) children.push({ t: "br" });
        children.push(...parseInline(l));
      });
      blocks.push({ t: "paragraph", children });
    }
    para = [];
  };
  const flushList = () => {
    if (list) {
      const items = list.items.map((i) => i.trim()).filter(Boolean); // a bullet still being written
      if (items.length) blocks.push({ t: "list", ordered: list.ordered, items: items.map((i) => parseInline(i)) });
    }
    list = null;
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i]!;
    const fence = /^\s*```(.*)$/.exec(line);
    if (fence) {
      flushPara();
      flushList();
      const body: string[] = [];
      i++;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i]!)) body.push(lines[i++]!);
      if (fence[1]!.trim() !== ANSWER_CARD_FENCE) blocks.push({ t: "code", text: body.join("\n") });
      continue;
    }
    // A table: a | row followed by a | --- | separator row.
    if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1]!)) {
      flushPara();
      flushList();
      const cells = (l: string) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => parseInline(c.trim()));
      const head = cells(line);
      const rows: Inline[][][] = [];
      i += 2;
      while (i < lines.length && /^\s*\|/.test(lines[i]!)) rows.push(cells(lines[i++]!));
      i -= 1;
      blocks.push({ t: "table", head, rows });
      continue;
    }
    const heading = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (heading) {
      flushPara();
      flushList();
      const level = heading[1]!.length <= 2 ? 2 : 3;
      blocks.push({ t: "heading", level, children: parseInline(heading[2]!) });
      continue;
    }
    if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) {
      flushPara();
      flushList();
      blocks.push({ t: "rule" });
      continue;
    }
    const bullet = /^\s*([-*+•]|\d{1,3}[.)])(?:\s+(.*)|\s*)$/.exec(line);
    if (bullet) {
      flushPara();
      const ordered = /\d/.test(bullet[1]!);
      if (!list || list.ordered !== ordered) {
        flushList();
        list = { ordered, items: [] };
      }
      list.items.push(bullet[2] ?? "");
      continue;
    }
    if (!line.trim()) {
      flushPara();
      flushList();
      continue;
    }
    if (list && /^\s{2,}\S/.test(line)) {
      // continuation of the last list item
      list.items[list.items.length - 1] += " " + line.trim();
      continue;
    }
    flushList();
    para.push(line.replace(/^\s*>\s?/, ""));
  }
  flushPara();
  flushList();
  return blocks;
}

export interface AnswerSections {
  intro: string; // anything before the first section heading
  records: string | null; // "What your records show"
  meaning: string | null; // "What it could mean"
}

/** Split an answer on the two level-2 headings (D21). Either may be missing. */
export function splitSections(md: string): AnswerSections {
  const [recordsTitle, meaningTitle] = ANSWER_SECTIONS;
  const norm = (s: string) => s.trim().toLowerCase().replace(/[.:]+$/, "");
  const lines = md.split("\n");
  const out: AnswerSections = { intro: "", records: null, meaning: null };
  type Part = "intro" | "records" | "meaning";
  let current: Part = "intro";
  const buf: { [k in Part]: string[] } = { intro: [], records: [], meaning: [] };
  for (const line of lines) {
    const h = /^\s{0,3}##\s+(.*)$/.exec(line);
    if (h && norm(h[1]!) === norm(recordsTitle)) {
      current = "records";
      out.records = "";
      continue;
    }
    if (h && norm(h[1]!) === norm(meaningTitle)) {
      current = "meaning";
      out.meaning = "";
      continue;
    }
    buf[current].push(line);
  }
  out.intro = buf.intro.join("\n").trim();
  if (out.records !== null) out.records = buf.records.join("\n").trim();
  if (out.meaning !== null) out.meaning = buf.meaning.join("\n").trim();
  return out;
}

/** Plain text of inline nodes (for accessible labels and copy). */
export function inlineText(nodes: Inline[]): string {
  return nodes
    .map((n) => {
      switch (n.t) {
        case "text":
        case "code":
        case "link":
          return n.text;
        case "strong":
        case "em":
          return inlineText(n.children);
        case "chip":
          return "";
        case "br":
          return " ";
      }
    })
    .join("");
}
