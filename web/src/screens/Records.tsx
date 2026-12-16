// Records: the lifelong timeline by month, with search, filters, and the original documents.

import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ApiError } from "../api/client";
import { LoadError } from "../components/Locked";
import type { HealthRecord, RecordKind, RecordPage } from "../api/types";
import { useApp } from "../app/state";
import { Avatar, WhoSwitcher } from "../components/Avatar";
import { DocumentViewer, Thumb, possibleLine, sourceWords } from "../components/Panel";
import { Icon, KIND_ICON } from "../components/Icon";
import { Button, EmptyState, Loading, PageHeader, TextInput } from "../components/ui";
import { KIND_WORDS, firstName, isDiscuss, monthTitle, recordValue, shortDate } from "../lib/format";
import { toApiError, useDebounced } from "../lib/hooks";
import { navigate, type Route } from "../lib/router";
import { labTitle } from "../lib/labels";
import { fetchAllRecords, saveTextFile, toChineseCsv, toChineseSummary } from "../lib/exportCn";

// "Everything" leaves out daily measurements (Apple Health adds one per day per kind); they
// have their own chip and live in Health trends.
const EVERYTHING: RecordKind[] = [
  "lab", "medication", "condition", "allergy", "immunization", "procedure", "encounter", "document", "imaging", "note", "symptom",
];
const FILTERS: { label: string; kinds: RecordKind[] }[] = [
  { label: "Everything", kinds: EVERYTHING },
  { label: "Results", kinds: ["lab"] },
  { label: "Measurements", kinds: ["vital"] },
  { label: "Medicines", kinds: ["medication"] },
  { label: "Conditions", kinds: ["condition", "allergy"] },
  { label: "Documents and scans", kinds: ["document", "imaging"] },
  { label: "Vaccines", kinds: ["immunization"] },
  { label: "Visits and notes", kinds: ["encounter", "procedure", "note", "symptom"] },
];

/** Runs of results from one lab on one day become one group; everything else stays single. */
function groupLabDays(rs: HealthRecord[]): HealthRecord[][] {
  const out: HealthRecord[][] = [];
  const keyOf = (r: HealthRecord) =>
    r.kind === "lab" ? `${r.member_id}|${(r.occurred_at ?? "").slice(0, 10)}|${r.provider ?? ""}|${r.source}` : null;
  const index = new Map<string, HealthRecord[]>();
  for (const r of rs) {
    const k = keyOf(r);
    if (k && index.has(k)) {
      index.get(k)!.push(r);
      continue;
    }
    const g = [r];
    out.push(g);
    if (k) index.set(k, g);
  }
  return out;
}

/** "Lab results, Riverside Clinical Lab, 11 results, 2 to discuss", opening to the list. */
function LabDay({ rs, showWho, onOpenFile }: { rs: HealthRecord[]; showWho: boolean; onOpenFile: (r: HealthRecord) => void }) {
  const { memberById } = useApp();
  const [open, setOpen] = useState(false);
  const first = rs[0]!;
  const m = memberById(first.member_id);
  const discuss = rs.filter((r) => isDiscuss(r.flag)).length;
  return (
    <li className={`tl-group${open ? " is-open" : ""}`}>
      <button type="button" className="tl-item" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <span className="tl-icon tl-icon-lab" aria-hidden="true">
          <Icon name="flask" size={17} />
        </span>
        <span className="tl-main">
          <span className="tl-title">
            Lab results
            <span className="tl-value">{rs.length} results</span>
            {discuss ? <span className="tl-value is-discuss">{discuss} to discuss</span> : null}
          </span>
          <span className="tl-sub">{[first.provider, rs.slice(0, 4).map((r) => labTitle(r)).join(", ") + (rs.length > 4 ? "…" : "")].filter(Boolean).join(". ")}</span>
        </span>
        <span className="tl-meta">
          {showWho && m ? (
            <span className="tl-who">
              <Avatar member={m} size={20} />
              <span>{firstName(m.name)}</span>
            </span>
          ) : null}
          <span className="tl-date">{shortDate(first.occurred_at)}</span>
          <span className="tl-source">{sourceWords(first.source)}</span>
          <Icon name={open ? "chevronDown" : "chevronRight"} size={16} className="series-chevron" />
        </span>
      </button>
      {open ? (
        <ul className="tl-group-items">
          {rs.map((r) => (
            <RecordItem key={r.id} r={r} showWho={false} onOpenFile={onOpenFile} quiet />
          ))}
        </ul>
      ) : null}
    </li>
  );
}

