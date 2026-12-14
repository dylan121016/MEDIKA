import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client";
import type { HealthRecord } from "../api/types";
import { toApiError, type Resource } from "./hooks";

export type Box = [number, number, number, number];

export function validBox(value: unknown): Box | null {
  if (!Array.isArray(value) || value.length !== 4 || !value.every((n) => typeof n === "number" && Number.isFinite(n))) return null;
  const [x, y, w, h] = value as Box;
  return x >= 0 && y >= 0 && w > 0 && h > 0 && x + w <= 1.00001 && y + h <= 1.00001 ? [x, y, w, h] : null;
}

/** One-based. Older layout rows lost page breaks and model text chunks span pages. */
export function sourcePage(record?: HealthRecord | null): number | null {
  const d = record?.detail;
  if (!d) return null;
  const number = d.source_page;
  if (typeof number === "number" && Number.isSafeInteger(number) && number > 0) return number;
  // Older picture readers used zero-based page indexes and omitted the index
  // on a single image. Their OCR-only fallbacks used a different convention.
  if (d.read_from === "picture" && !d.ocr && typeof d.page === "number" && Number.isSafeInteger(d.page) && d.page >= 0)
    return d.page + 1;
  return null;
}

export function pictureBox(record?: HealthRecord | null, page = 1): Box | null {
  const number = sourcePage(record);
  if (number === null && (record?.detail?.page != null || record?.detail?.source_page != null)) return null;
  return (number ?? 1) === page ? validBox(record?.detail?.box) : null;
}

export function evidenceLine(record?: HealthRecord | null) {
  const value = record?.detail?.evidence;
  if (typeof value !== "string") return "";
  const line = value.trim();
  return line.length <= 400 ? line : "";
}

type PageImage = { url: string; count: number; box: Box | null; boxes: (Box | null)[] };
type Snapshot = { key: object; image?: PageImage; error?: Resource<unknown>["error"] };

/** Render one page at a time. Never show an old image under a new number. */
export function usePdfPage(id: string | null, page: number, password = "", line = "", lines?: string[]) {
  const [attempt, setAttempt] = useState(0);
  // Changing which result is selected on the same page must not trigger a new render.
  const signature = JSON.stringify(lines);
  const key = useMemo(() => ({}), [id, page, password, line, signature, attempt]);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  useEffect(() => {
    if (!id) return;
    const ctrl = new AbortController();
    let url: string | null = null;
    api.filePage(id, page, password, line, ctrl.signal, lines).then(({ blob, count, mark, marks }) => {
      if (ctrl.signal.aborted) return;
      url = URL.createObjectURL(blob);
      setSnapshot({ key, image: { url, count, box: validBox(mark), boxes: marks?.map(validBox) ?? [] } });
    }).catch((error) => {
      if (!ctrl.signal.aborted) setSnapshot({ key, error: toApiError(error) });
    });
    return () => {
      ctrl.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [id, page, password, line, key]);
  const current = snapshot?.key === key ? snapshot : null;
  return { ...current?.image, error: current?.error, loading: !!id && !current, retry: () => setAttempt((v) => v + 1) };
}
