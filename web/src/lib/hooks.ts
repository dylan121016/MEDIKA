import { useCallback, useEffect, useMemo, useState } from "react";
import { ApiError } from "../api/client";

export type Resource<T> = {
  data: T | undefined;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
  set: (value: T) => void;
};

/** Load something and keep it; `deps` reloads it. Errors carry the server's plain words. */
export function useResource<T>(load: (signal: AbortSignal) => Promise<T>, deps: unknown[]): Resource<T> {
  // Identity changes synchronously during render. An effect alone could
  // show one person's results under another person's name for a frame,
  // or leave them there indefinitely if the new request fails.
  const key = useMemo(() => ({}), deps);
  const [snapshot, setSnapshot] = useState<{ key: object; value?: T; error?: ApiError; loading?: boolean }>({ key, loading: true });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    setSnapshot((prev) => ({ key, loading: true, value: prev.key === key ? prev.value : undefined }));
    load(ctrl.signal).then(
      (value) => { if (!ctrl.signal.aborted) setSnapshot({ key, value }); },
      (err) => { if (!ctrl.signal.aborted) setSnapshot({ key, error: toApiError(err) }); },
    );
    return () => ctrl.abort();
    // The caller declares the dependencies of its load function.
  }, [key, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const set = useCallback((value: T) => setSnapshot((prev) => prev.key === key ? { key, value } : prev), [key]);
  const current = snapshot.key === key ? snapshot : undefined;
  return { data: current?.value, error: current?.error ?? null, loading: !current || !!current.loading, reload, set };
}

export function toApiError(err: unknown): ApiError {
  if (err instanceof ApiError) return err;
  if (err instanceof DOMException && err.name === "AbortError") return new ApiError(0, "aborted", "Stopped.");
  return new ApiError(0, "offline", "Haven is not answering right now. It may still be starting up.");
}

/** Plain words for an error, never raw. 501 means that part of Haven is not built yet. */
export function errorWords(err: ApiError | null | undefined): string {
  if (!err) return "";
  if (err.status === 501) return "This part of Haven is still being finished.";
  if (err.code === "locked") return "This profile is locked. Unlock it to see it.";
  return err.message || "Haven could not do that just now.";
}

/** Seconds left of a wait (e.g. after too many passcode tries); 0 when none. */
export function useCountdown(): [number, (seconds: number) => void] {
  const [until, setUntil] = useState(0);
  const [, tick] = useState(0);
  useEffect(() => {
    if (!until) return;
    const t = setInterval(() => {
      if (Date.now() >= until) setUntil(0);
      tick((n) => n + 1);
    }, 1000);
    return () => clearInterval(t);
  }, [until]);
  const left = until ? Math.max(0, Math.ceil((until - Date.now()) / 1000)) : 0;
  return [left, (s: number) => setUntil(s > 0 ? Date.now() + s * 1000 : 0)];
}

/** A passcode error in plain words; a wait starts the countdown. */
export function passcodeError(err: ApiError, wrong: string, startWait: (s: number) => void): string {
  if (err.code === "too_many_tries") {
    startWait(err.retryAfter ?? 30);
    return err.message;
  }
  return err.code === "wrong_passcode" ? wrong : errorWords(err);
}

export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const on = () => setReduced(mq.matches);
    mq.addEventListener("change", on);
    return () => mq.removeEventListener("change", on);
  }, []);
  return reduced;
}

/** Debounced value (search boxes). */
export function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const id = setTimeout(() => setV(value), ms);
    return () => clearTimeout(id);
  }, [value, ms]);
  return v;
}