function RecordItem({ r, showWho, onOpenFile, quiet }: { r: HealthRecord; showWho: boolean; onOpenFile: (r: HealthRecord) => void; quiet?: boolean }) {
  const { openPanel, memberById } = useApp();
  const m = memberById(r.member_id);
  const value = recordValue(r);
  const isFile = (r.kind === "document" || r.kind === "imaging") && r.file_id;
  return (
    <li>
      <button type="button" className="tl-item" onClick={() => (isFile ? onOpenFile(r) : openPanel({ kind: "record", id: r.id, label: r.title }))}>
        {isFile ? (
          <span className="tl-thumb">
            <Thumb fileId={r.file_id!} lazy />
          </span>
        ) : (
          <span className={`tl-icon tl-icon-${r.kind}`} aria-hidden="true">
            <Icon name={KIND_ICON[r.kind] ?? "document"} size={17} />
          </span>
        )}
        <span className="tl-main">
          <span className="tl-title">
            {labTitle(r)}
            {value ? <span className={`tl-value num${isDiscuss(r.flag) ? " is-discuss" : ""}`}>{value}</span> : null}
          </span>
          {quiet ? (
            r.summary ? <span className="tl-sub">{r.summary}</span> : null
          ) : (
            <span className="tl-sub">{r.summary ?? [KIND_WORDS[r.kind].one, r.provider].filter(Boolean).join(", ")}</span>
          )}
        </span>
        <span className="tl-meta">
          {showWho && m ? (
            <span className="tl-who">
              <Avatar member={m} size={20} />
              <span>{firstName(m.name)}</span>
            </span>
          ) : null}
          {quiet ? null : <span className="tl-date">{shortDate(r.occurred_at)}</span>}
          {r.confidence != null && r.confidence < 1 && !r.reviewed ? <span className="tag tag-discuss">To check</span> : quiet ? null : <span className="tl-source">{sourceWords(r.source)}</span>}
        </span>
      </button>
    </li>
  );
}

export function Records({ route }: { route: Route }) {
  // Switching profiles must also discard the old search text and open document.
  return <RecordTimeline key={route.query.get("member")} route={route} />;
}

function RecordTimeline({ route }: { route: Route }) {
  const { members, openPanel } = useApp();
  const memberId = route.query.get("member");
  const filterIdx = Number(route.query.get("f") ?? 0) || 0;
  const [q, setQ] = useState(route.query.get("q") ?? "");
  const [exporting, setExporting] = useState(false);
  const dq = useDebounced(q, 250);
  const exportRecords = async () => {
    if (exporting) return;
    setExporting(true);
    try {
      const member = members.find((m) => m.id === memberId);
      const all = await fetchAllRecords(memberId);
      const stamp = new Date().toISOString().slice(0, 10);
      const who = member?.name?.replace(/[^\p{L}\p{N}]+/gu, "_") || "family";
      saveTextFile(toChineseCsv(all), `Haven-${who}-记录-${stamp}.csv`, "text/csv;charset=utf-8");
      saveTextFile(toChineseSummary(all, member), `Haven-${who}-摘要-${stamp}.txt`);
    } finally {
      setExporting(false);
    }
  };
  const setParam = (patch: { [k: string]: string | null }) => {
    const cur = Object.fromEntries(route.query.entries());
    navigate("/records", { ...cur, q: null, ...patch }, true);
  };

  // ?open=<record id> opens it in the side panel.
  const openId = route.query.get("open");
  useEffect(() => {
    if (openId) {
      openPanel({ kind: "record", id: openId });
      setParam({ open: null });
    }
  }, [openId]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="page">
      <PageHeader title="Records" actions={<WhoSwitcher members={members} value={memberId} onChange={(id) => setParam({ member: id })} allowFamily prefix="For" />}>
        Everything Haven keeps, newest first. Open anything to see the details and the original.
      </PageHeader>
      <div className="records-tools">
        <div className="search">
          <Icon name="search" size={17} />
          <label htmlFor="rec-search" className="sr-only">
            Search records
          </label>
          <TextInput id="rec-search" type="search" placeholder="Search records, like “iron” or “Dr. Ruiz”" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <div className="filter-chips" role="radiogroup" aria-label="Kind of record">
          {FILTERS.map((f, i) => (
            <button key={f.label} type="button" role="radio" aria-checked={i === filterIdx} className={`filter-chip${i === filterIdx ? " on" : ""}`} onClick={() => setParam({ f: i ? String(i) : null })}>
              {f.label}
            </button>
          ))}
        </div>
        <Button size="sm" variant="quiet" icon="download" disabled={exporting} onClick={() => void exportRecords()}>
          {exporting ? "导出中…" : "导出中文 CSV / 摘要"}
        </Button>
      </div>

      <RecordList
        key={JSON.stringify([memberId, dq, filterIdx])}
        memberId={memberId}
        filterIdx={filterIdx}
        dq={dq}
        clear={() => { setQ(""); setParam({ f: null }); }}
      />
    </div>
  );
}

