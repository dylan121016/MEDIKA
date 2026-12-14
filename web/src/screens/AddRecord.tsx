// Add a record: a big drop zone, guides for each place records come from, progress for
// each import, and the review of items Haven read from a document.

import { createContext, useCallback, useContext, useEffect, useRef, useState, type DragEvent } from "react";
import { api, previewUrl } from "../api/client";
import type { FileRef, HealthRecord, Import, RecordPatch } from "../api/types";
import { useApp } from "../app/state";
import { LabEntry } from "../components/LabEntry";
import { AppleHealthStep } from "../components/AppleHealthArt";
import { Avatar } from "../components/Avatar";
import { RangeBar } from "../components/Charts";
import { Icon, type IconName } from "../components/Icon";
import { DocumentViewer, ReadReportButton } from "../components/DocumentViewer";
import { Thumb } from "../components/Panel";
import { Button, EmptyState, ErrorNote, IconButton, Loading, Notice, PageHeader, Progress, Select, Sheet, TextInput, Working } from "../components/ui";
import { GUIDES, type Guide } from "../lib/guides";
import { QuickAddRow, num, unusualValue } from "../components/QuickAdd";
import { firstName, longDate, plural, possessive, rangeText, relativeDay, present, recordValue, isoDate, today, frequencyWords } from "../lib/format";
import { whoseRecords as whoseRecordsLabel } from "../components/Attach";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { pictureBox, sourcePage, usePdfPage } from "../lib/page";
import { navigate, type Route } from "../lib/router";
import { chooseSource, hasShell, openFilesNative, supportsSource, takeOpenedFiles, type LocalSource, type RefusedPath } from "../lib/shell";

const SOURCE_ICON: { [k: string]: IconName } = {
  apple_health: "apple",
  fhir: "portal",
  ccda: "portal",
  pdf: "document",
  image: "photo",
  dicom: "scan",
  text: "note",
  manual: "pencil",
};

// ---------------------------------------------------------------- live imports

/** Every import, kept current from /api/imports/events. */
const TRANSIENT = new Set(["queued", "reading"]);

/** Where the import controls lead. On Add a record they change the route; in the welcome flow
 *  (where the router is not mounted) they open the review in place (owner P1: "Check them"
 *  did nothing during setup). */
export interface ImportNav {
  openReview: (id: string) => void;
  /** After a review: the next waiting document of the same drop, else back. */
  finishReview: (id: string, batch?: string | null) => Promise<void>;
  exitReview: () => void;
  /** Opens Family to add a person; null where Family cannot be shown. */
  addPerson: (() => void) | null;
  /** The review's back link; null shows none (the caller gives its own way back). */
  backHref: string | null;
}

export const routeNav: ImportNav = {
  openReview: (id) => navigate(`/add/review/${id}`),
  finishReview: (id, batch) => nextInBatch(id, batch),
  exitReview: () => navigate("/add"),
  addPerson: () => navigate("/family"),
  backHref: "#/add",
};

export const ImportNavContext = createContext<ImportNav>(routeNav);

/** The next document of the same drop that waits for checking. */
export async function nextWaiting(id: string, batch: string | null | undefined): Promise<Import | null> {
  if (!batch) return null;
  const all = await api.imports().catch(() => [] as Import[]);
  return all.find((x) => x.id !== id && x.batch_id === batch && x.status === "needs_review" && (x.needs === "review" || !x.needs)) ?? null;
}

/** The import list, kept current by the event stream and, as a backstop, by polling: a row
 *  waiting or reading for more than 3 s without news is asked for directly, and the whole
 *  list is read again whenever the stream (re)connects (QA: a row stuck on "Checking who
 *  this is about…" while the server was already asking). */
export function useImports(pollMs = 3000) {
  const [list, setList] = useState<Import[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const seen = useRef(new Map<string, { at: number }>());
  const session = useRef<AbortController | null>(null);
  const generation = useRef(0);
  const updated = useRef(new Set<string>()); // events arriving during a full refresh
  const merge = useCallback((imp: Import) => {
    if (!imp?.id || !session.current || session.current.signal.aborted) return;
    seen.current.set(imp.id, { at: Date.now() });
    updated.current.add(imp.id);
    setList((l) => {
      const cur = l ?? [];
      const i = cur.findIndex((x) => x.id === imp.id);
      if (i === -1) return [imp, ...cur];
      const next = cur.slice();
      next[i] = { ...cur[i], ...imp };
      return next;
    });
  }, []);
  const reload = useCallback(() => {
    const signal = session.current?.signal;
    if (!signal || signal.aborted) return;
    const request = ++generation.current;
    updated.current.clear();
    api
      .imports(signal)
      .then((rows) => {
        if (signal.aborted || request !== generation.current) return;
        // A progress event can be newer than this fetch, even if the
        // response arrives last. Keep that row and refresh the others.
        const newer = new Set(updated.current);
        const at = Date.now();
        seen.current.clear();
        for (const id of newer) seen.current.set(id, { at });
        for (const row of rows) if (!newer.has(row.id)) seen.current.set(row.id, { at });
        setList((current) => {
          const fresh = new Map(current?.filter((x) => newer.has(x.id)).map((x) => [x.id, x]));
          const loaded = rows.map((row) => {
            const replacement = fresh.get(row.id);
            fresh.delete(row.id);
            return replacement ?? row;
          });
          return [...fresh.values(), ...loaded];
        });
        setError(null);
      })
      .catch((e) => {
        if (!signal.aborted && request === generation.current) setError(errorWords(toApiError(e)));
      });
  }, []);
  useEffect(() => {
    const ctrl = new AbortController();
    session.current = ctrl;
    reload();
    let stopped = false;
    (async () => {
      while (!stopped) {
        try {
          let first = true;
          for await (const ev of api.importEvents(ctrl.signal)) {
            if (stopped) break;
            if (first) {
              first = false;
              reload(); // anything that happened while we were not listening
            }
            if (ev.event === "import") merge(ev.data);
          }
        } catch {
          // fall through: reconnect below
        }
        if (stopped) break;
        await new Promise((r) => setTimeout(r, 2000));
        if (!stopped) reload();
      }
    })();
    const onAdded = () => reload();
    window.addEventListener("haven:imports-added", onAdded);
    return () => {
      stopped = true;
      ctrl.abort();
      session.current = null;
      window.removeEventListener("haven:imports-added", onAdded);
    };
  }, [reload, merge]);
  // Poll rows that have been "waiting" or "reading" for a while with no event.
  useEffect(() => {
    const t = setInterval(() => {
      const now = Date.now();
      for (const imp of list ?? []) {
        if (!TRANSIENT.has(imp.status) || imp.needs) continue;
        if (now - (seen.current.get(imp.id)?.at ?? 0) < pollMs) continue;
        const signal = session.current?.signal;
        if (!signal || signal.aborted) return;
        const ticket = { at: now };
        const request = generation.current;
        seen.current.set(imp.id, ticket);
        api.import(imp.id, signal).then((row) => {
          if (!signal.aborted && request === generation.current &&
              seen.current.get(imp.id) === ticket && row?.id === imp.id) merge(row);
        }, () => {});
      }
    }, Math.max(500, pollMs / 3));
    return () => clearInterval(t);
  }, [list, merge, pollMs]);
  return { list, error, reload };
}

/** Plain words for an import row: the server's sentence when it sent one. */
export function statusWords(i: Import): string {
  if (i.needs === "password") return i.message ?? "This file is protected with a password.";
  if (i.needs === "member") return i.message ?? "Haven could not tell whose this is.";
  switch (i.status) {
    case "queued":
      return "Waiting to start…";
    case "reading":
      return i.message ?? "Reading…";
    case "needs_review":
      return i.message ?? "Some items need checking";
    case "done":
      // The server's sentence, never one made up from counts (QA: "Added N" after every
      // item was left out on review), and never the review prompt once it is finished.
      return (i.message ?? "").replace(/\s*Please check the items Haven read from it\.?/, "").trim() || "Done.";
    case "failed":
      return i.message ?? "Haven could not read this file.";
  }
}

function PasswordForm({ imp, onDone }: { imp: Import; onDone: () => void }) {
  const [pw, setPw] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="import-password"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          await api.importPassword(imp.id, pw);
          onDone();
        } catch (err) {
          setError(errorWords(toApiError(err)));
        } finally {
          setBusy(false);
        }
      }}
    >
      <label htmlFor={`pw-${imp.id}`} className="sr-only">
        Password for {imp.label}
      </label>
      <TextInput id={`pw-${imp.id}`} type="password" value={pw} onChange={(e) => setPw(e.target.value)} placeholder="The PDF's password" />
      <Button type="submit" size="sm" variant="primary" busy={busy} disabled={!pw}>
        Open it
      </Button>
      {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : <p className="soft small">Portals often show it next to the download, for example under Requested Records in MyChart. Haven only uses it to open this file.</p>}
    </form>
  );
}

/** The file names someone Haven could not match: ask whose it is. */
function WhoseForm({ imp, onDone, defaultMember }: { imp: Import; onDone: () => void; defaultMember?: string | null }) {
  const { members, refreshMembers } = useApp();
  // Start from Haven's suggestion, else the person chosen above the drop zone.
  const [who, setWho] = useState(imp.suggested_member_id ?? defaultMember ?? "");
  useEffect(() => {
    if (!who && defaultMember) setWho(defaultMember);
  }, [defaultMember]); // eslint-disable-line react-hooks/exhaustive-deps
  const chosen = members.find((m) => m.id === who);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const p = imp.patient;
  return (
    <form
      className="import-password"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        try {
          await api.review(imp.id, { accept: [], reject: [], member_id: who });
          onDone();
        } catch (err) {
          setError(errorWords(toApiError(err)));
        } finally {
          setBusy(false);
        }
      }}
    >
      <label htmlFor={`who-${imp.id}`} className="sr-only">
        Whose records are these?
      </label>
      <Select id={`who-${imp.id}`} value={who} onChange={(e) => setWho(e.target.value)}>
        <option value="">Choose someone…</option>
        {members.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name}
          </option>
        ))}
      </Select>
      <Button type="submit" size="sm" variant="primary" busy={busy} disabled={!who}>
        {chosen ? `Add to ${whoseRecordsLabel(chosen)} records` : "Add to their records"}
      </Button>
      {error ? (
        <p className="field-hint field-hint-error" role="alert">{error}</p>
      ) : p?.name ? (
        <p className="soft small">
          {/* The server's caution already says whose it looks like; only say it when it did not. */}
          {!imp.message ? <>This looks like {possessive(p.name)} record{p.birth_date ? ` (born ${longDate(p.birth_date)})` : ""}. </> : null}
          {!imp.suggested_member_id && !members.some((m) => m.name.toLowerCase() === p.name!.toLowerCase()) ? (
            <button
              type="button"
              className="link-quiet"
              onClick={async () => {
                try {
                  const m = await api.createMember({ name: p.name!, birth_date: p.birth_date ?? null, sex: p.sex ?? null });
                  await refreshMembers();
                  setWho(m.id);
                } catch (err) {
                  setError(errorWords(toApiError(err)));
                }
              }}
            >
              Add {firstName(p.name)} to Haven
            </button>
          ) : null}
        </p>
      ) : !members.length ? (
        <AddSomeoneFirst />
      ) : null}
    </form>
  );
}

