import { afterEach, describe, expect, it, vi } from "vitest";
import { parseFrame, streamSSE } from "../../api/client";

function respond(chunks: string[]): void {
  const enc = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(c) {
      for (const ch of chunks) c.enqueue(enc.encode(ch));
      c.close();
    },
  });
  vi.stubGlobal("fetch", vi.fn(async () => new Response(body, { headers: { "Content-Type": "text/event-stream" } })));
}

async function collect(): Promise<{ event: string; data: unknown }[]> {
  const out: { event: string; data: unknown }[] = [];
  for await (const e of streamSSE<{ event: string; data: unknown }>("/api/x")) out.push(e);
  return out;
}

afterEach(() => vi.unstubAllGlobals());

describe("parseFrame", () => {
  it("reads event and JSON data", () => {
    expect(parseFrame('event: token\ndata: {"text":"hi"}')).toEqual({ event: "token", data: { text: "hi" } });
  });
  it("ignores keep-alive comments", () => {
    expect(parseFrame(": ping")).toBeNull();
  });
  it("joins multi-line data and keeps non-JSON as text", () => {
    expect(parseFrame("data: a\ndata: b")).toEqual({ event: "message", data: "a\nb" });
  });
});

describe("streamSSE", () => {
  it("handles a frame split across chunks", async () => {
    respond(['event: tok', 'en\ndata: {"text":"Hel', 'lo"}\n', '\nevent: done\ndata: {"message_id":null}\n\n']);
    expect(await collect()).toEqual([
      { event: "token", data: { text: "Hello" } },
      { event: "done", data: { message_id: null } },
    ]);
  });

  it("handles CRLF line ends, including a CR and LF split between chunks", async () => {
    respond(['event: status\r\ndata: {"text":"Reading"}\r', '\n\r\n: ping\r\n\r\nevent: done\r\ndata: {}\r\n\r\n']);
    expect(await collect()).toEqual([
      { event: "status", data: { text: "Reading" } },
      { event: "done", data: {} },
    ]);
  });

  it("keeps unicode that is split mid-character", async () => {
    const enc = new TextEncoder();
    const bytes = enc.encode('event: token\ndata: {"text":"38.9°C"}\n\n');
    const cut = bytes.indexOf(0xb0); // second byte of "°"
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(bytes.slice(0, cut));
        c.enqueue(bytes.slice(cut));
        c.close();
      },
    });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(body)));
    expect(await collect()).toEqual([{ event: "token", data: { text: "38.9°C" } }]);
  });

  it("raises the server's plain words on an error status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ error: { code: "not_found", message: "That conversation is gone." } }), { status: 404 })),
    );
    await expect(collect()).rejects.toMatchObject({ status: 404, code: "not_found", message: "That conversation is gone." });
  });
});
