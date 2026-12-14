// Hash routing: works the same in the native window, in a browser and behind the dev proxy,
// and needs no server fallback. Routes look like #/health/ldl?member=ID.

import { useEffect, useState } from "react";
import type { ChatAttachment } from "../components/Attach";

export interface Route {
  path: string[]; // ["health", "ldl"]
  query: URLSearchParams;
  question?: { text: string; send: boolean; labIds: string[]; attachments?: ChatAttachment[] };
  askSession?: number;
}

// A hash can survive in history, screenshots and copied links. Keep question
// text, medicine details and selected results only in the current window.
let askSession = 0;
const direct = Symbol("Haven question");

export function askHaven(member: string | null, text: string, labIds: string[] = [], send = true, attachments?: ChatAttachment[]) {
  const hash = href("/ask", { member });
  if (window.location.hash !== hash) window.history.pushState(null, "", hash);
  // Deliver synchronously to the mounted router. With no router (for example
  // during a lock) there is nothing to carry into a later session.
  askSession++;
  window.dispatchEvent(new CustomEvent("hashchange", {
    detail: { direct, question: { text, send, labIds, attachments } },
  }));
}

export const COMPARE_READINGS = "Compare these selected readings over time.";

export function parseHash(hash: string): Route {
  const raw = hash.replace(/^#/, "");
  const [p = "", q = ""] = raw.split("?");
  const path = p.split("/").filter(Boolean).map(decodeURIComponent);
  return { path, query: new URLSearchParams(q) };
}

export function href(path: string, query?: { [k: string]: string | null | undefined }): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) if (v) qs.set(k, v);
  const s = qs.toString();
  return `#${path.startsWith("/") ? path : "/" + path}${s ? "?" + s : ""}`;
}

export function navigate(path: string, query?: { [k: string]: string | null | undefined }, replace = false): void {
  const next = href(path, query);
  if (replace) {
    window.history.replaceState(window.history.state, "", next);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  } else if (window.location.hash !== next) {
    window.location.hash = next;
  }
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseHash(window.location.hash));
  useEffect(() => {
    const on = (event: Event) => {
      const hash = window.location.hash;
      const question = event instanceof CustomEvent && event.detail?.direct === direct ? event.detail.question : undefined;
      setRoute({ ...parseHash(hash), question, askSession });
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}
