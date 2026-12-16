// Haven's interface. First launch shows Welcome; after that, the frame and its screens.

import { Component, lazy, Suspense, useEffect, useState, type ReactNode } from "react";
import { ApiError, api } from "./api/client";
import type { Status } from "./api/types";
import { Frame } from "./app/Frame";
import { AppProvider, useApp } from "./app/state";
import { Button } from "./components/ui";
import { useRoute } from "./lib/router";
import { usePrivacyVersion } from "./lib/privacy";
import { Family } from "./screens/Family";
import { Sample } from "./screens/Sample";
import { Today } from "./screens/Today";
import "./styles/app.css";
import "./styles/components.css";
import "./styles/screens.css";
import "./styles/labs.css";
import "./styles/history.css";
import "./styles/insights.css";
import "./styles/timeline.css";
import "./styles/watchlist.css";
import "./styles/scenarios.css";
import "./styles/evidence.css";
import "./styles/compact.css";

export const APP_NAME = "MEDIKA";
export const WORDMARK = "haven.";
export const TAGLINE = "Care begins at home.";

// Load local screens when needed. Keep Today and the shared family controls
// ready on launch, including when a protected profile closes and remounts.
const AddRecord = lazy(() => import("./screens/AddRecord").then(m => ({ default: m.AddRecord })));
const Ask = lazy(() => import("./screens/Ask").then(m => ({ default: m.Ask })));
const Health = lazy(() => import("./screens/Health").then(m => ({ default: m.Health })));
const Insights = lazy(() => import("./screens/Insights").then(m => ({ default: m.Insights })));
const Medicines = lazy(() => import("./screens/Medicines").then(m => ({ default: m.Medicines })));
const Records = lazy(() => import("./screens/Records").then(m => ({ default: m.Records })));
const SettingsScreen = lazy(() => import("./screens/Settings").then(m => ({ default: m.SettingsScreen })));
const Scenarios = lazy(() => import("./screens/Scenarios").then(m => ({ default: m.Scenarios })));
const Timeline = lazy(() => import("./screens/Timeline").then(m => ({ default: m.Timeline })));
const Visits = lazy(() => import("./screens/Visits").then(m => ({ default: m.Visits })));
const Watchlist = lazy(() => import("./screens/Watchlist").then(m => ({ default: m.Watchlist })));
const Welcome = lazy(() => import("./screens/Welcome").then(m => ({ default: m.Welcome })));

// If an installation changes while a window is open, a lazy import may no
// longer exist on disk. Do not display a route, patient details or a trace.
class ScreenBoundary extends Component<{ children: ReactNode }, { failed: boolean; retrying: boolean }> {
  state = { failed: false, retrying: false };
  private retry = async () => {
    if (this.state.retrying) return;
    this.setState({ retrying: true });
    // WebKit can retain a failed module across a page reload. Refresh only
    // the bundled scripts under this app's assets directory. Never replay
    // a request for a report, a question or an API endpoint.
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => ctrl.abort(), 2000);
    try {
      const assets = new URL("./assets/", window.location.href).href;
      const scripts = performance.getEntriesByType("resource")
        .map(entry => entry.name)
        .filter(name => name.startsWith(assets) && /^[\w-]+\.js$/.test(name.slice(assets.length)));
      await Promise.allSettled([...new Set(scripts)].slice(-20).map(script =>
        fetch(script, { cache: "reload", mode: "same-origin", redirect: "error", signal: ctrl.signal })
          .then(response => response.arrayBuffer())
      ));
    } catch {
      // A browser without Resource Timing can still reload the document.
    } finally {
      window.clearTimeout(timer);
      window.location.reload();
    }
  };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (this.state.failed) {
      return <div className="boot boot-error" role="alert">
        <p>Haven couldn’t open this screen. Reload to try again. Unsaved changes will be lost.</p>
        <Button onClick={this.retry} disabled={this.state.retrying}>{this.state.retrying ? "Reloading…" : "Reload Haven"}</Button>
      </div>;
    }
    return this.props.children;
  }
}

type Boot = { kind: "loading" } | { kind: "ok"; status: Status } | { kind: "error"; message: string };

function Screens() {
  const route = useRoute();
  const { settings, dataVersion, status } = useApp();
  const requested = route.path[0];
  const section = status.sample && (!requested || requested === "add" || requested === "settings")
    ? "sample" : requested ?? "today";
  let screen;
  switch (section) {
    case "sample":
      screen = status.sample ? <Sample /> : <Today />;
      break;
    case "ask":
      screen = <Ask key={route.askSession ?? 0} route={route} />;
      break;
    case "family":
      screen = <Family route={route} />;
      break;
    case "records":
      screen = <Records route={route} />;
      break;
    case "health":
      screen = <Health route={route} />;
      break;
    case "insights":
      screen = <Insights route={route} />;
      break;
    case "timeline":
      screen = <Timeline route={route} />;
      break;
    case "medicines":
      screen = <Medicines route={route} />;
      break;
    case "visits":
      screen = <Visits route={route} />;
      break;
    case "watchlist":
      screen = <Watchlist />;
      break;
    case "scenarios":
      screen = <Scenarios route={route} />;
      break;
    case "add":
      screen = <AddRecord route={route} />;
      break;
    case "settings":
      screen = <SettingsScreen route={route} />;
      break;
    default:
      screen = <Today />;
  }
  return (
    <Frame section={section === "welcome" ? "today" : section}>
      <div className="screen" key={`${section}-${settings?.units ?? "metric"}-${section === "ask" ? 0 : dataVersion}`}>
        <Suspense fallback={<div role="status" className="screen-loading">Opening…</div>}>{screen}</Suspense>
      </div>
    </Frame>
  );
}

function Gate() {
  const [boot, setBoot] = useState<Boot>({ kind: "loading" });
  const [tries, setTries] = useState(0);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .status(ctrl.signal)
      .then((status) => setBoot({ kind: "ok", status }))
      .catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        // The server may still be starting: try a few times quietly before saying so.
        if (tries < 4) {
          setTimeout(() => setTries((t) => t + 1), 800);
          return;
        }
        setBoot({ kind: "error", message: err instanceof ApiError ? err.message : "Haven is not answering." });
      });
    return () => ctrl.abort();
  }, [tries]);

  const splash = <div className="boot" role="status">
    <span className="boot-mark">MEDIKA<span className="wordmark-dot">.</span></span>
  </div>;
  if (boot.kind === "loading") return splash;
  if (boot.kind === "error") {
    return (
      <div className="boot boot-error">
        <span className="boot-mark">MEDIKA<span className="wordmark-dot">.</span></span>
        <p>{boot.message} If you just opened Haven, give it a moment.</p>
        <Button variant="primary" onClick={() => { setBoot({ kind: "loading" }); setTries(0); }}>
          Try again
        </Button>
      </div>
    );
  }
  const s = boot.status;
  return (
    <AppProvider initialStatus={s}>
      {!s.consent_accepted || !s.onboarding_done ? (
        <Suspense fallback={splash}>
          <Welcome onDone={(status) => setBoot({ kind: "ok", status })} />
        </Suspense>
      ) : (
        <Screens />
      )}
    </AppProvider>
  );
}

export function App() {
  const privacyVersion = usePrivacyVersion();
  return <ScreenBoundary key={privacyVersion}><Gate /></ScreenBoundary>;
}
