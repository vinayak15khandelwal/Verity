/** A deliberately tiny, safe formatter for model answers: paragraphs, bullet/numbered lists, **bold**
 *  and [n] citations. It returns data (not HTML), so React escapes everything and nothing can inject markup. */
export type Inline = { type: "text"; text: string } | { type: "bold"; text: string } | { type: "cite"; n: number };
export type Block =
  | { type: "p"; inlines: Inline[] }
  | { type: "ul" | "ol"; items: Inline[][] };

const TOKEN = /\*\*(.+?)\*\*|\[(\d+(?:\s*,\s*\d+)*)\]/g;

export function parseInlines(text: string): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  for (const m of text.matchAll(TOKEN)) {
    if (m.index > last) out.push({ type: "text", text: text.slice(last, m.index) });
    if (m[1] !== undefined) out.push({ type: "bold", text: m[1] });
    else for (const n of m[2].split(",")) out.push({ type: "cite", n: Number(n.trim()) });
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push({ type: "text", text: text.slice(last) });
  return out;
}

const UL = /^\s*[-*]\s+(.*)$/;
const OL = /^\s*\d+[.)]\s+(.*)$/;

export function parseBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  let para: string[] = [];
  const flush = () => {
    if (para.length) blocks.push({ type: "p", inlines: parseInlines(para.join("\n")) });
    para = [];
  };
  for (const line of text.replace(/\r\n/g, "\n").split("\n")) {
    const ul = UL.exec(line);
    const ol = ul ? null : OL.exec(line);
    const match = ul ?? ol;
    if (match) {
      flush();
      const type = ul ? "ul" : "ol";
      const prev = blocks[blocks.length - 1];
      const item = parseInlines(match[1]);
      if (prev && prev.type === type) prev.items.push(item);
      else blocks.push({ type, items: [item] });
    } else if (line.trim() === "") {
      flush();
    } else {
      para.push(line);
    }
  }
  flush();
  return blocks;
}

export function formatPages(start: number | null, end: number | null): string | null {
  if (start == null) return null;
  return end != null && end !== start ? `pp. ${start}–${end}` : `p. ${start}`;
}

export function formatBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}
