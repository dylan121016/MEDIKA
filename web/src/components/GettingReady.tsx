// What a control that needs MEDIKA's helper says while the one-time download is not finished
// (QA: "Explain this" was greyed out with only "Available once MEDIKA has finished getting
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
  const text = message ?? "";
  const cn = /(?:大约还剩|还剩|约需)\s*([^，。]*?\d[^，。]*?)\s*(?=，|。|$)/.exec(text);
  if (cn) return `约还需 ${cn[1]!.trim()}`;
  const m = /about (.+? left)/i.exec(text)?.[0];
  return m ? m.charAt(0).toLowerCase() + m.slice(1) : null;
}

/** Normalise the capability name to a Chinese phrase used inside sentences. */
function whatWords(what: string): string {
  if (/解读|explan/i.test(what)) return "解读";
  if (/回答|answer/i.test(what)) return "回答";
  if (/摘要|brief|summary/i.test(what)) return "摘要";
  return what;
}

/** `what`: what becomes possible ("explanations", "answers", "the brief"). */
export function GettingReady({ what: whatRaw, compact }: { what: string; compact?: boolean }) {
  const what = whatWords(whatRaw);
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
  if (!d) words = `MEDIKA 正在启动。${cap(what)}稍后即可使用。`;
  else if (d.state === "downloading") {
    const eta = etaWords(d.message);
    words = `MEDIKA 仍在准备中（${pct}%${eta ? `，${eta}` : ""}）。你可以先随便看看；准备完成后即可查看${what}。`;
  } else if (d.state === "paused") {
    words = `MEDIKA 的一次性下载已暂停于 ${pct}%。${cap(what)}将在完成后可用。`;
    action = { label: "继续" };
  } else if (d.state === "error") {
    words = `${d.message ?? "MEDIKA 的下载已停止。"} ${cap(what)}将在完成后可用。`;
    action = { label: "重试" };
  } else {
    words = `${cap(what)}需要 MEDIKA 的一次性下载${gb ? `（${gb} GB）` : ""}，目前尚未开始。`;
    action = { label: gb ? `准备 MEDIKA（${gb} GB）` : "准备 MEDIKA" };
  }
  return (
    <div className={`getting-ready${compact ? " is-compact" : ""}`} role="status">
      <p>
        <Icon name="download" size={15} />
        <span>{words}</span>
      </p>
      {d && (d.state === "downloading" || d.progress > 0) ? <Progress value={d.progress} label="MEDIKA 准备中" /> : null}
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
