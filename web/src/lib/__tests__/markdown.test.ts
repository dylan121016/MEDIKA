import { describe, expect, it } from "vitest";
import { cleanStreaming, parseInline, parseMarkdown, splitSections } from "../markdown";

describe("parseInline", () => {
  it("turns record and reference markers into chips", () => {
    expect(parseInline("LDL was 118 [[record:r1]] [[ref:medlineplus:ldl]].")).toEqual([
      { t: "text", text: "LDL was 118 " },
      { t: "chip", source: "record", id: "r1" },
      { t: "text", text: " " },
      { t: "chip", source: "ref", id: "medlineplus:ldl" },
      { t: "text", text: "." },
    ]);
  });
  it("splits comma-separated ids into several chips", () => {
    const chips = parseInline("[[record:a, b]]").filter((n) => n.t === "chip");
    expect(chips.map((c) => (c as { id: string }).id)).toEqual(["a", "b"]);
  });
  it("reads bold with a chip inside, italics and code", () => {
    const n = parseInline("**118 [[record:r1]]** and *care* and `x`");
    expect(n[0]).toEqual({ t: "strong", children: [{ t: "text", text: "118 " }, { t: "chip", source: "record", id: "r1" }] });
    expect(n.some((x) => x.t === "em")).toBe(true);
    expect(n.some((x) => x.t === "code")).toBe(true);
  });
  it("leaves underscores inside words alone", () => {
    expect(parseInline("snake_case_name")).toEqual([{ t: "text", text: "snake_case_name" }]);
  });
  it("never produces HTML: angle brackets stay text", () => {
    expect(parseInline("<script>alert(1)</script>")).toEqual([{ t: "text", text: "<script>alert(1)</script>" }]);
  });
});

describe("cleanStreaming", () => {
  it("hides a chip that is still being written", () => {
    expect(cleanStreaming("LDL was 118 [[rec", true)).toBe("LDL was 118 ");
    expect(cleanStreaming("LDL was 118 [[record:r1", true)).toBe("LDL was 118 ");
    expect(cleanStreaming("LDL was 118 [", true)).toBe("LDL was 118 ");
  });
  it("keeps finished chips", () => {
    expect(cleanStreaming("118 [[record:r1]] and", true)).toBe("118 [[record:r1]] and");
  });
  it("removes the answer-card fence, finished or cut off", () => {
    expect(cleanStreaming('Text\n```medika-card\n{"care":"now"}\n```\nAfter', false)).toBe("Text\n\nAfter");
    expect(cleanStreaming('Text\n```medika-card\n{"care":', true)).toBe("Text\n");
  });
});

describe("parseMarkdown", () => {
  it("reads headings, lists and paragraphs", () => {
    const b = parseMarkdown("## Title\n\nA line\ncontinues.\n\n- one\n- two\n\n1. first");
    expect(b.map((x) => x.t)).toEqual(["heading", "paragraph", "list", "list"]);
  });
  it("drops a bullet that has no words yet (mid-stream)", () => {
    const b = parseMarkdown("- one\n- ");
    expect(b).toHaveLength(1);
    expect(b[0]!.t === "list" && b[0]!.items.length).toBe(1);
  });
  it("never renders the answer-card block", () => {
    expect(parseMarkdown('ok\n```medika-card\n{"a":1}\n```').map((x) => x.t)).toEqual(["paragraph"]);
  });
});

describe("splitSections", () => {
  it("splits on the two headings, in either case, keeping an intro", () => {
    const s = splitSections("Hello.\n\n## What your records show\n- LDL 118\n\n## what it could mean\nGood news.");
    expect(s).toEqual({ intro: "Hello.", records: "- LDL 118", meaning: "Good news." });
  });
  it("reports a missing section as null", () => {
    expect(splitSections("## What it could mean\nOnly this.")).toEqual({ intro: "", records: null, meaning: "Only this." });
  });
});

describe("tables", () => {
  it("reads a simple table with chips in cells", () => {
    const b = parseMarkdown("Before\n\n| Date | LDL |\n|---|---:|\n| Mar 2024 | 162 [[record:r1]] |\n| Nov 2026 | 118 |\n\nAfter");
    expect(b.map((x) => x.t)).toEqual(["paragraph", "table", "paragraph"]);
    const t = b[1] as Extract<(typeof b)[number], { t: "table" }>;
    expect(t.head).toHaveLength(2);
    expect(t.rows).toHaveLength(2);
    expect(t.rows[0]![1]!.some((n) => n.t === "chip")).toBe(true);
  });
  it("leaves a lone pipe line as a paragraph", () => {
    expect(parseMarkdown("| not a table").map((x) => x.t)).toEqual(["paragraph"]);
  });
});