/** True when a file's name and a person's plausibly name the same person (as the server). */
export function namesAgree(a?: string | null, b?: string | null): boolean {
  const toks = (x?: string | null) =>
    new Set(((x ?? "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().match(/[a-z]+/g) ?? []).filter((t) => t.length > 1));
  const ta = toks(a);
  const tb = toks(b);
  return [...ta].some((t) => tb.has(t));
}

/** The server's "This file names X. If that is not Y, you can move…" once it no longer
 *  applies (moved to the right person, or the names agree). */
export function withoutNameCaution(text: string): string {
  return text.replace(/\s*This (file|page) names [^.]+\.\s*If that is not [^,]+, you can move (these records|it) to the right person\./, "").trim() || "Done.";
}

/** Move every record of a finished import to someone else, or remove the import. */
function ImportManage({ imp, caution, onDone }: { imp: Import; caution: boolean; onDone: () => void }) {
  const { members, memberById, toast, dataChanged } = useApp();
  const others = members.filter((m) => m.id !== imp.member_id);
  const [mode, setMode] = useState<"idle" | "move" | "remove">(caution ? "move" : "idle");
  const [to, setTo] = useState(imp.suggested_member_id && imp.suggested_member_id !== imp.member_id ? imp.suggested_member_id : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const added = Object.entries(imp.counts ?? {}).reduce((s, [k, n]) => s + (k === "suggestions" ? 0 : n), 0);
  /** `f` returns false when nothing changed (a move with nothing to move). */
  const run = async (f: () => Promise<void | boolean>) => {
    setBusy(true);
    setError(null);
    try {
      if ((await f()) === false) return;
      dataChanged();
      onDone();
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  if (mode === "move") {
    return (
      <div className={`import-manage${caution ? " is-caution" : ""}`} role="group" aria-label="Move these records">
        <label htmlFor={`move-${imp.id}`}>Move these records to</label>
        <Select id={`move-${imp.id}`} value={to} onChange={(e) => setTo(e.target.value)}>
          <option value="">Choose someone…</option>
          {others.map((m) => (
            <option key={m.id} value={m.id}>{m.name}</option>
          ))}
        </Select>
        <Button
          size="sm"
          variant="primary"
          busy={busy}
          disabled={!to}
          onClick={() =>
            void run(async () => {
              const r = await api.moveImport(imp.id, to);
              // The server's words: "Moved 12 records to Ben." or "Nothing to move. …"
              toast(r.message || `Moved to ${memberById(to) ? whoseRecordsLabel(memberById(to)!) : "their"} records`);
              setMode("idle");
              return r.moved > 0;
            })
          }
        >
          Move
        </Button>
        {caution ? (
          <Button size="sm" variant="quiet" disabled={busy} onClick={() => setMode("idle")}>They are right</Button>
        ) : (
          <Button size="sm" variant="quiet" disabled={busy} onClick={() => setMode("idle")}>Cancel</Button>
        )}
        {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : null}
      </div>
    );
  }
  if (mode === "remove") {
    return (
      <div className="import-manage" role="group" aria-label="Remove this import">
        <span>
          Remove {imp.label ?? "this file"}{added ? ` and the ${plural(added, "record")} it added` : ""}? This cannot be undone.
        </span>
        <Button
          size="sm"
          variant="danger"
          busy={busy}
          onClick={() =>
            void run(async () => {
              await api.deleteImport(imp.id);
              toast(`Removed ${imp.label ?? "the file"}`);
            })
          }
        >
          Remove
        </Button>
        <Button size="sm" variant="quiet" disabled={busy} onClick={() => setMode("idle")}>Cancel</Button>
        {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : null}
      </div>
    );
  }
  return (
    <div className="import-manage is-quiet">
      {others.length ? (
        <button type="button" className="link-quiet" onClick={() => setMode("move")}>Move these records to…</button>
      ) : null}
      <button type="button" className="link-quiet" onClick={() => setMode("remove")}>Remove this import</button>
    </div>
  );
}

function ImportRow({ i, defaultMember, reload, inBatch }: { i: Import; defaultMember?: string | null; reload: () => void; inBatch?: boolean }) {
  const { memberById, toast } = useApp();
  const nav = useContext(ImportNavContext);
  const [stopping, setStopping] = useState(false);
  const m = memberById(i.member_id);
  const working = i.status === "queued" || i.status === "reading";
  useEffect(() => {
    if (!working) setStopping(false);
  }, [working]);
  // The file names someone else than the person it was filed for: say so, offer to move.
  // Only when the server's sentence still raises it: after the person said whose it is, the
  // server keeps a quiet "This page names X." with no "If that is not …", and so do we.
  const caution =
    i.status === "done" && !!m && /This (file|page) names [^.]+\.\s*If that is not /.test(i.message ?? "") && !!i.patient?.name && !namesAgree(m.name, i.patient.name);
  return (
    <li className={`import-item is-${i.status}`}>
      <span className="import-icon" aria-hidden="true">
        <Icon name={SOURCE_ICON[i.source] ?? "document"} size={18} />
      </span>
      <div className="import-main">
        <div className="import-top">
          <span className="import-names">
            <strong className="import-label">{i.label ?? "A file"}</strong>
            {i.origin ? <span className="import-origin">From {i.origin}</span> : null}
          </span>
          {m ? (
            <span className="import-who">
              <Avatar member={m} size={18} /> {firstName(m.name)}
            </span>
          ) : null}
          <span className="soft small">{relativeDay(i.created_at)}</span>
        </div>
        {working ? <Progress value={i.progress} label={`Reading ${i.label ?? "the file"}`} /> : null}
        <p className={`import-status${i.status === "needs_review" ? " is-discuss" : ""}${caution ? " is-caution" : ""}`} aria-live="polite">
          {caution ? <Icon name="info" size={14} /> : i.status === "done" ? <Icon name="check" size={14} /> : null}
          {stopping && working ? "Stopping…" : caution || i.status !== "done" ? statusWords(i) : withoutNameCaution(statusWords(i))}
        </p>
        {i.status === "done" && suggestionsOf(i) ? (
          <button type="button" className="link-quiet small import-suggest" onClick={() => nav.openReview(i.id)}>
            {suggestionsOf(i) === 1 ? "1 thing mentioned in your notes that you may want to add" : `${suggestionsOf(i)} things mentioned in your notes that you may want to add`}
          </button>
        ) : null}
        {i.needs === "password" ? <PasswordForm imp={i} onDone={reload} /> : null}
        {i.needs === "member" && !inBatch ? <WhoseForm imp={i} onDone={reload} defaultMember={defaultMember} /> : null}
        {i.status === "done" ? <ImportManage imp={i} caution={caution} onDone={reload} /> : null}
        {i.needs === "password" || i.needs === "member" ? (
          <div className="import-manage is-quiet">
            <button
              type="button"
              className="link-quiet"
              onClick={() =>
                void api.deleteImport(i.id).then(
                  () => {
                    toast(`Removed ${i.label ?? "the file"}`);
                    reload();
                  },
                  (e) => toast(errorWords(toApiError(e))),
                )
              }
            >
              Remove this file
            </button>
          </div>
        ) : null}
      </div>
      {working ? (
        <Button
          size="sm"
          variant="quiet"
          disabled={stopping}
          onClick={() => {
            setStopping(true);
            void api.cancelImport(i.id).catch(() => setStopping(false));
          }}
        >
          {stopping ? "Stopping…" : "Stop"}
        </Button>
      ) : i.status === "failed" && i.file_id ? (
        <Button size="sm" variant="quiet" icon="refresh" onClick={() => void api.retryImport(i.id).then(reload, () => {})}>
          Try again
        </Button>
      ) : null}
      {!caution && i.status === "done" && (i.source === "pdf" || i.source === "image") && !!i.counts.labs &&
        i.file_id && m && nav.backHref && <ReadReportButton fileId={i.file_id} memberId={m.id} name={i.label || undefined} />}
      {i.status === "needs_review" && (i.needs === "review" || !i.needs) ? (
        <Button size="sm" variant="primary" onClick={() => nav.openReview(i.id)}>
          Check them
        </Button>
      ) : null}
    </li>
  );
}

/** A file's reason without the "Who is it for?" the batch form already asks. */
export function reasonOnly(message: string): string {
  return message.replace(/\s*Who is it for\?$/, "").trim() || message;
}

/** No one in the family yet: the only way on is to add the person first. */
function AddSomeoneFirst() {
  const nav = useContext(ImportNavContext);
  if (!nav.addPerson) return null;
  const add = nav.addPerson;
  return (
    <p className="soft small">
      <button type="button" className="link-quiet" onClick={add}>
        Add someone to your family
      </button>
    </p>
  );
}

/** "These 6 files need a person. All of these are for …" */
function BatchWhose({ items, defaultMember, onDone }: { items: Import[]; defaultMember?: string | null; onDone: () => void }) {
  const { members, memberById, toast } = useApp();
  const [who, setWho] = useState(items.find((i) => i.suggested_member_id)?.suggested_member_id ?? defaultMember ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chosen = memberById(who);
  const origin = items.find((i) => i.origin)?.origin;
  return (
    <form
      className="import-batch"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(null);
        try {
          for (const i of items) await api.review(i.id, { accept: [], reject: [], member_id: who });
          toast(`${plural(items.length, "file")} going to ${chosen ? whoseRecordsLabel(chosen) : "their"} records`);
          onDone();
        } catch (err) {
          setError(errorWords(toApiError(err)));
        } finally {
          setBusy(false);
        }
      }}
    >
      <p>
        <strong>{plural(items.length, "file")}</strong>
        {origin ? ` from ${origin}` : ""} need to know whose records they are.
      </p>
      {/* Each file with the server's reason ("This page has no name on it"). */}
      <ul className="import-batch-files">
        {items.map((i) => (
          <li key={i.id}>
            <span className="import-batch-name">{i.label ?? "A file"}</span>
            {i.message ? <span className="soft small"> {reasonOnly(i.message)}</span> : null}
          </li>
        ))}
      </ul>
      <label htmlFor={`batch-${items[0]!.id}`}>All of these are for</label>
      <Select id={`batch-${items[0]!.id}`} value={who} onChange={(e) => setWho(e.target.value)}>
        <option value="">Choose someone…</option>
        {members.map((m) => (
          <option key={m.id} value={m.id}>{m.name}</option>
        ))}
      </Select>
      <Button type="submit" size="sm" variant="primary" busy={busy} disabled={!who}>
        {chosen ? `Add to ${whoseRecordsLabel(chosen)} records` : "Add to their records"}
      </Button>
      {error ? <p className="field-hint field-hint-error" role="alert">{error}</p> : !members.length ? <AddSomeoneFirst /> : null}
    </form>
  );
}

const COUNT_WORDS: [string, string, string][] = [
  ["labs", "lab result", "lab results"], ["vitals", "measurement", "measurements"],
  ["medications", "medicine", "medicines"], ["conditions", "condition", "conditions"],
  ["allergies", "allergy", "allergies"], ["immunizations", "vaccine", "vaccines"],
  ["procedures", "procedure", "procedures"], ["visits", "visit", "visits"],
  ["documents", "document", "documents"], ["images", "image", "images"],
  ["notes", "note", "notes"], ["symptoms", "symptom", "symptoms"],
];

/** "2 conditions, 37 vaccines and 12 visits", in the server's order and words (importers' describe_counts). */
export function countWords(counts: { [k: string]: number }): string {
  const parts = COUNT_WORDS.filter(([k]) => (counts[k] ?? 0) > 0).map(([k, one, many]) => plural(counts[k]!, one, many));
  return parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : (parts[0] ?? "");
}

function sumCounts(items: Import[], key: "counts" | "already_had"): { [k: string]: number } {
  const out: { [k: string]: number } = {};
  // counts.suggestions is what waits, not what was added (importers, L13).
  for (const i of items) for (const [k, n] of Object.entries(i[key] ?? {})) if (typeof n === "number" && k !== "suggestions") out[k] = (out[k] ?? 0) + n;
  return out;
}

/** One dropped file (a portal zip with 37 summaries, a folder) is one row, not one per document. */
export type ImportEntry = { kind: "one"; imp: Import } | { kind: "file"; id: string; name: string; items: Import[] };

export function groupImports(list: Import[]): ImportEntry[] {
  const groups = new Map<string, Import[]>();
  for (const i of list) if (i.batch_id && i.origin) groups.set(`${i.batch_id}|${i.origin}`, [...(groups.get(`${i.batch_id}|${i.origin}`) ?? []), i]);
  const out: ImportEntry[] = [];
  const done = new Set<string>();
  for (const i of list) {
    const key = i.batch_id && i.origin ? `${i.batch_id}|${i.origin}` : null;
    const items = key ? groups.get(key)! : null;
    if (!key || !items || items.length < 2) out.push({ kind: "one", imp: i });
    else if (!done.has(key)) {
      done.add(key);
      out.push({ kind: "file", id: key, name: i.origin!, items });
    }
  }
  return out;
}

/** The whole dropped file in one sentence: what it added, what was there before, what is left. */
export function fileWords(items: Import[]): string {
  const total = items.length;
  const working = items.filter((i) => i.status === "queued" || i.status === "reading").length;
  if (working) return `Reading ${Math.min(total, total - working + 1)} of ${total}…`;
  // `counts` is what each document added; repeats inside the same download are in neither
  // counts nor already_had (importers). Documents are left out: one per distinct file.
  const { documents: _docs, ...addedCounts } = sumCounts(items, "counts");
  const added = countWords(addedCounts);
  const before = countWords(sumCounts(items, "already_had"));
  const failed = items.filter((i) => i.status === "failed").length;
  const waiting = items.filter((i) => i.status === "needs_review" && (i.needs === "review" || !i.needs)).length;
  const whose = items.some((i) => i.needs === "member");
  const parts = [
    added ? `Added ${added}.` : before ? "Nothing new to add." : "",
    before ? `${before[0]!.toUpperCase()}${before.slice(1)} ${/^1 /.test(before) && !before.includes(" and ") ? "was" : "were"} already in Haven.` : "",
    waiting ? `${plural(waiting, "document")} ${waiting === 1 ? "has" : "have"} items to check.` : "",
    whose ? "Waiting for you to say whose records these are." : "",
    failed ? `${plural(failed, "document")} could not be read.` : "",
  ].filter(Boolean);
  return parts.join(" ") || "Nothing new: everything was already in this download.";
}

function FileRow({ name, items, defaultMember, reload, batched }: { name: string; items: Import[]; defaultMember?: string | null; reload: () => void; batched: Set<string> }) {
  const { memberById, toast } = useApp();
  const nav = useContext(ImportNavContext);
  const [removing, setRemoving] = useState(false);
  const [busy, setBusy] = useState(false);
  const total = items.length;
  const working = items.filter((i) => i.status === "queued" || i.status === "reading").length;
  const waiting = items.filter((i) => i.status === "needs_review" && (i.needs === "review" || !i.needs));
  // The documents' author (importers' `source_org`, when they send it).
  const orgs = [...new Set(items.map((i) => (i as Import & { source_org?: string | null }).source_org).filter(Boolean))];
  const people = [...new Set(items.map((i) => i.member_id).filter(Boolean))];
  const m = people.length === 1 ? memberById(people[0]) : undefined;
  const addedN = Object.values(sumCounts(items, "counts")).reduce((a, n) => a + n, 0);
  const first = items.reduce((a, i) => (i.created_at < a ? i.created_at : a), items[0]!.created_at);
  const removeAll = async () => {
    setBusy(true);
    try {
      for (const i of items) await api.deleteImport(i.id);
      toast(`Removed ${name}`);
      reload();
    } catch (e) {
      toast(errorWords(toApiError(e)));
      reload();
    } finally {
      setBusy(false);
      setRemoving(false);
    }
  };
  return (
    <li className="import-item import-file">
      <span className="import-icon" aria-hidden="true">
        <Icon name="records" size={18} />
      </span>
      <div className="import-main">
        <div className="import-top">
          <span className="import-names">
            <strong className="import-label">{name}</strong>
            <span className="import-origin">
              {plural(total, "document")}
              {orgs.length === 1 ? ` from ${orgs[0]}` : ""}
            </span>
          </span>
          {m ? (
            <span className="import-who">
              <Avatar member={m} size={18} /> {firstName(m.name)}
            </span>
          ) : null}
          <span className="soft small">{relativeDay(first)}</span>
        </div>
        {working ? <Progress value={(total - working) / total} label={`Reading ${name}`} /> : null}
        <p className="import-status" aria-live="polite">
          {!working ? <Icon name="check" size={14} /> : null}
          {fileWords(items)}
        </p>
        {!working && items.some((i) => i.status === "done" && suggestionsOf(i)) ? (
          (() => {
            const n = items.reduce((t, i) => t + (i.status === "done" ? suggestionsOf(i) : 0), 0);
            const first = items.find((i) => i.status === "done" && suggestionsOf(i))!;
            return (
              <button type="button" className="link-quiet small import-suggest" onClick={() => nav.openReview(first.id)}>
                {n === 1 ? "1 thing mentioned in your notes that you may want to add" : `${n} things mentioned in your notes that you may want to add`}
              </button>
            );
          })()
        ) : null}
        {!working ? (
          removing ? (
            <div className="import-manage" role="group" aria-label="Remove this import">
              <span>
                Remove {name}{addedN ? ` and the ${plural(addedN, "record")} it added` : ""}? This cannot be undone.
              </span>
              <Button size="sm" variant="danger" busy={busy} onClick={() => void removeAll()}>
                Remove
              </Button>
              <Button size="sm" variant="quiet" onClick={() => setRemoving(false)}>
                Keep it
              </Button>
            </div>
          ) : (
            <div className="import-manage is-quiet">
              <button type="button" className="link-quiet" onClick={() => setRemoving(true)}>
                Remove this import
              </button>
            </div>
          )
        ) : null}
        {/* Open by itself when a document asks something only its own row can answer. */}
        <details className="import-docs" open={items.some((i) => (i.needs === "member" && !batched.has(i.id)) || i.needs === "password") || undefined}>
          <summary className="link-quiet small">Show the {plural(total, "document")}</summary>
          <ul>
            {items.map((i, n) => (
              // Inside the file's row: numbered, without repeating where they came from.
              <ImportRow key={i.id} i={{ ...i, origin: null, label: `${i.label ?? "Document"}, ${n + 1} of ${total}` }} defaultMember={defaultMember} reload={reload} inBatch={batched.has(i.id)} />
            ))}
          </ul>
        </details>
      </div>
      {waiting.length ? (
        <Button size="sm" variant="primary" onClick={() => nav.openReview(waiting[0]!.id)}>
          Check them
        </Button>
      ) : null}
    </li>
  );
}

export function ImportList({ compact, defaultMember }: { compact?: boolean; defaultMember?: string | null }) {
  const { list, error, reload } = useImports();
  if (error) return <ErrorNote message={error} onRetry={reload} />;
  if (!list) return compact ? null : <Loading>Checking what has been added…</Loading>;
  const recent = (i: Import) => Date.now() - new Date(i.created_at).getTime() < 3_600_000 || i.status !== "done";
  const entries = groupImports(list);
  // Compact (Today, setup): everything that needs the person first, never cut off; then up
  // to four recent ones (a waiting page must never be hidden below finished rows).
  const acting = (i: Import) => i.status === "needs_review" || i.status === "failed" || i.status === "queued" || i.status === "reading";
  const needsYou = (e: ImportEntry) => (e.kind === "one" ? acting(e.imp) : e.items.some(acting));
  const shown = compact
    ? [...entries.filter(needsYou), ...entries.filter((e) => !needsYou(e) && (e.kind === "one" ? recent(e.imp) : e.items.some(recent))).slice(0, Math.max(0, 4 - entries.filter(needsYou).length))]
    : entries.slice(0, 12);
  if (!shown.length) return null;
  // Several files from one drop that all need a person: one question for all of them.
  const byBatch = new Map<string, Import[]>();
  for (const i of list) if (i.needs === "member" && i.batch_id) byBatch.set(i.batch_id, [...(byBatch.get(i.batch_id) ?? []), i]);
  const batches = [...byBatch.entries()].filter(([, items]) => items.length > 1).map(([id, items]) => ({ id, items }));
  const batched = new Set(batches.flatMap((b) => b.items.map((i) => i.id)));
  return (
    <section className="imports" aria-label="What you have added">
      {!compact ? <h2 className="group-title">Recently added</h2> : null}
      {batches.map((b) => (
        <BatchWhose key={b.id} items={b.items} defaultMember={defaultMember} onDone={reload} />
      ))}
      <ul>
        {shown.map((e) =>
          e.kind === "one" ? (
            <ImportRow key={e.imp.id} i={e.imp} defaultMember={defaultMember} reload={reload} inBatch={batched.has(e.imp.id)} />
          ) : (
            <FileRow key={e.id} name={e.name} items={e.items} defaultMember={defaultMember} reload={reload} batched={batched} />
          ),
        )}
      </ul>
    </section>
  );
}

// ---------------------------------------------------------------- drop zone

export function DropZone({
  memberId: initial,
  compact,
  onImported,
  onMemberChange,
}: {
  memberId: string | null;
  compact?: boolean;
  onImported?: (n: number) => void;
  onMemberChange?: (id: string | null) => void;
}) {
  const { members, toast } = useApp();
  const [memberId, setMemberIdState] = useState<string | null>(initial);
  const setMemberId = (id: string | null) => {
    setMemberIdState(id);
    onMemberChange?.(id);
  };
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<RefusedPath[]>([]);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => setMemberIdState(initial), [initial]);

  const send = async (files: File[]) => {
    if (!files.length) return;
    setBusy(true);
    setError(null);
    try {
      const added = await api.importFiles(files, memberId);
      window.dispatchEvent(new Event("haven:imports-added"));
      onImported?.(added.length);
      toast(files.length === 1 ? `Reading ${files[0]!.name}…` : `Reading ${files.length} files…`);
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };
  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    void send(Array.from(e.dataTransfer.files ?? []));
  };
  const choose = async () => {
    const r = await openFilesNative(memberId);
    if (r === null) return input.current?.click();
    // Files the server would not take stay listed with its reason (shell: they vanished).
    setRefused(r.refused);
    if (r.imported) {
      window.dispatchEvent(new Event("haven:imports-added"));
      onImported?.(r.imported);
      toast(r.imported === 1 ? "Reading 1 file…" : `Reading ${r.imported} files…`);
    }
  };

  return (
    <div className={`dropzone-wrap${compact ? " is-compact" : ""}`}>
      <div
        className={`dropzone${over ? " is-over" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        <span className="dropzone-icon" aria-hidden="true">
          <Icon name="upload" size={26} />
        </span>
        <p className="dropzone-title">{over ? "Let go to add" : "Drop a report or export here"}</p>
        <p className="dropzone-sub">
          Add PDFs, photos, lab spreadsheets, HL7 reports, portal downloads or Apple Health exports.
          {hasShell() ? " You can also add folders and ZIP files." : " ZIP files work here too. Use the Mac app for folders and imaging CDs."}
        </p>
        <Button variant="primary" onClick={choose} busy={busy}>
          Choose files
        </Button>
        <input ref={input} type="file" multiple hidden onChange={(e) => { void send(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
      </div>
      {members.length > 1 && !compact ? (
        <div className="dropzone-who">
          <label htmlFor="drop-who">These records are for</label>
          <Select id="drop-who" value={memberId ?? ""} onChange={(e) => setMemberId(e.target.value || null)}>
            <option value="">Let Haven work it out from the file</option>
            {members.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </Select>
        </div>
      ) : null}
      {error ? <Notice>{error}</Notice> : null}
      {refused.length ? (
        <section className="waiting refused" aria-label="Not added">
          <h2 className="group-title">{refused.length === 1 ? "1 file was not added" : `${refused.length} files were not added`}</h2>
          <ul>
            {refused.map((f) => (
              <li key={f.path}>
                <Icon name="document" size={16} />
                <span>{f.path.split("/").pop()}</span>
                <span className="field-hint field-hint-error">{f.message}</span>
              </li>
            ))}
          </ul>
          <Button size="sm" variant="quiet" onClick={() => setRefused([])}>
            Dismiss
          </Button>
        </section>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- guides

function GuideSheet({ guide, onClose }: { guide: Guide | null; onClose: () => void }) {
  return (
    <Sheet open={!!guide} onClose={onClose} title={guide ? `From ${guide.title}` : ""} subtitle={guide?.short} wide={!!guide?.illustrated}>
      {guide ? (
        <div className="guide">
          <p className="guide-gets">
            <strong>You end up with</strong>
            {guide.gets}
          </p>
          {guide.id === "lab-csv" && (
            <div className="csv-example">
              <strong>Example with fictional data</strong>
              <pre tabIndex={0} aria-label="CSV example">{"Test,Result,Units,Date,Range,Flag,Lab\nFerritin,38,ng/mL,2026-01-04,15-150,N,Example Lab"}</pre>
            </div>
          )}
          <ol className={`guide-steps${guide.illustrated ? " is-illustrated" : ""}`}>
            {guide.steps.map((s, i) => (
              <li key={i}>
                {guide.illustrated ? <AppleHealthStep step={i} /> : null}
                <span className="guide-step-n num" aria-hidden="true">
                  {i + 1}
                </span>
                <p>{s}</p>
              </li>
            ))}
          </ol>
          <div className="guide-pitfall">
            <h3>If it goes wrong</h3>
            <p>{guide.pitfall}</p>
          </div>
          {guide.notes.length ? (
            <div className="guide-notes">
              <h3>Good to know</h3>
              <ul>
                {guide.notes.map((n, i) => (
                  <li key={i}>{n}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {guide.id === "android"
            ? <p className="soft small">You can also open a clinic’s FHIR file on the phone without giving Haven access to Health Connect.</p>
            : <p className="soft small">Checked against each company's help pages in December 2026. If menus change, look for Download, Share, Records or Health summary.</p>}
        </div>
      ) : null}
    </Sheet>
  );
}

export function SourceGuides({ compact }: { compact?: boolean }) {
  const [open, setOpen] = useState<Guide | null>(null);
  const list = compact ? GUIDES.filter((g) => ["apple-health", "mychart", "quest", "paper"].includes(g.id)) : GUIDES;
  return (
    <section className="guides" aria-label="Where to find your records">
      <h2 className="group-title">{compact ? "Where to find your records" : "How to get your records"}</h2>
      <ul className={`guide-tiles${compact ? " is-compact" : ""}`}>
        {list.map((g) => (
          <li key={g.id}>
            <button type="button" className="guide-tile" onClick={() => setOpen(g)}>
              <span className="guide-tile-icon" aria-hidden="true">
                <Icon name={g.icon} size={20} />
              </span>
              <span className="guide-tile-text">
                <strong>{g.title}</strong>
                <span className="soft small">{g.short}</span>
              </span>
              <Icon name="chevronRight" size={16} className="series-chevron" />
            </button>
          </li>
        ))}
      </ul>
      <GuideSheet guide={open} onClose={() => setOpen(null)} />
    </section>
  );
}

// ---------------------------------------------------------------- review

type Decision = "accept" | "reject" | null;

const FIELD_WORDS: { [k: string]: string } = {
  title: "Name", value_num: "Value", value_text: "Value", unit: "Unit", occurred_at: "Date", ended_at: "End date", status: "Status",
  ref_low: "Usual range from", ref_high: "Usual range to", ref_text: "Usual range", provider: "From",
  "detail.dose": "Dose", "detail.frequency": "How often", "detail.reaction": "Reaction", "detail.severity": "How bad", "detail.on_hold": "On hold", "detail.as_needed": "As needed",
};

/** A proposal to change a record the person already has (vault: detail.updates + changes). */
export function proposalChanges(r: HealthRecord): { field: string; label: string; from: string; to: string }[] | null {
  if (!r.detail?.updates) return null;
  const changes = (r.detail.changes ?? {}) as { [field: string]: [unknown, unknown] };
  const words = (field: string, v: unknown): string => {
    if (v === null || v === undefined || v === "") return "nothing";
    if (field === "occurred_at" || field === "ended_at") return longDate(String(v));
    if (field === "detail.frequency") return frequencyWords(String(v));
    if (typeof v === "boolean") return v ? "yes" : "no";
    return String(v);
  };
  return Object.entries(changes).map(([field, [from, to]]) => ({ field, label: FIELD_WORDS[field] ?? field.replace(/^detail\./, "").replace(/_/g, " "), from: words(field, from), to: words(field, to) }));
}

function ProposalLines({ r }: { r: HealthRecord }) {
  const lines = proposalChanges(r) ?? [];
  return (
    <ul className="review-changes" aria-label="What would change">
      {lines.map((c) => (
        <li key={c.field}>
          <span className="soft">{c.label}:</span> <s>{c.from}</s> <span aria-hidden="true">→</span>
          <span className="sr-only">to</span> <strong>{c.to}</strong>
        </li>
      ))}
    </ul>
  );
}

/** Why an item needs its own tick, in the server's words (detail.review_reason). */
export function reviewReason(r: HealthRecord): string | null {
  // Flagged = held for review and carrying a reason (importers' rule).
  return r.held ? present(r.detail?.review_reason) : null;
}

const STOPPED = new Set(["stopped", "completed", "inactive", "discontinued", "ended"]);

/** Whether Haven thinks a medicine is being taken, in plain words. */
export function takingWords(r: HealthRecord): string | null {
  if (r.kind !== "medication") return null;
  const st = (r.status ?? "").toLowerCase().replace(/[-\s]/g, "_");
  // On hold is saved as stopped plus detail.on_hold (importers), so check it first.
  if (r.detail?.on_hold === true || st === "on_hold" || st === "suspended" || st === "paused") return "On hold";
  if (STOPPED.has(st)) return "Stopped";
  if (r.detail?.as_needed === true || st === "as_needed" || st === "prn") return "As needed";
  if (st === "active") return "Being taken";
  return null;
}

const TAKING: { value: string; label: string }[] = [
  { value: "active", label: "Being taken" },
  { value: "stopped", label: "Stopped" },
  { value: "on-hold", label: "On hold" },
  { value: "as-needed", label: "As needed" },
];

/** "Above the usual range" / "Below…", from the flag or the numbers. */
export function rangeMark(r: HealthRecord): { dir: "above" | "below"; words: string } | null {
  const v = r.value_num;
  const hi = r.flag === "high" || r.flag === "critical_high" || (v != null && r.ref_high != null && v > r.ref_high);
  const lo = r.flag === "low" || r.flag === "critical_low" || (v != null && r.ref_low != null && r.ref_low > 0 && v < r.ref_low);
  if (hi) return { dir: "above", words: "Above the usual range" };
  if (lo) return { dir: "below", words: "Below the usual range" };
  return null;
}

/** "Hives, swelling": the reactions an allergy line names. */
export function reactionWords(r: HealthRecord): string | null {
  const list = Array.isArray(r.detail?.reactions) ? (r.detail.reactions as unknown[]).map((x) => present(x)).filter(Boolean) : [];
  return list.length ? list.join(", ") : present(r.detail?.reaction);
}

/** What the page may say instead, from the model's second look; shown, never applied. */
export function secondLookSays(r: HealthRecord): string | null {
  const sl = r.detail?.second_look as { verdict?: string; page_says?: unknown } | undefined;
  return sl && sl.verdict !== "yes" ? present(sl.page_says) : null;
}

/** Where on the page the usual range came from (importers' detail.range_from). */
export function rangeFromWords(r: HealthRecord): string | null {
  const from = present(r.detail?.range_from);
  if (from === "range column") return "From the page's range column.";
  if (from === "band table") {
    const band = present(r.detail?.range_band);
    return `From the page's table of ranges${band ? `, the row for ${band.charAt(0).toLowerCase() + band.slice(1)}` : ""}.`;
  }
  return null;
}

/** The usual range with the group it applies to: "70 to 99 mg/dL, for adults". */
export function rangeWithBand(r: HealthRecord): string | null {
  // The same unit words as the value ("thousand/µL" on both, not "x10E3/uL" on one).
  const range = rangeText(r.ref_low, r.ref_high, r.display_unit || r.unit) || present(r.ref_text);
  if (!range) return null;
  // The label as printed ("2-6 y", "Female", "Adult"): worded here.
  const band = present(r.detail?.range_band) ?? present(r.detail?.range_label);
  if (!band) return range;
  const soft = /^[A-Z][a-z]/.test(band) ? band.charAt(0).toLowerCase() + band.slice(1) : band; // "Female" -> "female"
  return `${range}, ${/^for /i.test(soft) ? soft : `for ${soft}`}`;
}

function ReviewItem({
  r,
  decision,
  onDecide,
  onFixed,
  flagged,
  picture,
  selected,
  onSelect,
  onOpenLine,
  draft,
  times,
}: {
  draft?: boolean;
  /** The same item appears this many times in the file (shown once, decided together). */
  times?: number;
  r: HealthRecord;
  decision: Decision;
  onDecide: (d: Decision) => void;
  onFixed: (r: HealthRecord) => void;
  flagged?: boolean;
  picture?: boolean;
  selected?: boolean;
  onSelect?: () => void;
  onOpenLine?: () => void;
}) {
  const [fixing, setFixing] = useState(false);
  const [title, setTitle] = useState(r.title);
  const [value, setValue] = useState(r.value_num != null ? String(r.value_num) : r.value_text ?? "");
  const [unit, setUnit] = useState(r.unit ?? "");
  const [date, setDate] = useState((r.occurred_at ?? "").slice(0, 10));
  const [low, setLow] = useState(r.ref_low != null ? String(r.ref_low) : "");
  const [high, setHigh] = useState(r.ref_high != null ? String(r.ref_high) : "");
  const [dose, setDose] = useState(present(r.detail?.dose) ?? "");
  const [often, setOften] = useState(present(r.detail?.frequency) ?? "");
  const [taking, setTaking] = useState(() => {
    const w = takingWords(r);
    return w ? TAKING.find((t) => t.label === w)!.value : "";
  });
  const [error, setError] = useState<string | null>(null);
  const [okOdd, setOkOdd] = useState<string | null>(null); // an unusual value confirmed by a second Save
  const evidence = present(r.detail?.evidence);
  const measured = r.kind === "lab" || r.kind === "vital";
  const numeric = r.value_num != null || (measured && !r.value_text);
  const save = async () => {
    setError(null);
    // Editing the date of "1,300" must not guess what the comma meant.
    const n = (r.detail?.csv_row || r.detail?.hl7_line) && r.value_text === value ? null : num(value);
    // The same care as adding by hand (QA: empty, future, upside-down and impossible values).
    if (measured && !value.trim()) return setError("Add the value, as it is on the page.");
    if (numeric && value.trim() && n === null) return setError("The value should be a number, as on the page.");
    if (numeric && n !== null && n < 0) return setError("A result cannot be below zero. Check it against the page.");
    if (date && date > isoDate(today())) return setError("That date is in the future. Check it against the page.");
    const lo = low.trim() ? num(low) : null;
    const hi = high.trim() ? num(high) : null;
    if ((low.trim() && lo === null) || (high.trim() && hi === null)) return setError("The usual range should be numbers.");
    if (lo !== null && hi !== null && lo >= hi) return setError("The low end of the usual range should be below the high end.");
    if (numeric && n !== null && unusualValue(n, unit) && okOdd !== `${n}${unit}`) {
      setOkOdd(`${n}${unit}`);
      return setError(`${n.toLocaleString()} ${unit} is unusual. Check it against the page, or press Save again to keep it.`);
    }
    try {
      const patch: RecordPatch = {
        title: title.trim() || r.title,
        value_num: value.trim() && n !== null ? n : null,
        value_text: value.trim() && n === null ? value.trim() : null,
        unit: unit || null,
        occurred_at: date && date === r.occurred_at?.slice(0, 10) ? r.occurred_at : date || null,
        ref_low: lo,
        ref_high: hi,
      };
      if (lo !== (r.ref_low ?? null) || hi !== (r.ref_high ?? null)) patch.ref_text = null;
      if (measured && patch.title !== r.title && r.code) {
        // The original code can point to a different test than the correction.
        patch.code = null;
        patch.code_system = null;
      }
      if (r.kind === "medication") {
        patch.detail = { ...r.detail, dose: dose.trim() || null, frequency: often.trim() || null };
        if (taking) {
          // As importers save them: on hold is stopped + on_hold (never listed as taken),
          // as needed is active + as_needed.
          patch.status = taking === "stopped" || taking === "on-hold" ? "stopped" : "active";
          patch.detail = { ...patch.detail, as_needed: taking === "as-needed", on_hold: taking === "on-hold" };
        }
      }
      const updated = await api.updateRecord(r.id, patch);
      onFixed(updated);
      // A flagged item is kept only by its own tick, never by fixing it; nor is a picture item.
      if (!flagged && !picture) onDecide("accept");
      setFixing(false);
    } catch (e) {
      setError(errorWords(toApiError(e)));
    }
  };
  const tags = (
    <>
      {r.detail?.column === "previous" && <span className="tag tag-quiet review-stopped">Earlier result</span>}
      {r.detail?.column === "current" && <span className="tag tag-quiet review-stopped">Current result</span>}
      {r.kind === "allergy" ? <span className="tag tag-discuss review-stopped">Allergy</span> : null}
      {r.detail?.change === "new" ? <span className="tag tag-quiet review-stopped">New</span> : r.detail?.change === "changed" ? <span className="tag tag-quiet review-stopped">Changed</span> : null}
      {r.kind === "condition" && r.detail?.certainty === "history" ? <span className="tag tag-quiet review-stopped">In the past</span> : null}
      {r.kind === "medication" && !picture && takingWords(r) === "Stopped" ? <span className="tag tag-quiet review-stopped">Stopped</span> : null}
      {proposalChanges(r) ? <span className="tag tag-quiet review-stopped">Update it?</span> : flagged ? <span className="tag tag-discuss review-stopped">Check</span> : null}
      {times && times > 1 ? <span className="tag tag-quiet review-stopped">{times} times in this file</span> : null}
    </>
  );
  return (
    <li
      className={`review-item${draft ? " is-draft" : ""}${decision ? ` is-${decision}` : ""}${picture ? " is-picture" : ""}${selected ? " is-selected" : ""}${r.kind === "allergy" ? " is-allergy" : ""}`}
      onClick={picture && !fixing ? onSelect : undefined}
      onFocusCapture={picture && !fixing ? onSelect : undefined}
      // Each picture line can be reached with Tab, which selects it and shows its words.
      tabIndex={picture && !fixing ? 0 : undefined}
      aria-current={picture && selected ? "true" : undefined}
    >
      {fixing ? (
        <form
          className="review-fix"
          onSubmit={(e) => {
            e.preventDefault();
            void save();
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.stopPropagation();
              setFixing(false);
              setError(null);
            }
          }}
        >
          <label>
            <span>Name</span>
            <TextInput value={title} onChange={(e) => setTitle(e.target.value)} autoFocus />
          </label>
          {measured || r.value_num != null || r.value_text ? (
            <>
              <label>
                <span>Value</span>
                <TextInput value={value} onChange={(e) => setValue(e.target.value)} inputMode={numeric ? "decimal" : undefined} />
              </label>
              <label>
                <span>Unit</span>
                <TextInput value={unit} onChange={(e) => setUnit(e.target.value)} />
              </label>
            </>
          ) : null}
          <label>
            <span>Date</span>
            <TextInput type="date" value={date} max={isoDate(today())} onChange={(e) => setDate(e.target.value)} />
          </label>
          {!date && present(r.detail?.date_guess) ? (
            <p className="review-guess">
              The page says "{present(r.detail?.printed_date)}".{" "}
              <button type="button" className="link-quiet" onClick={() => setDate(String(r.detail.date_guess).slice(0, 10))}>
                Did you mean {longDate(String(r.detail.date_guess))}?
              </button>
            </p>
          ) : null}
          {r.kind === "lab" || r.kind === "vital" ? (
            <>
              <label>
                <span>Usual range from</span>
                <TextInput value={low} onChange={(e) => setLow(e.target.value)} inputMode="decimal" />
              </label>
              <label>
                <span>to</span>
                <TextInput value={high} onChange={(e) => setHigh(e.target.value)} inputMode="decimal" />
              </label>
            </>
          ) : null}
          {r.kind === "medication" ? (
            <>
              <label>
                <span>Dose</span>
                <TextInput value={dose} onChange={(e) => setDose(e.target.value)} placeholder="500 mg" />
              </label>
              <label>
                <span>How often</span>
                <TextInput value={often} onChange={(e) => setOften(e.target.value)} placeholder="Twice a day" />
              </label>
            </>
          ) : null}
          {r.kind === "medication" ? (
            <label>
              <span>Taking it?</span>
              <Select value={taking} onChange={(e) => setTaking(e.target.value)}>
                <option value="">Not sure</option>
                {TAKING.map((t) => (
                  <option key={t.value} value={t.value}>{t.label}</option>
                ))}
              </Select>
            </label>
          ) : null}
          <div className="review-fix-actions">
            <Button size="sm" variant="quiet" onClick={() => setFixing(false)}>
              Cancel
            </Button>
            <Button size="sm" variant="primary" type="submit">
              {flagged || picture ? "Save" : "Save and keep"}
            </Button>
          </div>
          {error ? <p className="field-hint field-hint-error">{error}</p> : null}
        </form>
      ) : (
        <>
          {picture ? (
            <div className="review-main review-main-picture">
              <strong>
                {r.title}
                {tags}
              </strong>
              <dl className="review-facts">
                {r.value_num != null || r.value_text ? (
                  <div>
                    <dt>Value</dt>
                    <dd className="num">
                      {recordValue(r) || "Not read"}
                      {rangeMark(r) ? <span className={`review-mark is-${rangeMark(r)!.dir}`}>{rangeMark(r)!.words}</span> : null}
                    </dd>
                  </div>
                ) : null}
                <div>
                  <dt>Filed under</dt>
                  <dd>
                    {r.occurred_at
                      ? longDate(r.occurred_at)
                      : present(r.detail?.printed_date)
                        ? `No date yet: the page says "${present(r.detail?.printed_date)}" with no year`
                        : "No date read"}
                  </dd>
                </div>
                {r.kind === "lab" || r.kind === "vital" ? (
                  <div>
                    <dt>Usual range</dt>
                    <dd>
                      {rangeWithBand(r) ?? "None read"}
                      {rangeFromWords(r) ? <span className="review-range-from">{rangeFromWords(r)}</span> : null}
                    </dd>
                  </div>
                ) : null}
                {r.kind === "medication" ? (
                  <>
                    <div>
                      <dt>Dose</dt>
                      <dd>{present(r.detail?.dose) ?? "Not read"}</dd>
                    </div>
                    <div>
                      <dt>How often</dt>
                      <dd>{present(r.detail?.frequency) ? frequencyWords(present(r.detail?.frequency)!) : "Not read"}</dd>
                    </div>
                    <div>
                      <dt>Taking it?</dt>
                      <dd>{takingWords(r) ?? "Not sure"}</dd>
                    </div>
                  </>
                ) : null}
                {r.kind === "allergy" && reactionWords(r) ? (
                  <div>
                    <dt>Reaction</dt>
                    <dd>{reactionWords(r)}</dd>
                  </div>
                ) : null}
                {secondLookSays(r) ? (
                  <div>
                    <dt>On a second look</dt>
                    <dd>The page may say {secondLookSays(r)}</dd>
                  </div>
                ) : null}
              </dl>
              {/* Always there, so selecting a line never moves the list (QA: first clicks lost). */}
              {evidence ? (
                <p className="review-evidence">
                  Read from: <q>{evidence}</q>
                </p>
              ) : null}
              {proposalChanges(r) ? <ProposalLines r={r} /> : null}
              {flagged ? (
                <>
                  {reviewReason(r) && !proposalChanges(r) ? (
                    <p className="review-reason">
                      <Icon name="info" size={14} />
                      {reviewReason(r)}
                    </p>
                  ) : null}
                  <label className="check-row review-tick" onClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" disabled={draft} checked={decision === "accept"} onChange={(e) => onDecide(e.target.checked ? "accept" : null)} />
                    <span>{proposalChanges(r) ? "Update it. I checked this against the picture." : "I checked this against the picture. Keep it."}</span>
                  </label>
                </>
              ) : null}
            </div>
          ) : (
          <div className="review-main">
            <strong>
              {r.title}
              {tags}
            </strong>
            <span className="review-value num">
              {r.value_num ?? r.value_text} <span className="soft">{r.unit}</span>
            </span>
            <span className="soft small">
              {[r.occurred_at ? longDate(r.occurred_at) : null, rangeWithBand(r) ? `usual ${rangeWithBand(r)}` : null].filter(Boolean).join(", ")}
            </span>
            {r.detail?.column === "previous" && (
              <span className="csv-source small">
                <Icon name="document" size={15} />
                {[`Previous column “${r.detail.printed_result}”`, `Date “${r.detail.printed_date}”`].join(" · ")}
              </span>
            )}
            {onOpenLine && <button type="button" className="trend-link" onClick={onOpenLine}>
              Compare with page {sourcePage(r)} <Icon name="zoomIn" size={15} />
            </button>}
            {(r.detail?.csv_row != null || r.detail?.hl7_line != null) && (
              <span className="csv-source small">
                <Icon name="document" size={15} />
                {[r.detail.hl7_line ? `HL7 line ${r.detail.hl7_line}` : `Row ${r.detail.csv_row}`, r.provider,
                  `Result “${r.detail.printed_result}”`,
                  r.detail.printed_flag && `Flag “${r.detail.printed_flag}”`, r.ref_text && `Range “${r.ref_text}”`,
                  r.code && `LOINC ${r.code}`].filter(Boolean).join(" · ")}
              </span>
            )}
            {r.value_num != null && (r.ref_low != null || r.ref_high != null) ? <RangeBar value={r.value_num} low={r.ref_low} high={r.ref_high} flag={r.flag} unit={r.unit} /> : null}
            {proposalChanges(r) ? <ProposalLines r={r} /> : null}
            {flagged ? (
              <>
                {reviewReason(r) && !proposalChanges(r) ? (
                  <p className="review-reason">
                    <Icon name="info" size={14} />
                    {reviewReason(r)}
                  </p>
                ) : null}
                <label className="check-row review-tick">
                  <input type="checkbox" disabled={draft} checked={decision === "accept"} onChange={(e) => onDecide(e.target.checked ? "accept" : null)} />
                  <span>{proposalChanges(r) ? "Update it. I checked this against the document." : "I checked this against the document. Keep it."}</span>
                </label>
              </>
            ) : null}
          </div>
          )}
          {draft ? null : (
          <div className="review-actions" role="group" aria-label={`${r.title}: ${flagged ? "fix or leave out" : "keep, fix or leave out"}`} onClick={(e) => e.stopPropagation()}>
            {!flagged ? (
              <button type="button" className={`review-choice${decision === "accept" ? " on" : ""}`} aria-pressed={decision === "accept"} onClick={() => onDecide(decision === "accept" ? null : "accept")}>
                <Icon name="check" size={15} /> {picture ? "Tick" : "Keep"}
              </button>
            ) : null}
            <button type="button" className="review-choice" onClick={() => setFixing(true)}>
              <Icon name="pencil" size={15} /> Fix
            </button>
            <button type="button" className={`review-choice is-reject${decision === "reject" ? " on" : ""}`} aria-pressed={decision === "reject"} onClick={() => onDecide(decision === "reject" ? null : "reject")}>
              <Icon name="close" size={15} /> Leave out
            </button>
          </div>
          )}
        </>
      )}
    </li>
  );
}

/** After a review: the next document of the same dropped file that waits for checking, else Add. */
async function nextInBatch(id: string, batch: string | null | undefined): Promise<void> {
  const next = await nextWaiting(id, batch);
  navigate(next ? `/add/review/${next.id}` : "/add");
}

export function Review({ id }: { id: string }) {
  const { members, toast } = useApp();
  const nav = useContext(ImportNavContext);
  const etag = useRef<string | null>(null); // what the page shows, sent back as If-Match
  const conflicts = useRef(0); // 409s in a row: after two, stop asking to check again
  const imp = useResource<Import>(async () => {
    const t = await api.importTagged(id);
    etag.current = t.etag;
    return t.imp;
  }, [id]);
  // Review a bounded page at a time. Saving it makes the next undecided
  // items the new first page. Never label a page action as file-wide.
  const recs = useResource((s) => api.records({ import_id: id, reviewed: false, limit: 200 }, s), [id]);
  // Whether the original has a picture to show (an XML or a zip has none: no empty frame).
  const fileId = imp.data?.file_id ?? null;
  const info = useResource<FileRef | null>(async (s) => (fileId ? api.fileInfo(fileId, s).catch(() => null) : null), [fileId]);
  const [decisions, setDecisions] = useState<{ [id: string]: Decision }>({});
  const [items, setItems] = useState<HealthRecord[]>([]);
  const [who, setWho] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [viewer, setViewer] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [still, setStill] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [liveImp, setLiveImp] = useState<Import | null>(null);
  const [more, setMore] = useState(false);
  useEffect(() => {
    setItems(checkable(recs.data?.items ?? []));
    setMore(!!recs.data?.next_cursor);
  }, [recs.data]);
  useEffect(() => {
    if (imp.data) setWho(imp.data.member_id ?? "");
  }, [imp.data]);

  // Reload what Haven read without blanking the page.
  const refresh = useCallback(async () => {
    const [t2, r2] = await Promise.all([api.importTagged(id), api.records({ import_id: id, reviewed: false, limit: 200 })]);
    etag.current = t2.etag;
    const i2 = t2.imp;
    setLiveImp(i2);
    setItems(checkable(r2.items));
    setMore(!!r2.next_cursor);
    setDecisions({});
    setSelected(null);
  }, [id]);

  // While Haven is still reading the picture carefully, watch for the careful read and load it
  // by itself (QA: the first glance stayed on screen and Keep then failed).
  const cur = liveImp ?? imp.data ?? null;
  const careful = !!cur && (cur.status === "queued" || cur.status === "reading");
  useEffect(() => {
    if (!careful) return;
    const t = setInterval(async () => {
      const next = await api.import(id).catch(() => null);
      if (!next) return;
      if (next.status !== "queued" && next.status !== "reading") {
        await refresh().catch(() => {});
        setStill("Haven finished reading this page carefully. Here is the careful read.");
      } else setLiveImp(next);
    }, 3000);
    return () => clearInterval(t);
  }, [careful, id, refresh]);

  const finish = async (all?: "accept" | "reject") => {
    // Flagged items (detail.review_reason) are kept only by their own tick, and then go in
    // both accept and checked. "Keep all" keeps the unflagged ones and never ticks anything.
    // Flagged items and proposed updates are kept only by their own tick (accept + checked).
    const ticked = items.filter((r) => (reviewReason(r) || proposalChanges(r)) && decisions[r.id] === "accept").map((r) => r.id);
    const plain = items.filter((r) => !reviewReason(r) && !proposalChanges(r));
    const accept =
      all === "reject"
        ? []
        : [...plain.filter((r) => (all ? decisions[r.id] !== "reject" : decisions[r.id] === "accept")).map((r) => r.id), ...ticked];
    const reject = all === "reject" ? items.map((r) => r.id) : items.filter((r) => decisions[r.id] === "reject").map((r) => r.id);
    setBusy(true);
    setError(null);
    setStill(null);
    try {
      // A different person moves every item of the file, decided or not (QA 7b).
      if (who && imp.data && who !== imp.data.member_id) await api.moveImport(id, who);
      const after = await api.review(id, { accept, reject, checked: ticked, member_id: who || null }, etag.current);
      conflicts.current = 0;
      if (after.status === "needs_review") {
        // Some flagged items are still unticked: the server says so; they stay on screen.
        await refresh();
        setStill(more ? "Saved this group. Check the remaining items below." :
          after.message ?? "Some items still need a closer look. Tick each one to keep it.");
        return;
      }
      toast(after.message || `${plural(accept.length, "item")} added${reject.length ? `, ${reject.length} left out` : ""}`);
      await nav.finishReview(id, imp.data?.batch_id);
    } catch (e) {
      const err = toApiError(e);
      if (err.status === 409 || err.status === 404) {
        // What the page showed changed (the careful read landed, or it was already decided):
        // nothing was applied. Show the new state and the server's words; never fail silently.
        // The same thing twice in a row: no more "check again", just say what to do (QA pass 5).
        conflicts.current += 1;
        await refresh().catch(() => {});
        if (conflicts.current >= 2)
          setStill(cur && isPictureImport(cur, items) ? "Tick the ones to keep and press Keep the ones I ticked." : "Tick the ones to keep and press Save my choices.");
        else setStill(err.status === 409 && err.message && err.message !== "Haven could not do that just now." ? err.message : "Haven finished reading this page. Here is the careful read.");
      } else setError(errorWords(err));
    } finally {
      setBusy(false);
    }
  };
  const keepAs = async (treat_as: "document" | "imaging") => {
    setBusy(true);
    setError(null);
    try {
      if (who && imp.data && who !== imp.data.member_id) await api.moveImport(id, who);
      await api.review(id, { accept: [], reject: items.map((r) => r.id), member_id: who || null, treat_as }, etag.current);
      toast(treat_as === "imaging" ? "Reading it again as a medical image" : "Kept as a document");
      await nav.finishReview(id, imp.data?.batch_id);
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };

  if (imp.loading || recs.loading) return <div className="page"><Loading>Opening what Haven read…</Loading></div>;
  if (imp.error || recs.error) return <div className="page"><ErrorNote message={errorWords(imp.error ?? recs.error)} onRetry={() => { imp.reload(); recs.reload(); }} /></div>;
  const i = cur!;
  const decided = items.filter((r) => decisions[r.id]).length;
  // Allergies first: they matter most and are easy to misread.
  const ordered = [...items].sort((x, y) => Number(y.kind === "allergy") - Number(x.kind === "allergy"));
  const proposals = ordered.filter((r) => proposalChanges(r));
  const flagged = ordered.filter((r) => reviewReason(r) && !proposalChanges(r));
  const plainItems = ordered.filter((r) => !reviewReason(r) && !proposalChanges(r));
  // Read from a photo or a scan (not a digital file): the stricter review (lead, after the blind test).
  const picture = isPictureImport(i, items);
  const ticked = items.filter((r) => decisions[r.id] === "accept").length;
  const selectedRec = items.find((r) => r.id === selected) ?? null;
  const linked = selectedRec?.file_id && selectedRec.file_id !== i.file_id ? null : selectedRec;
  const picturePage = i.source === "pdf" ? sourcePage(linked) ?? 1 : 1;
  // The same item many times over (one summary per visit in a portal download): one row with a
  // count, decided together (owner: "not about to check several rows of this").
  // Equal measurements on different reports, dates or rows can have
  // different provenance and ranges. Each gets an independent choice.
  const sameKey = (r: HealthRecord) => r.kind === "lab" || r.kind === "vital" ? r.id : [r.kind, r.title.trim().toLowerCase(), r.value_num ?? "", r.value_text ?? "", r.unit ?? ""].join("|");
  const plainGroups: HealthRecord[][] = [];
  {
    const by = new Map<string, HealthRecord[]>();
    for (const r of plainItems) {
      const k = sameKey(r);
      if (!by.has(k)) plainGroups.push(by.set(k, []).get(k)!);
      by.get(k)!.push(r);
    }
  }
  const item = (r: HealthRecord, isFlagged?: boolean, same: HealthRecord[] = [r]) => (
    <ReviewItem
      key={r.id}
      r={r}
      times={same.length}
      flagged={isFlagged}
      picture={picture}
      selected={selected === r.id}
      onSelect={() => setSelected(r.id)}
      onOpenLine={!picture && i.source === "pdf" && i.file_id && i.file_id === r.file_id && sourcePage(r)
        ? () => { setSelected(r.id); setViewer(true); } : undefined}
      // First-glance items can't be kept while the careful read runs (import "reading"); if that
      // read cannot happen they come back tickable, each with a review_reason (importers).
      draft={careful}
      decision={decisions[r.id] ?? null}
      onDecide={(d) => setDecisions((x) => ({ ...x, ...Object.fromEntries(same.map((y) => [y.id, d])) }))}
      onFixed={(u) => setItems((xs) => xs.map((x) => (x.id === u.id ? u : x)))}
    />
  );
  const tickUnflagged = () => {
    setDecisions((x) => {
      const next = { ...x };
      for (const r of plainItems) if (!next[r.id]) next[r.id] = "accept";
      return next;
    });
    setAsking(false);
  };

  // A structured download's leftovers: only things mentioned in notes, as optional suggestions (L13).
  // On a finished import, records that are not yet hand-confirmed but already added also come
  // back as reviewed=false: only the suggestions are waiting (importers' contract).
  if (!picture && items.some(isSuggestion) && (i.status === "done" || items.every(isSuggestion)))
    return <Suggestions imp={i} items={items.filter(isSuggestion)} />;
  return (
    <div className="page review">
      <PageHeader title="Check what Haven read" back={nav.backHref ? { href: nav.backHref, label: "Add a record" } : undefined}>
        {picture ? (
          <>
            Haven read this from a picture. Pictures are easy to misread, so please compare each line with the picture before keeping it.
          </>
        ) : (
          info.data && !info.data.has_preview ? (
            // A structured file (XML, zip): nothing was misread from a page, so no "compare".
            <>
              Haven found these in <strong>{i.label ?? "the file"}</strong>. Keep the ones that are yours. Nothing is added until you do.
            </>
          ) : (
            <>
              Haven read these from <strong>{i.label ?? "a document"}</strong>. Reading documents can go wrong, so please compare each one with the original before keeping it.
            </>
          )
        )}
      </PageHeader>
      {items.length === 0 ? (
        <EmptyState icon="checkCircle" title="Nothing left to check" action={<Button onClick={nav.exitReview}>Done</Button>} />
      ) : (
        <div className={`review-layout${picture ? " is-picture" : ""}${!picture && !info.data?.has_preview ? " is-wide" : ""}`}>
          {i.file_id ? (
            picture ? (
              <ReviewPicture
                fileId={i.file_id}
                onOpen={() => setViewer(true)}
                key={`${i.file_id}-${picturePage}`}
                number={picturePage}
                evidence={linked ? present(linked.detail?.evidence) : null}
                itemName={selectedRec?.title ?? null}
                anyEvidence={items.some((r) => present(r.detail?.evidence))}
                box={pictureBox(linked, picturePage)}
              />
            ) : info.data?.has_preview ? (
              <button type="button" className="review-doc" onClick={() => setViewer(true)} aria-label="Open the original document">
                <Thumb fileId={i.file_id} size={28} />
                <span className="review-doc-cta">
                  <Icon name="zoomIn" size={16} /> Open the original
                </span>
              </button>
            ) : null
          ) : null}
          <div className="review-list">
            {!picture && i.file_id && info.data && !info.data.has_preview && info.data.has_text ? (
              <button type="button" className="link-quiet small review-original" onClick={() => setViewer(true)}>
                <Icon name="document" size={14} /> Open the original
              </button>
            ) : null}
            <div className="review-who">
              <label htmlFor="review-who">{items.some((r) => r.kind !== "lab" && r.kind !== "document") ? "Whose records are these?" : "Whose results are these?"}</label>
              <Select id="review-who" value={who} onChange={(e) => setWho(e.target.value)}>
                <option value="">Choose…</option>
                {members.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </Select>
            </div>
            {careful ? (
              <div className="review-careful" role="status">
                <Working progress={i.progress > 0 && i.progress < 1 ? i.progress : null}>
                  Haven is still reading this carefully (about half a minute). What is below is a first glance; it can be kept once the careful read is done.
                </Working>
              </div>
            ) : null}
            {still ? (
              <Notice tone="discuss" icon="info">{still}</Notice>
            ) : i.message && !careful ? (
              // What the importer found, said up front (e.g. a photo of a report already added).
              <Notice tone="calm" icon="info">{i.message}</Notice>
            ) : null}
            {more && <Notice tone="calm" icon="info">
              This is a large file. Review up to 200 items at a time. After you save this group, Haven shows what’s left.
            </Notice>}
            {flagged.length ? (
              <section className="review-flagged" aria-label="Need a closer look">
                <h2 className="group-title">
                  {flagged.length === 1 ? "1 item needs a closer look" : `${flagged.length} items need a closer look`}
                </h2>
                <p className="soft small">
                  {picture
                    ? "Each one is kept only if you tick it yourself."
                    : plainItems.length
                      ? 'Tick each one to keep it. “Keep the rest” saves your choices and the unflagged items. Unchecked items here stay in review.'
                      : "Tick each one to keep it. Choose Leave out for any you don’t want."}
                </p>
                <ul>{flagged.map((r) => item(r, true))}</ul>
              </section>
            ) : null}
            {proposals.length ? (
              <section className="review-flagged review-updates" aria-label="Updates to what Haven already has">
                <h2 className="group-title">
                  {proposals.length === 1 ? "1 change to something already in Haven" : `${proposals.length} changes to things already in Haven`}
                </h2>
                <p className="soft small">Each one changes only if you tick it.</p>
                <ul>{proposals.map((r) => item(r, true))}</ul>
              </section>
            ) : null}
            {plainItems.length ? (
              <>
                {flagged.length || proposals.length ? <h2 className="group-title">The rest</h2> : null}
                <ul>{plainGroups.map((g) => item(g[0]!, false, g))}</ul>
              </>
            ) : null}
            {error ? <Notice>{error}</Notice> : null}
            {picture ? (
              <>
                {asking ? (
                  <div className="review-ask" role="group" aria-label="Tick the unflagged items">
                    <p>Have you compared these with the picture?</p>
                    <Button size="sm" variant="primary" onClick={tickUnflagged}>Yes, tick them</Button>
                    <Button size="sm" variant="quiet" onClick={() => setAsking(false)}>Not yet</Button>
                  </div>
                ) : null}
                <div className="review-foot">
                  <span className="soft small">{ticked ? `${ticked} of ${items.length} ticked` : "Nothing is added until you tick it."}</span>
                  <Button variant="quiet" onClick={() => void keepAs("document")} busy={busy} disabled={careful}>
                    Keep just the picture
                  </Button>
                  {plainItems.some((r) => !decisions[r.id]) ? (
                    <Button onClick={() => setAsking(true)} disabled={asking || careful}>
                      Tick all the unflagged ones
                    </Button>
                  ) : null}
                  <Button variant="primary" onClick={() => finish()} disabled={!decided || !who || careful} busy={busy}>
                    Keep the ones I ticked
                  </Button>
                </div>
                <p className="soft small review-safe">
                  "Keep just the picture" saves the picture with {who ? "their" : "the"} records and adds nothing to Health.
                  {i.source === "image" ? (
                    <>
                      {" "}
                      Is it an X-ray or scan?{" "}
                      <button type="button" className="link-quiet" onClick={() => void keepAs("imaging")}>
                        Keep it as a medical image
                      </button>
                    </>
                  ) : null}
                </p>
              </>
            ) : (
              <>
                <p className="review-not">
                  Not results at all?{" "}
                  <button type="button" className="link-quiet" onClick={() => void keepAs("document")}>
                    Keep the file as a document instead
                  </button>
                </p>
                <div className="review-foot">
                  <span className="soft small">{decided ? `${decided} of ${items.length} decided` : "Nothing is added until you say so."}</span>
                  {!ticked && <Button variant="quiet" onClick={() => finish("reject")} disabled={careful} busy={busy}>
                    {more ? "Leave this group out" : "Leave all out"}
                  </Button>}
                  <Button variant={plainItems.length ? undefined : "primary"} onClick={() => finish()} disabled={!decided || !who || careful} busy={busy}>
                    Save my choices
                  </Button>
                  {plainItems.length > 0 && <Button variant="primary" onClick={() => finish("accept")} disabled={!who || careful} busy={busy}>
                    {flagged.length || proposals.length
                      ? (() => {
                          const open = [...flagged, ...proposals].filter((r) => !decisions[r.id]).length;
                          return open ? `Keep the rest (${open} to check)` : "Keep the rest";
                        })()
                      : more ? "Keep this group" : `Keep all${Object.values(decisions).includes("reject") ? " the rest" : ""}`}
                  </Button>}
                </div>
              </>
            )}
          </div>
        </div>
      )}
      {viewer && i.file_id ? <DocumentViewer fileId={i.file_id} record={linked} name={i.label ?? "Document"} onClose={() => setViewer(false)} /> : null}
    </div>
  );
}

// ---------------------------------------------------------------- suggestions (L13)

/** Things only mentioned in clinicians' notes of a structured download wait as optional
 *  suggestions (importers' `suggestions` count; records with detail.suggestion). */
export function suggestionsOf(i: Import): number {
  const n = i.counts?.suggestions ?? (i as Import & { suggestions?: number }).suggestions;
  return typeof n === "number" && n > 0 ? n : 0;
}

/** The file's own document or image record is never an item to check (importers, L13). */
export function checkable(rs: HealthRecord[]): HealthRecord[] {
  return rs.filter((r) => r.kind !== "document" && r.kind !== "imaging");
}

export function isSuggestion(r: HealthRecord): boolean {
  return r.detail?.suggestion === true;
}

/** Shown only with a sentence from the note, and never when it is just the document's title. */
export function usableSuggestion(r: HealthRecord, label?: string | null): boolean {
  const ev = present(r.detail?.evidence);
  const t = r.title.trim().toLowerCase();
  return !!ev && !!t && t !== (label ?? "").trim().toLowerCase() && t !== String(r.detail?.document_title ?? "").trim().toLowerCase();
}

const SUGGEST_KINDS: [string, string, string][] = [
  ["condition", "Conditions", "conditions"],
  ["allergy", "Allergies", "allergies"],
  ["medication", "Medicines", "medicines"],
  ["immunization", "Vaccines", "vaccines"],
  ["procedure", "Procedures", "procedures"],
  ["symptom", "Symptoms", "symptoms"],
];

/** "A visit note from March 4, 2024 mentions knee joint pain. Add it to your conditions?" */
export function suggestionQuestion(r: HealthRecord): string {
  const kindWords = SUGGEST_KINDS.find(([k]) => k === r.kind)?.[2] ?? "records";
  const nk = present(r.detail?.note_kind);
  const note = nk ? `A ${nk.toLowerCase()}` : "A note";
  const when = present(r.detail?.note_date);
  const t = r.title.trim();
  const name = /^[A-Z][a-z]/.test(t) ? t[0]!.toLowerCase() + t.slice(1) : t;
  return `${note}${when ? ` from ${longDate(when)}` : ""} mentions ${name}. Add it to your ${kindWords}?`;
}

function Suggestions({ imp, items }: { imp: Import; items: HealthRecord[] }) {
  const { toast } = useApp();
  const nav = useContext(ImportNavContext);
  const shown = items.filter((r) => usableSuggestion(r, imp.label));
  const hidden = items.filter((r) => !shown.includes(r));
  const [answers, setAnswers] = useState<{ [id: string]: "added" | "skipped" }>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [names, setNames] = useState<{ [id: string]: string }>({});
  const [error, setError] = useState<string | null>(null);
  const open = shown.filter((r) => !answers[r.id]);
  const answer = async (ids: string[], how: "added" | "skipped") => {
    setBusy(ids.length > 1 ? "all" : ids[0]!);
    setError(null);
    try {
      // When the last one is answered, the ones never shown (no sentence, or only a title) go too.
      const rest = open.filter((r) => !ids.includes(r.id)).length === 0 ? hidden.map((r) => r.id) : [];
      await api.review(imp.id, how === "added" ? { accept: ids, reject: rest } : { accept: [], reject: [...ids, ...rest] });
      setAnswers((a) => ({ ...a, ...Object.fromEntries(ids.map((x) => [x, how])) }));
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(null);
    }
  };
  const rename = async (r: HealthRecord) => {
    const title = (names[r.id] ?? r.title).trim();
    if (!title || title === r.title) return setEditing(null);
    try {
      await api.updateRecord(r.id, { title });
      setNames((n) => ({ ...n, [r.id]: title }));
      setEditing(null);
      toast("Saved");
    } catch (e) {
      setError(errorWords(toApiError(e)));
    }
  };
  const groups = SUGGEST_KINDS.map(([k, heading]) => ({ heading, rs: shown.filter((r) => r.kind === k) }))
    .concat([{ heading: "Other", rs: shown.filter((r) => !SUGGEST_KINDS.some(([k]) => k === r.kind)) }])
    .filter((g) => g.rs.length);
  return (
    <div className="page note-suggestions">
      <PageHeader title="Mentioned in your notes" back={nav.backHref ? { href: nav.backHref, label: "Add a record" } : undefined}>
        Haven found these mentioned in your clinicians&apos; notes{imp.label ? <> in <strong>{imp.label}</strong></> : null}. They are not on your problem list. Add the ones that are yours.
      </PageHeader>
      <div className="sugg-bar">
        <span className="soft small">You can ignore these. Your record is already in.</span>
        {open.length ? (
          <Button variant="quiet" onClick={() => void answer(open.map((r) => r.id), "skipped")} busy={busy === "all"} disabled={!!busy}>
            Skip all
          </Button>
        ) : null}
      </div>
      {error ? <Notice>{error}</Notice> : null}
      {groups.map((g) => (
        <section key={g.heading} className="sugg-group" aria-label={g.heading}>
          <h2 className="group-title">{g.heading}</h2>
          <ul>
            {g.rs.map((r) => {
              const a = answers[r.id];
              const shownTitle = names[r.id] ?? r.title;
              const q = suggestionQuestion({ ...r, title: shownTitle });
              return (
                <li key={r.id} className={`sugg-item${a ? ` is-${a}` : ""}`}>
                  <p className="sugg-q">{q}</p>
                  <blockquote className="sugg-evidence">{present(r.detail?.evidence)}</blockquote>
                  {a === "added" ? (
                    editing === r.id ? (
                      <div className="sugg-edit">
                        <TextInput aria-label="Name" value={names[r.id] ?? r.title} onChange={(e) => setNames((n) => ({ ...n, [r.id]: e.target.value }))} autoFocus />
                        <Button size="sm" variant="primary" onClick={() => void rename(r)}>Save</Button>
                        <Button size="sm" variant="quiet" onClick={() => setEditing(null)}>Cancel</Button>
                      </div>
                    ) : (
                      <p className="sugg-done soft small">
                        <Icon name="check" size={14} /> Added.{" "}
                        <button type="button" className="link-quiet" onClick={() => setEditing(r.id)}>Edit the wording</button>
                      </p>
                    )
                  ) : a === "skipped" ? (
                    <p className="sugg-done soft small">Skipped.</p>
                  ) : (
                    <div className="sugg-actions">
                      <Button size="sm" variant="primary" onClick={() => void answer([r.id], "added")} busy={busy === r.id} disabled={!!busy}>
                        Add
                      </Button>
                      <Button size="sm" variant="quiet" onClick={() => void answer([r.id], "skipped")} disabled={!!busy}>
                        Not mine, skip
                      </Button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      {!open.length ? (
        <div className="sugg-finish">
          <p>{Object.values(answers).includes("added") ? "Done. What you added is in your records." : shown.length ? "Done. Nothing was added." : "Nothing here to look at."}</p>
          <Button variant="primary" onClick={() => void nav.finishReview(imp.id, imp.batch_id)}>
            Done
          </Button>
        </div>
      ) : null}
    </div>
  );
}

/** Read from a photo or a scan rather than a digital file. */
export function isPictureImport(i: Import, items: HealthRecord[]): boolean {
  if (i.source === "image") return true;
  return items.some((r) => r.detail?.ocr === true || r.detail?.read_from === "picture");
}

export { pictureBox } from "../lib/page";

function ReviewPicture({
  fileId,
  number,
  onOpen,
  evidence,
  itemName,
  anyEvidence,
  box,
}: {
  fileId: string;
  onOpen: () => void;
  number: number;
  evidence: string | null;
  itemName: string | null;
  anyEvidence: boolean;
  /** The selected item's place on the upright page (importers' detail.box). */
  box?: [number, number, number, number] | null;
}) {
  const [zoom, setZoom] = useState(1);
  const [failed, setFailed] = useState(false);
  const pdf = usePdfPage(number > 1 ? fileId : null, number);
  const url = number > 1 ? pdf.url : previewUrl(fileId);
  const [hidden, setHidden] = useState(false); // narrow windows: the picture can be folded away
  const [nat, setNat] = useState<{ w: number; h: number } | null>(null);
  const frame = useRef<HTMLDivElement>(null);
  const page = useRef<HTMLDivElement>(null);
  // The server's preview is already upright and detail.box is measured on it (contract with
  // importers, QA pass 6), so nothing is turned here: detail.rotate only records what the
  // server did to the original. Turning it again showed a sideways page with the frame on
  // empty space.
  const aspect = nat ? nat.w / nat.h : null;
  // Bring the highlighted line into view when zoomed in.
  useEffect(() => {
    const f = frame.current;
    const pg = page.current;
    if (!box || !f || !pg || !aspect) return;
    const left = box[0] * pg.clientWidth - f.clientWidth / 4;
    const top = box[1] * pg.clientHeight - f.clientHeight / 3;
    f.scrollTo({ left: Math.max(0, left), top: Math.max(0, top), behavior: "smooth" });
  }, [box, zoom, aspect]);
  return (
    <div className={`review-picture${hidden ? " is-hidden" : ""}`}>
      <button type="button" className="review-picture-toggle link-quiet" aria-expanded={!hidden} onClick={() => setHidden((h) => !h)}>
        <Icon name="photo" size={15} />
        {hidden ? "Show the picture" : "Hide the picture"}
      </button>
      <div className="review-picture-frame" ref={frame}>
        {pdf.loading ? <div role="status" className="review-picture-missing">Opening page {number}…</div> : failed || pdf.error ? (
          <div className="review-picture-missing">
            <Icon name="photo" size={28} />
            <p>{pdf.error?.code === "needs_password" ? "Open full size to enter the PDF password." : "The picture could not be shown here."}</p>
          </div>
        ) : (
          <div className="review-picture-page" ref={page} style={{ width: `${zoom * 100}%`, aspectRatio: aspect ?? undefined }}>
            <img
              src={url}
              alt="The picture Haven read"
              onError={() => setFailed(true)}
              onLoad={(e) => setNat({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
            />
            {box && aspect ? (
              <span
                className="review-picture-box"
                aria-hidden="true"
                style={{ left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${box[2] * 100}%`, height: `${box[3] * 100}%` }}
              />
            ) : null}
          </div>
        )}
      </div>
      <div className="review-picture-tools">
        <IconButton icon="zoomOut" label="Zoom out" onClick={() => setZoom((z) => Math.max(1, z / 1.25))} />
        <span className="num soft small">{Math.round(zoom * 100)}%</span>
        <IconButton icon="zoomIn" label="Zoom in" onClick={() => setZoom((z) => Math.min(4, z * 1.25))} />
        {number > 1 && url ? <span className="soft small">Page {number}</span> : null}
        <Button size="sm" variant="quiet" icon="fit" onClick={onOpen}>
          Full size
        </Button>
      </div>
      {/* Always the same box, so choosing a line never moves the list below it. */}
      {anyEvidence ? (
        <p className="review-picture-evidence" aria-live="polite">
          {itemName && evidence ? (
            <>
              <strong>{itemName}</strong> was read from: <q>{evidence}</q>
              {box && aspect && url && !failed ? <span className="soft"> (marked on the picture)</span> : null}
            </>
          ) : (
            <span className="soft">Select a line to see the words Haven read it from.</span>
          )}
        </p>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- the screen

/** Files opened with Haven or folders dropped on the window wait in the shell (D57). */
function WaitingFiles({ memberId }: { memberId: string | null }) {
  const { members, toast } = useApp();
  const [paths, setPaths] = useState<string[]>([]);
  const [who, setWho] = useState<string>(memberId ?? "");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<{ [path: string]: string }>({});
  useEffect(() => {
    const take = () => void takeOpenedFiles().then((p) => p.length && setPaths((x) => [...x, ...p]));
    take();
    window.addEventListener("haven:files-waiting", take);
    return () => window.removeEventListener("haven:files-waiting", take);
  }, []);
  if (!paths.length) return null;
  // Each path on its own: one refused folder (system folders, ~/Library, the whole home
  // folder, more than 2,000 files) stays listed with the reason; the rest go ahead.
  const add = async () => {
    setBusy(true);
    const left: { [path: string]: string } = {};
    let started = 0;
    for (const p of paths) {
      try {
        await api.importPath(p, who || null);
        started++;
      } catch (e) {
        left[p] = errorWords(toApiError(e));
      }
    }
    if (started) {
      window.dispatchEvent(new Event("haven:imports-added"));
      toast(started === 1 ? "Reading 1 file…" : `Reading ${started} files…`);
    }
    setPaths(Object.keys(left));
    setRefused(left);
    setBusy(false);
  };
  return (
    <section className="waiting">
      <h2 className="group-title">Ready to add</h2>
      <ul>
        {paths.map((p) => (
          <li key={p}>
            <Icon name="document" size={16} />
            <span>{p.split("/").pop()}</span>
            {refused[p] ? <span className="field-hint field-hint-error">{refused[p]}</span> : null}
          </li>
        ))}
      </ul>
      <div className="waiting-actions">
        <label htmlFor="waiting-who">For</label>
        <Select id="waiting-who" value={who} onChange={(e) => setWho(e.target.value)}>
          <option value="">Let Haven work it out from the file</option>
          {members.map((m) => (
            <option key={m.id} value={m.id}>
              {m.name}
            </option>
          ))}
        </Select>
        <Button variant="primary" busy={busy} onClick={add}>
          Add {paths.length === 1 ? "it" : `all ${paths.length}`}
        </Button>
        <Button variant="quiet" onClick={() => { setPaths([]); setRefused({}); }}>
          Not now
        </Button>
      </div>
    </section>
  );
}

export function AddRecord({ route }: { route: Route }) {
  if (route.path[1] === "review" && route.path[2]) return <Review key={route.path[2]} id={route.path[2]} />;
  // Only a person chosen on purpose: otherwise Haven works it out from the file and asks
  // when it cannot (QA: a file naming someone else landed on "me" silently).
  const member = route.query.get("member");
  return <AddRecordPage key={member} initial={member} />;
}

const localSources = [
  { id: "receiveHealth", icon: "iphone", title: "From Haven on iPhone", action: "Receive from iPhone",
    info: "Scan a paper report or bring over Apple Health readings on the same Wi-Fi. Review them here before saving." },
  { id: "reportFolder", icon: "records", title: "Incoming reports", action: "Check a folder",
    info: "See new files as they arrive in a local folder. Choose which to add. Closing the window stops the checks." },
] as const;

function LocalConnections({ memberId }: { memberId: string | null }) {
  const { members, dataChanged, toast } = useApp();
  const [busy, setBusy] = useState<LocalSource | null>(null);
  const member = members.find((m) => m.id === memberId) ?? (members.length === 1 ? members[0] : undefined);
  const locked = member?.locked && !member.unlocked;
  const sources = localSources.filter((source) => supportsSource(source.id));
  if (!sources.length || !members.length) return null;

  const connect = async (source: LocalSource) => {
    if (!member || locked || busy) return;
    setBusy(source);
    try {
      const { message, error } = await chooseSource(source, member.id);
      if (error) toast(error);
      if (message) {
        dataChanged();
        window.dispatchEvent(new Event("haven:imports-added"));
        toast(message);
      }
    } finally {
      setBusy(null);
    }
  };
  return (
    <section className="local-connections" aria-label="Local connections">
      <div className="connection-head">
        <Icon name="lock" size={16} />
        {locked ? <span>Unlock {member?.name}’s profile first.</span> :
          member ? <span>Private connections for <strong>{member.name}</strong></span> :
          <button type="button" onClick={() => document.getElementById("drop-who")?.focus()}>
            Choose a person above to use a private connection
          </button>}
      </div>
      <div className="connection-options">
        {sources.map((source) => (
          <div className="connection" key={source.id}>
            <h2 className="group-title"><Icon name={source.icon} size={22} /> {source.title}</h2>
            <p>{source.info}</p>
            <Button onClick={() => connect(source.id)} busy={busy === source.id}
              disabled={!member || locked || !!busy}>{source.action}</Button>
          </div>
        ))}
      </div>
    </section>
  );
}

function AddRecordPage({ initial }: { initial: string | null }) {
  const { members } = useApp();
  const [memberId, setMemberId] = useState<string | null>(initial);
  return (
    <div className="page add-record">
      <PageHeader title="Add a record" actions={members.length ? <LabEntry memberId={memberId} label="Type or paste lab results" /> : null}>
        Bring in a file or enter results by hand. Haven reads them on this Mac.
      </PageHeader>
      <WaitingFiles memberId={memberId} />
      <DropZone memberId={initial} onMemberChange={setMemberId} />
      <LocalConnections memberId={memberId} />
      <ImportList defaultMember={memberId} />
      <QuickAddRow memberId={memberId} />
      <SourceGuides />
    </div>
  );
}
