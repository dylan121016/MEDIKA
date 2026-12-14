// @vitest-environment happy-dom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it } from "vitest";
import { useResource } from "../hooks";

it("never presents a previous person's data while switching, including on failure", async () => {
  const seen: string[] = [];
  function Results({ person }: { person: string }) {
    const results = useResource(async () => {
      if (person === "Leila") throw new Error("closed");
      return person;
    }, [person]);
    seen.push(person + "/" + (results.data ?? "none"));
    return <span>{results.data}</span>;
  }
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => { root.render(<Results person="Morgan" />); });
  expect(el.textContent).toBe("Morgan");
  await act(async () => { root.render(<Results person="Leila" />); });
  expect(seen).not.toContain("Leila/Morgan");
  expect(el.textContent).toBe("");
  await act(async () => root.unmount());
});

it("ignores a delayed manual update from a different profile", async () => {
  let stale!: (value: string) => void;
  function Results({ person }: { person: string }) {
    const results = useResource(async () => person, [person]);
    if (person === "Morgan") stale = results.set;
    return <span>{results.data}</span>;
  }
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => root.render(<Results person="Morgan" />));
  await act(async () => root.render(<Results person="Leila" />));
  await act(async () => stale("old response"));
  expect(el.textContent).toBe("Leila");
  await act(async () => root.unmount());
});