// Each search owns its cursor and requests, including late replies to “Show older”.
function RecordList({ memberId, filterIdx, dq, clear }: {
  memberId: string | null;
  filterIdx: number;
  dq: string;
  clear: () => void;
}) {
  const { memberById } = useApp();
  const requests = useRef<AbortController | null>(null);
  const [pages, setPages] = useState<RecordPage[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [tick, setTick] = useState(0);
  const [file, setFile] = useState<HealthRecord | null>(null);
  const filter = FILTERS[filterIdx] ?? FILTERS[0]!;
  // "Everything" leaves out daily measurements, except when searching (QA: "188" found nothing).
  const kinds = dq.trim() && filterIdx === 0 ? [...filter.kinds, "vital" as RecordKind] : filter.kinds;

  useEffect(() => {
    const ctrl = new AbortController();
    requests.current = ctrl;
    setLoading(true);
    setError(null);
    api
      .records({ member_id: memberId, kind: kinds, q: dq, limit: 60 }, ctrl.signal)
      .then((p) => !ctrl.signal.aborted && setPages([p]))
      .catch((e) => !ctrl.signal.aborted && setError(toApiError(e)))
      .finally(() => !ctrl.signal.aborted && setLoading(false));
    return () => ctrl.abort();
  }, [memberId, filterIdx, dq, tick]); // eslint-disable-line react-hooks/exhaustive-deps

  const more = async () => {
    const last = pages[pages.length - 1];
    const signal = requests.current?.signal;
    if (loading || !signal || signal.aborted || !last?.next_cursor) return;
    setLoading(true);
    try {
      const p = await api.records({ member_id: memberId, kind: kinds, q: dq, limit: 60, cursor: last.next_cursor }, signal);
      if (!signal.aborted) setPages((ps) => [...ps, p]);
    } catch (e) {
      if (!signal.aborted) setError(toApiError(e));
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  };

  const items = useMemo(() => pages.flatMap((p) => p.items), [pages]);
  const months = useMemo(() => {
    const map = new Map<string, HealthRecord[]>();
    for (const r of items) {
      const k = (r.occurred_at ?? "").slice(0, 7) || "Undated";
      map.set(k, [...(map.get(k) ?? []), r]);
    }
    return [...map.entries()];
  }, [items]);
  const hasMore = !!pages[pages.length - 1]?.next_cursor;
  const who = memberById(memberId);

  return (
    <>
      {loading && !items.length ? (
        <Loading>Opening the records…</Loading>
      ) : error ? (
        <LoadError error={error} memberId={memberId} onRetry={() => setTick((t) => t + 1)} />
      ) : items.length === 0 ? (
        dq || filterIdx ? (
          <EmptyState icon="search" title="Nothing matches" action={<Button onClick={clear}>Clear the search</Button>}>
            <p>Try fewer words, or look in everything.</p>
          </EmptyState>
        ) : (
          <EmptyState icon="records" title={who ? `No records for ${firstName(who.name)} yet` : "No records yet"} action={<Button variant="primary" icon="plus" onClick={() => navigate("/add", { member: memberId })}>Add a record</Button>}>
            <p>Lab reports, portal downloads, Apple Health exports and photos of paper all live here, in order, for life.</p>
          </EmptyState>
        )
      ) : (
        <div className={`timeline${loading ? " is-refreshing" : ""}`}>
          {filterIdx === 0 ? (
            <p className="soft small tl-note">
              Daily measurements, like steps and weight, are under <a href={`#/records?f=2${memberId ? `&member=${memberId}` : ""}`}>Measurements</a> and in <a href={`#/health?kind=vital${memberId ? `&member=${memberId}` : ""}`}>Health trends</a>.
            </p>
          ) : null}
          {months.map(([month, rs]) => (
            <section key={month} className="tl-month">
              <h2>{month === "Undated" ? "Undated" : monthTitle(month)}</h2>
              <ul>
                {groupLabDays(rs).map((g) =>
                  g.length >= 3 ? (
                    <LabDay key={g[0]!.id} rs={g} showWho={!memberId} onOpenFile={setFile} />
                  ) : (
                    g.map((r) => <RecordItem key={r.id} r={r} showWho={!memberId} onOpenFile={setFile} />)
                  ),
                )}
              </ul>
            </section>
          ))}
          {hasMore ? (
            <div className="tl-more">
              <Button onClick={more} disabled={loading}>{loading ? "Loading…" : "Show older records"}</Button>
            </div>
          ) : null}
        </div>
      )}
      {file ? <DocumentViewer fileId={file.file_id!} name={file.title} note={possibleLine(file.detail)} record={file} onClose={() => setFile(null)} /> : null}
    </>
  );
}
