// @vitest-environment happy-dom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { AnswerCard } from "../../api/types";
import { fakeServer, mount } from "../../test/harness";
import { AnswerCardView } from "../Answer";

const card: AnswerCard = {
  kind: "result", care: "routine", care_reason: "Check the units on the report.",
  possibilities: [{ name: "Speculation", why_it_fits: "", why_it_may_not: "" }],
  at_home: ["Track your readings daily."], watch_for: ["Changes in symptoms"], ask_the_doctor: ["How do these results fit together?"],
};

beforeEach(() => { fakeServer([], () => undefined); });
afterEach(() => { vi.unstubAllGlobals(); });

it.each(["self_care", "routine"] as const)("uses questions instead of a diagnosis list for a %s result", async care => {
  const { el } = await mount(<AnswerCardView card={{ ...card, care }} />);
  expect(el.textContent).toContain("Bring the original report");
  expect(el.textContent).toContain("Changes in symptoms");
  expect(el.textContent).toContain(card.ask_the_doctor[0]);
  expect(el.textContent).not.toMatch(/Speculation|Track your readings daily|Care for it at home|Mention it at your next visit/);
});

it.each(["this_week", "today", "now"] as const)("retains %s guidance on an urgent result", async care => {
  const { el } = await mount(<AnswerCardView card={{ ...card, care, call: care === "now" ? "911" : null }} />);
  expect(el.textContent).toContain("When to get care");
  expect(el.textContent).toContain(card.care_reason);
  expect(el.textContent).toContain(card.at_home[0]);
  if (care === "now") expect(el.textContent).toContain("911");
});
