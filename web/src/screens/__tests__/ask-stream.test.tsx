// @vitest-environment happy-dom
// L12: the answer stream's new order. context repeats (chips take names from the latest list),
// statuses come after text (a quiet line under it), an emergency can arrive after text (the
// card goes on top and the records fold under it), and "Answering about Rosa" with a way back.

import { act } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatAttachment } from "../../components/Attach";
import type { Member } from "../../api/types";
import { parseHash } from "../../lib/router";
import { button, click, fakeServer, member, mount, settle } from "../../test/harness";
import { Ask } from "../Ask";

const elena = member("m_elena", "Elena Rivera", "Me");
const rosa = member("m_rosa", "Rosa Delgado", "Mother");

afterEach(() => {
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

/** A message stream the test feeds event by event. */
function controllable() {
  let ctrl!: ReadableStreamDefaultController<Uint8Array>;
  const stream = new ReadableStream<Uint8Array>({ start: (c) => void (ctrl = c) });
  const enc = new TextEncoder();
  return {
    stream,
    send: async (event: string, data: unknown) => {
      await act(async () => {
        ctrl.enqueue(enc.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
        await new Promise((r) => setTimeout(r, 30));
      });
    },
    end: async () => {
      await act(async () => {
        ctrl.close();
        await new Promise((r) => setTimeout(r, 30));
      });
    },
  };
}

function serve(members: Member[], sent: unknown[], live: ReturnType<typeof controllable>[]) {
  return fakeServer(members, (c) => {
    if (c.method === "POST" && c.path === "/api/conversations") return Response.json({ id: "c1", member_id: null, title: null, created_at: "", updated_at: "" }, { status: 201 });
    if (c.method === "POST" && c.path.includes("/messages")) {
      sent.push(c.body);
      return new Response(live[sent.length - 1]!.stream, { headers: { "Content-Type": "text/event-stream" } });
    }
    if (c.path.startsWith("/api/conversations/c1")) return Response.json({ conversation: { id: "c1", member_id: null }, messages: [] });
    if (c.path.startsWith("/api/conversations")) return Response.json([]);
    if (c.path.startsWith("/api/suggestions")) return Response.json([]);
    return undefined;
  });
}

function question(text: string, attachments: ChatAttachment[] = []) {
  return { ...parseHash("#/ask?member=m_elena"), question: { text, attachments, send: true, labIds: [] } };
}

const RECORDS = "## What your records show\n\nYour LDL was 131 [[record:r1]].\n\n";

describe("the answer stream (L12)", () => {
  it("chips take names from the latest context, never 'A record'", async () => {
    const s = controllable();
    serve([elena], [], [s]);
    const { el } = await mount(<Ask route={question("Is my LDL ok")} />);
    await s.send("context", { member: elena, sources: [] });
    await s.send("context", { member: elena, sources: [{ record_id: "r1", label: "LDL cholesterol", kind: "lab" }] });
    await s.send("token", { text: RECORDS });
    await s.send("context", { member: elena, sources: [{ record_id: "r1", label: "LDL cholesterol", kind: "lab" }, { record_id: "r2", label: "HDL cholesterol", kind: "lab" }] });
    await s.send("token", { text: "## What it could mean\n\nHDL helps [[record:r2]]." });
    await s.send("done", { message_id: "m1" });
    await s.end();
    await settle();
    const chips = [...el.querySelectorAll(".answer .chip-source")].map((c) => c.textContent);
    expect(chips.join(" ")).toContain("LDL cholesterol");
    expect(chips.join(" ")).toContain("HDL cholesterol");
    expect(chips.join(" ")).not.toContain("A record");
    expect(el.textContent).toContain("Based on 2 sources");
  });

  it("shows the actual model, review and linked sources even if the selected model changes", async () => {
    const s = controllable();
    serve([elena], [], [s]);
    const { el } = await mount(<Ask route={question("Is my LDL ok")} />);
    await s.send("context", { member: elena, sources: [
      { record_id: "r1", label: "LDL cholesterol", kind: "lab" },
      { reference_id: "guide:lipids", label: "Cholesterol test", kind: "reference" },
    ] });
    await s.send("token", { text: RECORDS });
    await s.send("second_look", { verdict: "ok", reviewer: "saved-model" });
    await s.send("done", { message_id: "m2", model: "saved-model" });
    await s.end();
    await settle();
    const details = el.querySelector("details.sources")!;
    expect(details.textContent).toContain("How Haven answered · 2 sources");
    expect(details.textContent).toContain("saved-model · On this Mac");
    expect(details.textContent).toContain("The same model reviewed");
    expect(details.querySelectorAll(".source-group")).toHaveLength(2);
  });

  it("drops unfinished guidance on an unexpected disconnect and keeps the alert", async () => {
    const s = controllable();
    serve([elena], [], [s]);
    const { el } = await mount(<Ask route={question("I feel dizzy")} />);
    await s.send("emergency", { level: "urgent", headline: "Contact your clinician now", steps: [], call: "911" });
    await s.send("token", { text: "Unfinished medical explanation" });
    await s.end();
    await settle();
    expect(el.textContent).toContain("interrupted before finishing");
    expect(el.textContent).toContain("Contact your clinician now");
    expect(el.textContent).not.toContain("Unfinished medical explanation");
  });

  it("a status after text is a quiet line under it, not a replacement", async () => {
    const s = controllable();
    serve([elena], [], [s]);
    const { el } = await mount(<Ask route={question("Is my LDL ok")} />);
    await s.send("context", { member: elena, sources: [{ record_id: "r1", label: "LDL cholesterol", kind: "lab" }] });
    await s.send("token", { text: RECORDS });
    await s.send("status", { text: "Thinking about what it could mean… usually 10 to 20 seconds" });
    expect(el.textContent).toContain("Your LDL was 131");
    const status = el.querySelector(".turn-status");
    expect(status?.textContent).toContain("Thinking about what it could mean");
    expect(el.querySelector(".answer")!.compareDocumentPosition(status!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await s.end();
  });

  it("an emergency after text goes on top and folds the records under it", async () => {
    const s = controllable();
    serve([elena], [], [s]);
    const { el } = await mount(<Ask route={question("chest feels tight")} />);
    await s.send("context", { member: elena, sources: [] });
    await s.send("token", { text: RECORDS });
    await s.send("emergency", { level: "emergency", headline: "This could be a heart problem.", steps: ["Call 911 now."], call: "911", rule: null });
    const turn = el.querySelector(".turn-answer")!;
    expect(turn.firstElementChild?.className).toContain("emergency");
    expect(turn.querySelector("details.answer-part-quiet")?.textContent).toContain("What your records show");
    await s.end();
  });

  it("says when it answers about someone else, with a way back pinned to the first person", async () => {
    const first = controllable();
    const again = controllable();
    const sent: unknown[] = [];
    serve([elena, rosa], sent, [first, again]);
    const { el } = await mount(<Ask route={question("Is Rosa's kidney number ok")} />);
    await first.send("context", { member: rosa, sources: [] });
    await first.send("status", { text: "Answering about Rosa" });
    await first.send("token", { text: RECORDS });
    await first.send("done", { message_id: "m1" });
    await first.end();
    await settle();
    expect(el.querySelector(".turn-switched")?.textContent).toContain("Answering about Rosa.");
    await click(button(el, "Ask about you instead"));
    expect(sent[1]).toMatchObject({ member_id: "m_elena", keep_member: true, content: "Is Rosa's kidney number ok" });
    await again.end();
  });
});

describe("asking with a file still being read (live pass)", () => {
  it("says how long it will wait and can send now", async () => {
    const s = controllable();
    const sent: unknown[] = [];
    fakeServer([elena], (c) => {
      if (c.path === "/api/ask/screen") return Response.json({ emergency: null, confirm_profile: false });
      if (c.method === "POST" && c.path === "/api/conversations") return Response.json({ id: "c1", member_id: null, title: null, created_at: "", updated_at: "" }, { status: 201 });
      if (c.method === "POST" && c.path.includes("/messages")) return sent.push(c.body), new Response(s.stream, { headers: { "Content-Type": "text/event-stream" } });
      if (c.path === "/api/imports/i1") return Response.json({ id: "i1", status: "reading", progress: 0.9, message: "Reading the picture carefully… about half a minute.", counts: {}, already_had: {}, source: "pdf", created_at: "" });
      if (c.path.startsWith("/api/conversations/c1")) return Response.json({ conversation: { id: "c1", member_id: null }, messages: [] });
      if (c.path.startsWith("/api/conversations")) return Response.json([]);
      if (c.path.startsWith("/api/suggestions")) return Response.json([]);
      return undefined;
    });
    const { el } = await mount(<Ask route={question("What does this page say", [{ key: "k", kind: "record", name: "scanned_lab_report.pdf", url: null, file_id: null, import_id: "i1", state: "ready", member: "your" }])} />);
    await settle(1300);
    expect(el.textContent).toContain("Reading scanned_lab_report.pdf carefully before answering, about half a minute.");
    expect(sent).toHaveLength(0);
    await click(button(el, "Send now without it"));
    await settle(1300);
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ import_ids: ["i1"] });
    await s.end();
  }, 10_000);
});

describe("Ask again", () => {
  it("re-sends the question with the same attached page and photo", async () => {
    const live = [controllable(), controllable()];
    const sent: Record<string, unknown>[] = [];
    fakeServer([elena], (c) => {
      if (c.path === "/api/ask/screen") return Response.json({ emergency: null, confirm_profile: false });
      if (c.method === "POST" && c.path === "/api/conversations") return Response.json({ id: "c1", member_id: null, title: null, created_at: "", updated_at: "" }, { status: 201 });
      if (c.method === "POST" && c.path.includes("/messages")) {
        sent.push(c.body as Record<string, unknown>);
        return new Response(live[sent.length - 1]!.stream, { headers: { "Content-Type": "text/event-stream" } });
      }
      // The page waits for the person to say whose it is.
      if (c.path === "/api/imports/i1") return Response.json({ id: "i1", status: "needs_review", needs: "member", progress: 1, message: "This page names Marta Hollis. Is it Elena Rivera's?", counts: {}, already_had: {}, source: "image", created_at: "" });
      if (c.path.startsWith("/api/conversations/c1")) return Response.json({ conversation: { id: "c1", member_id: null }, messages: [] });
      if (c.path.startsWith("/api/conversations")) return Response.json([]);
      if (c.path.startsWith("/api/suggestions")) return Response.json([]);
      return undefined;
    });
    const { el } = await mount(<Ask route={question("What does this page say", [
      { key: "k1", kind: "record", name: "lab-report.jpg", url: null, file_id: null, import_id: "i1", state: "ready", member: "your" },
      { key: "k2", kind: "image", name: "rash.jpg", url: null, file_id: "f9", import_id: null, state: "ready", member: "" },
    ])} />);
    await settle(1300);
    expect(sent).toHaveLength(1);
    await live[0]!.send("token", { text: "Haven is waiting for you to say whose page this is." });
    await live[0]!.send("done", {});
    await live[0]!.end();
    await click(button(el, "Ask again"));
    await settle(1300);
    expect(sent).toHaveLength(2);
    expect(sent[1]).toMatchObject({ content: "What does this page say", import_ids: ["i1"], attachments: ["f9"] });
    await live[1]!.end();
  }, 10_000);
});

describe("New conversation", () => {
  it("clears the thread even while the last answer is still finishing", async () => {
    const s = controllable();
    serve([elena], [], [s]);
    const { el } = await mount(<Ask route={question("Is my LDL ok")} />);
    await s.send("context", { member: elena, sources: [] });
    await s.send("token", { text: RECORDS });
    expect(el.querySelector(".turn")).not.toBeNull();
    await click(button(el, "New conversation"));
    expect(el.querySelector(".turn")).toBeNull();
    expect(window.location.hash).toContain("#/ask");
    expect(window.location.hash).not.toContain("c1");
  });
});


it("screens an emergency before waiting for an attached report", async () => {
  const s = controllable();
  const calls = fakeServer([elena], (c) => {
    if (c.path === "/api/ask/screen") return Response.json({ emergency: {
      level: "emergency", headline: "Get help now.", call: "911", steps: ["Call 911 now."], rule: "breathing",
    }, confirm_profile: false });
    if (c.method === "POST" && c.path === "/api/conversations") return Response.json({ id: "c1" });
    if (c.path.endsWith("/messages")) return new Response(s.stream, { headers: { "Content-Type": "text/event-stream" } });
    if (c.path === "/api/imports/i1") return Response.json({ id: "i1", status: "reading", source: "pdf" });
    if (c.path.startsWith("/api/conversations") || c.path.startsWith("/api/suggestions")) return Response.json([]);
    return undefined;
  });
  const { el } = await mount(<Ask route={question("I can't breathe", [
    { key: "k", kind: "record", name: "tests.pdf", url: null, file_id: null, import_id: "i1", state: "ready", member: "your" },
  ])} />);
  expect(el.textContent).toContain("Get help now.");
  expect(calls.some((c) => c.path.endsWith("/messages"))).toBe(true);
  expect(calls.some((c) => c.path === "/api/imports/i1")).toBe(false);
  await s.end();
});


it("never sends an instruction embedded in a pasted link", async () => {
  const calls = fakeServer([elena], c => c.path.startsWith("/api/conversations") || c.path.startsWith("/api/suggestions") ? Response.json([]) : undefined);
  const { el } = await mount(<Ask route={parseHash("#/ask?member=m_elena&send=1&q=Read%20my%20records")} />);
  expect(calls.filter(c => c.method === "POST")).toEqual([]);
  expect(el.querySelector("textarea")?.value).toBe("Read my records");
});

it("screens the question before storing any draft attachment, then uses the stored IDs", async () => {
  const s = controllable();
  const calls = fakeServer([elena], (c) => {
    if (c.path === "/api/ask/screen") return Response.json({ emergency: null, confirm_profile: false });
    if (c.method === "POST" && c.path === "/api/conversations") return Response.json({ id: "c1" });
    if (c.path === "/api/imports") return Response.json([{ id: "i2", status: "done" }]);
    if (c.path === "/api/imports/i2") return Response.json({ id: "i2", status: "done" });
    if (c.path === "/api/upload") return Response.json({ file_id: "p1" });
    if (c.path.endsWith("/messages")) return new Response(s.stream, { headers: { "Content-Type": "text/event-stream" } });
    if (c.path.startsWith("/api/conversations") || c.path.startsWith("/api/suggestions")) return Response.json([]);
    return undefined;
  });
  const photo = new File(["example"], "demo.png", { type: "image/png" });
  const report = new File(["example"], "report.pdf", { type: "application/pdf" });
  const attachments: ChatAttachment[] = [
    { key: "k1", draft: photo, kind: "image", name: photo.name, file_id: null, import_id: null, url: null, state: "ready", member: "your" },
    { key: "k2", draft: report, kind: "record", name: report.name, file_id: null, import_id: null, url: null, state: "ready", member: "your" },
  ];
  const { el } = await mount(<Ask route={question("What does it say?", attachments)} />);
  const posts = calls.filter(c => c.method === "POST");
  expect(posts.map(c => c.path)).toEqual(["/api/ask/screen", "/api/conversations", "/api/imports", "/api/upload", "/api/conversations/c1/messages"]);
  expect(posts.at(-1)?.body).toMatchObject({ attachments: ["p1"], import_ids: ["i2"] });
  expect(el.querySelector(".turn-user-files img")?.getAttribute("src")).toBe("/api/files/p1");
  await s.end();
});

it("keeps the emergency visible and a mismatched report unsaved until its profile is confirmed", async () => {
  const s = controllable();
  const calls = fakeServer([elena, rosa], (c) => {
    if (c.path === "/api/ask/screen") return Response.json({
      emergency: { level: "emergency", headline: "Get help now.", call: "911", steps: ["Call 911 now."] },
      confirm_profile: !(c.body as { keep_member?: boolean }).keep_member,
    });
    if (c.method === "POST" && c.path === "/api/conversations") return Response.json({ id: "c1" });
    if (c.path === "/api/imports") return Response.json([{ id: "i3", status: "done" }]);
    if (c.path.endsWith("/messages")) return new Response(s.stream, { headers: { "Content-Type": "text/event-stream" } });
    if (c.path.startsWith("/api/conversations") || c.path.startsWith("/api/suggestions")) return Response.json([]);
    return undefined;
  });
  const file = new File(["example"], "report.pdf", { type: "application/pdf" });
  const { el } = await mount(<Ask route={question("Rosa can't breathe", [
    { key: "k", kind: "record", draft: file, name: file.name, url: null, file_id: null, import_id: null, state: "ready", member: "your" },
  ])} />);
  expect(el.textContent).toContain("Get help now.");
  expect(el.textContent).toContain("before saving");
  expect(calls.filter(c => c.method === "POST").map(c => c.path)).toEqual(["/api/ask/screen"]);
  const picker = el.querySelector<HTMLSelectElement>(".turn-profile select")!;
  await act(async () => {
    picker.value = rosa.id;
    picker.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await click(button(el, "Use this profile"));
  const posts = calls.filter(c => c.method === "POST");
  expect(posts.map(c => c.path)).toEqual(["/api/ask/screen", "/api/ask/screen", "/api/conversations", "/api/imports", "/api/conversations/c1/messages"]);
  expect(posts.at(-1)?.body).toMatchObject({ keep_member: true, member_id: rosa.id, import_ids: ["i3"] });
  expect(el.querySelectorAll(".turn")).toHaveLength(1);
  await s.end();
});

it("repeats an ambiguous question for the confirmed person with no extra chat bubble", async () => {
  const sent: unknown[] = [];
  const first = controllable(), again = controllable();
  serve([elena, rosa], sent, [first, again]);
  const { el } = await mount(<Ask route={question("How is my sister's blood pressure?")} />);
  await first.send("error", { code: "choose_profile", message: "Choose one person for this question." });
  await first.end();
  await settle();
  expect(el.textContent).toContain("Choose one person");
  await click(button(el, "Use this profile"));
  expect(sent.at(-1)).toMatchObject({ keep_member: true, member_id: elena.id });
  expect(el.querySelectorAll(".turn")).toHaveLength(1);
  await again.end();
});
