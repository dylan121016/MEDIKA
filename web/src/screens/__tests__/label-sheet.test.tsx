// @vitest-environment happy-dom
// No label for this form on the Mac: the note, and a DailyMed search that opens only on click.
import { afterEach, describe, expect, it, vi } from "vitest";
import { button, click, fakeServer, member, mount, settle } from "../../test/harness";
import { LabelSheet } from "../Medicines";

afterEach(() => {
  vi.unstubAllGlobals();
});

const URL_ = "https://dailymed.nlm.nih.gov/dailymed/search.cfm?query=amoxicillin";

describe("a medicine with no label for its form", () => {
  it("shows the note and a DailyMed search, opened only when clicked", async () => {
    fakeServer([member("m1", "Maya Rivera", "Me")], (c) =>
      c.path.startsWith("/api/medicines/lookup")
        ? Response.json({ available: true, name: "amoxicillin suppository", found: false, sections: [], url: URL_, note: "Haven has no label for this form of amoxicillin (suppository)." })
        : undefined,
    );
    const open = vi.fn(() => ({}) as Window);
    vi.stubGlobal("open", open);
    const { el } = await mount(<LabelSheet name="amoxicillin suppository" onClose={() => {}} />);
    await settle();
    const root = document.body;
    expect(root.textContent).toContain("Haven has no label for this form of amoxicillin (suppository).");
    expect(root.textContent).toContain("This opens your web browser.");
    expect(open).not.toHaveBeenCalled();
    await click(button(root as HTMLElement, /Search the full label on DailyMed/));
    expect(open).toHaveBeenCalledWith(URL_, "_blank", "noopener,noreferrer");
    void el;
  });

  it("shows no link when there is no address", async () => {
    fakeServer([member("m1", "Maya Rivera", "Me")], (c) =>
      c.path.startsWith("/api/medicines/lookup") ? Response.json({ available: true, name: "x", found: false, sections: [], url: null, note: "No label on this Mac for x." }) : undefined,
    );
    await mount(<LabelSheet name="x" onClose={() => {}} />);
    await settle();
    expect(document.body.textContent).not.toContain("Search the full label");
  });
});
