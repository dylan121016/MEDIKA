// What a control that needs Haven's helper says while the one-time download is not finished
// (QA: "Explain this" was greyed out with only "Available once Haven has finished getting
// ready"). It says what is happening and how long, with live progress, and offers to start
// the download right there when it was never started. Nothing downloads without that click.

import { useState } from "react";
import { api } from "../api/client";
import { useApp } from "../app/state";
import { errorWords, toApiError } from "../lib/hooks";
import { Icon } from "./Icon";
import { Button, Progress } from "./ui";

/** "about 4 minutes left" from the runtime's progress message, when it has one. */
export function etaWords(message: string | null | undefined): string | null {
  const m = /about (.+? left)/i.exec(message ?? "")?.[0];
  return m ? m.charAt(0).toLowerCase() + m.slice(1) : null;
}

/** `what`: what becomes possible ("explanations", "answers", "the brief"). */
export function GettingReady({ what, compact }: { what: string; compact?: boolean }) {
  const { status, download, models, refreshModels } = useApp();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (status.ready || status.sample) return null;
  const d = download;
  const pct = d ? Math.round(d.progress * 100) : 0;
  const gb = d ? Math.round(d.totalGb) : null;
  const start = async () => {
    if (!d) return;
    setBusy(true);
    setError(null);
    try {
      for (const id of d.ids) {
        const m = models.find((x) => x.id === id);
        if (m && (m.state === "missing" || m.state === "error")) await api.downloadModel(id);
      }
      await refreshModels();
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  let words: string;
  let action: { label: string } | null = null;
  if (!d) words = `Haven is starting up. ${cap(what)} will work in a moment.`;
  else if (d.state === "downloading") {
    const eta = etaWords(d.message);
    words = `Haven is still getting ready (${pct}%${eta ? `, ${eta}` : ""}). You can look around; ${what} will be ready when it finishes.`;
  } else if (d.state === "paused") {
    words = `Haven's one-time download is paused at ${pct}%. ${cap(what)} will work once it finishes.`;
    action = { label: "Resume" };
  } else if (d.state === "error") {
    words = `${d.message ?? "Haven's download stopped."} ${cap(what)} will work once it finishes.`;
    action = { label: "Try again" };
  } else {
    words = `${cap(what)} need${/s$/.test(what) ? "" : "s"} Haven's one-time download${gb ? ` (${gb} GB)` : ""}, which has not started yet.`;
    action = { label: gb ? `Get Haven ready (${gb} GB)` : "Get Haven ready" };
  }
  return (
    <div className={`getting-ready${compact ? " is-compact" : ""}`} role="status">
      <p>
        <Icon name="download" size={15} />
        <span>{words}</span>
      </p>
      {d && (d.state === "downloading" || d.progress > 0) ? <Progress value={d.progress} label="Haven getting ready" /> : null}
      {action ? (
        <Button size="sm" variant={d?.state === "missing" ? "primary" : "secondary"} icon="download" busy={busy} onClick={() => void start()}>
          {action.label}
        </Button>
      ) : null}
      {error ? <p className="field-hint field-hint-error">{error}</p> : null}
    </div>
  );
}

function cap(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
