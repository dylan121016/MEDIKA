import { useEffect, useState } from "react";
import { api } from "../api/client";
import { clearPrivateViews } from "./privacy";
import { clearTransfers } from "./shell";

const refresh = "medika:profile-session";
const close = "medika:lock-profiles";
const keep = "medika:keep-profiles";
const signals = "medika-session";
const warningMs = 30_000;

export function profileOpened() {
  window.dispatchEvent(new Event(refresh));
  profileSessionChanged();
}

export function profileSessionChanged() {
  if (typeof window.BroadcastChannel === "function") {
    const channel = new BroadcastChannel(signals);
    channel.postMessage("check");
    channel.close();
  }
}

export function keepProfilesOpen() {
  window.dispatchEvent(new Event(keep));
}

export function lockProtectedProfiles() {
  window.dispatchEvent(new Event(close));
}

function cover(on: boolean) {
  // Include dialogs rendered outside the React root. Background tabs may
  // stop running timers until after they have already become visible.
  if (on) document.documentElement.dataset.protect = "true";
  else delete document.documentElement.dataset.protect;
}

type State = "closed" | "open" | "expiring" | "retry";

/** The vault decides whether a profile is still open. Only real input
 * refreshes its clock. No keystroke, pointer location or profile ID is sent.
 */
export function useProfileSession(knownOpen: boolean, minutes: number) {
  const [state, setState] = useState<State>(knownOpen ? "open" : "closed");

  useEffect(() => {
    let active = knownOpen;
    let generation: number | null = null;
    let request = 0;
    let timer: number | undefined;
    let deadline = 0;
    let last = 0;
    let locking = false;
    const inputs = ["pointerdown", "keydown", "wheel", "input"];
    const channel = typeof window.BroadcastChannel === "function" ? new BroadcastChannel(signals) : null;

    async function sync(action: "activity" | "check" | "lock") {
      if (locking && action !== "lock") return;
      const ticket = ++request;
      const start = Date.now();
      if (action === "lock") {
        locking = true;
        clearTransfers();
        cover(true);
      }
      try {
        const data = await api.profileSession(action);
        if (request !== ticket) return;
        window.clearTimeout(timer);
        if (locking || (active && (!data.remaining_ms || (generation !== null && data.generation !== generation)))) {
          clearPrivateViews();
          return;
        }
        generation = data.generation;
        active = data.remaining_ms > 0;
        cover(active && document.hidden);
        if (!active) {
          setState("closed");
          return;
        }
        deadline = start + data.remaining_ms;
        const left = Math.max(0, deadline - Date.now());
        const soon = left <= warningMs;
        setState(soon ? "expiring" : "open");
        // At the warning and the deadline, another window may have extended
        // the session. A status check is deliberately not activity.
        timer = window.setTimeout(() => {
          if (soon || Date.now() >= deadline) cover(true);
          void sync("check");
        }, soon ? left + 20 : left - warningMs);
      } catch {
        if (request !== ticket || (!active && !locking)) return;
        if (!locking && Date.now() < deadline && !document.hidden) {
          window.clearTimeout(timer);
          timer = window.setTimeout(() => {
            if (Date.now() >= deadline) cover(true);
            void sync("check");
          }, Math.min(3000, Math.max(0, deadline - Date.now())));
          return;
        }
        // A failed request is not evidence that the profiles are closed.
        // Show only a retry action, without the underlying cached views.
        clearTransfers();
        locking = true;
        cover(true);
        setState("retry");
      }
    }

    const input = (e: Event) => {
      if (!active || !e.isTrusted || document.hidden || locking) return;
      const now = Date.now();
      if (now >= deadline) cover(true);
      if (now >= last && now - last < 3000 && now < deadline - warningMs) return;
      last = now;
      void sync("activity");
    };
    const check = () => { void sync("check"); };
    const stay = () => { if (!document.hidden) void sync("activity"); };
    const opened = () => {
      active = true;
      check();
    };
    const protect = () => { void sync("lock"); };
    const sleep = () => { if (active) protect(); };
    const visibility = () => {
      if (active) cover(true);
      if (!document.hidden) check();
    };
    if (channel) channel.onmessage = check;
    inputs.forEach(name => window.addEventListener(name, input, { passive: true, capture: true }));
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener(refresh, opened);
    window.addEventListener(close, protect);
    window.addEventListener("medika:screen-sleep", sleep);
    window.addEventListener(keep, stay);
    check();
    return () => {
      request++;
      window.clearTimeout(timer);
      inputs.forEach(name => window.removeEventListener(name, input, true));
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener(refresh, opened);
      window.removeEventListener(close, protect);
      window.removeEventListener("medika:screen-sleep", sleep);
      window.removeEventListener(keep, stay);
      channel?.close();
      cover(false);
    };
  }, [knownOpen, minutes]);

  return state;
}
