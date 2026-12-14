// Optional extras: the lighter fallback and the document reader (`optional_followup`).
// Haven never downloads these by itself (lead decision L9). The sidebar card offers them
// once Haven can answer; Settings → Advanced always does.

import type { ModelStatus } from "../api/types";

/** `label` / `note`: the server's plain wording for a level or extra (L10), when it sends it. */
export type Extra = ModelStatus & { label?: string | null; note?: string | null };

/** Turned down by the person ("Not now", or removed in Settings): the server remembers. */
export function isSkipped(m: Extra): boolean {
  return m.skipped === true;
}

/** Extras still to offer: optional, not on this Mac, not turned down. */
export function extrasToOffer(models: ModelStatus[], notNow: ReadonlySet<string> = new Set()): Extra[] {
  return (models as Extra[]).filter(
    (m) => m.optional_followup && !isSkipped(m) && !notNow.has(m.id) && (m.state === "missing" || m.state === "error" || m.state === "downloading"),
  );
}

export function sizeWords(gb: number): string {
  return `${gb >= 10 ? Math.round(gb) : gb.toFixed(1)} GB`;
}

/** What an extra is for. The lighter fallback is named by its purpose (its level label,
 *  "Standard", means nothing in the sidebar); the reader by the server's label. Never the
 *  model's own name outside Settings → Advanced. */
export function extraName(m: Extra): string {
  if (m.role === "clerk") return m.label || "A stronger document reader";
  return "A lighter version for when memory is tight";
}

/** Settings → Advanced: the server's label, else the model's name. */
export function levelName(m: Extra): string {
  return m.label || m.name;
}

// "Not now" is also kept here so the card hides at once, before the model list refreshes;
// the server's `skipped` is what makes it last.
const KEY = "haven.extras.notNow";
export function readNotNow(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(KEY) ?? "[]") as string[]);
  } catch {
    return new Set();
  }
}
export function saveNotNow(ids: Iterable<string>): void {
  try {
    localStorage.setItem(KEY, JSON.stringify([...new Set([...readNotNow(), ...ids])]));
  } catch {
    // storage unavailable: the server's `skipped` still holds
  }
}
export function clearNotNow(id: string): void {
  try {
    const s = readNotNow();
    s.delete(id);
    localStorage.setItem(KEY, JSON.stringify([...s]));
  } catch {
    // ignore
  }
}
