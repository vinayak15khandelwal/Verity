import { describe, expect, it } from "vitest";
import { formatPages, parseBlocks, parseInlines } from "./richtext";

describe("parseInlines", () => {
  it("extracts citations, grouped citations and bold", () => {
    expect(parseInlines("Refunds take **5 days** [1][2] or 7 [3, 4].")).toEqual([
      { type: "text", text: "Refunds take " },
      { type: "bold", text: "5 days" },
      { type: "text", text: " " },
      { type: "cite", n: 1 },
      { type: "cite", n: 2 },
      { type: "text", text: " or 7 " },
      { type: "cite", n: 3 },
      { type: "cite", n: 4 },
      { type: "text", text: "." },
    ]);
  });
  it("leaves an unfinished citation mid-stream as plain text", () => {
    expect(parseInlines("see [1")).toEqual([{ type: "text", text: "see [1" }]);
  });
  it("never treats markup as HTML (returns it as inert text)", () => {
    expect(parseInlines("<img src=x onerror=alert(1)>")).toEqual([{ type: "text", text: "<img src=x onerror=alert(1)>" }]);
  });
});

describe("parseBlocks", () => {
  it("groups paragraphs and lists, including a list directly after an intro line", () => {
    const blocks = parseBlocks("Options:\n- one [1]\n- two\n\n1. first\n2. second\n\nDone.");
    expect(blocks.map((b) => b.type)).toEqual(["p", "ul", "ol", "p"]);
    const list = blocks[1];
    expect(list.type === "ul" && list.items.length).toBe(2);
  });
});

describe("formatPages", () => {
  it("formats single pages, ranges and non-paged sources", () => {
    expect(formatPages(3, 3)).toBe("p. 3");
    expect(formatPages(3, 4)).toBe("pp. 3–4");
    expect(formatPages(null, null)).toBeNull();
  });
});
