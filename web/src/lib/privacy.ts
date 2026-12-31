import { useEffect, useState } from "react";
import { clearTransfers } from "./shell";

// Re-mount the app after a profile closes. This clears panels, import rows,
// conversation caches, drafts and requests in every open MEDIKA window.
// The signal has no patient id and never goes to storage.
const channelName = "medika-privacy";
let channel: BroadcastChannel | null = null;
const refreshEvent = "medika:clear-private-views";

export function clearPrivateViews() {
  window.dispatchEvent(new Event(refreshEvent));
  // Reuse the listening channel. Broadcasting from another channel in
  // the same window would clear a freshly mounted gate a second time.
  channel?.postMessage("clear");
}

export function usePrivacyVersion() {
  const [version, advance] = useState(0);
  useEffect(() => {
    const clear = () => {
      clearTransfers();
      advance((v) => v + 1);
    };
    const show = (e: PageTransitionEvent) => {
      if (e.persisted) clear();
    };
    const signal = typeof window.BroadcastChannel === "function" ? new BroadcastChannel(channelName) : null;
    channel = signal;
    if (signal) signal.onmessage = (e) => {
      if (e.data === "clear") clear();
    };
    window.addEventListener(refreshEvent, clear);
    window.addEventListener("pageshow", show);
    return () => {
      window.removeEventListener(refreshEvent, clear);
      window.removeEventListener("pageshow", show);
      if (channel === signal) channel = null;
      signal?.close();
    };
  }, []);
  return version;
}
