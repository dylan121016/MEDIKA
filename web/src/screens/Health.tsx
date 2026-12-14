// Health: results and trends. Each lab or measurement is a row with the latest value, a
// range bar and a sparkline; open one for the full chart, its history and "Explain this".

import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api/client";
import type { LabPoint, LabSeries, SecondLook, SourceRef } from "../api/types";
import { useApp } from "../app/state";
import { AnswerSources, Markdown, SecondLookMark, useChipContext } from "../components/Answer";
import { WhoSwitcher } from "../components/Avatar";
import { BP_DIASTOLIC, RangeBar, Sparkline, TrendChart } from "../components/Charts";
import { Icon } from "../components/Icon";
import { Button, EmptyState, ErrorNote, Loading, Notice, PageHeader, Segmented, Working } from "../components/ui";
import { LoadError } from "../components/Locked";
import { LabEntry } from "../components/LabEntry";
import { LabHistory } from "../components/LabHistory";
import { LabLibrary } from "../components/LabLibrary";
import { ReadingGuide } from "../components/ReadingGuide";
import { LabReview, QuestionForVisit } from "../components/LabReview";
import { FlagMark } from "../components/FlagMark";
import { ReadReportButton } from "../components/DocumentViewer";
import { historyCaution, measured, readingIds, reference, reviewRows, revisionLabel, varyingRanges, when } from "../lib/labs";
import { GettingReady } from "../components/GettingReady";
import { UnlockCard } from "./Family";
import { unitGap, firstName, flagWords, isDiscuss, seriesForDisplay, slugKey, isLockedNow, pointValue, longDate, parseDate, plural, possessive, rangeText, shortDate, today, monthYearShort, formatValue, monthYearLong } from "../lib/format";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { askHaven, href, navigate, type Route } from "../lib/router";

type Kind = "lab" | "vital";

function useMemberParam(route: Route): [string | null, (id: string | null) => void] {
  const { focusId, setFocusId } = useApp();
  const id = route.query.get("member") ?? focusId;
  return [
    id,
    (next) => {
      if (next) setFocusId(next);
      const q = Object.fromEntries(route.query.entries());
      navigate("/" + route.path.join("/"), { ...q, member: next }, true);
    },
  ];
}

function groupSeries(list: LabSeries[]) {
  const discuss: LabSeries[] = [];
  const usual: LabSeries[] = [];
  const other: LabSeries[] = [];
  for (const s of list) {
    if (isDiscuss(s.latest.flag)) discuss.push(s);
    else if (s.ref_low != null || s.ref_high != null) usual.push(s);
    else other.push(s);
  }
  const byDate = (a: LabSeries, b: LabSeries) => b.latest.date.localeCompare(a.latest.date) || a.title.localeCompare(b.title);
  return { discuss: discuss.sort(byDate), usual: usual.sort(byDate), other: other.sort(byDate) };
}

/** For a measurement with no usual range: how it has moved. "Down 2.1 lb since June". */
function changeNote(s: LabSeries): string {
  const pts = s.points.filter((p) => p.value != null);
  if (pts.length < 2) return "";
  const first = pts[0]!;
  const last = pts[pts.length - 1]!;
  const delta = last.value! - first.value!;
  const since = monthYearShort(first.date);
  if (Math.abs(delta) < Math.max(Math.abs(first.value!) * 0.01, 1e-9)) return `Steady since ${since}`;
  return `${delta > 0 ? "Up" : "Down"} ${formatValue(Math.abs(delta), s.unit)}${s.unit ? unitGap(s.unit) + s.unit : ""} since ${since}`;
}

function SeriesRow({ s, memberId, kind }: { s: LabSeries; memberId: string; kind: Kind }) {
  const discuss = isDiscuss(s.latest.flag);
  return (
    <li>
      <a className="series-row" href={href(`/health/${encodeURIComponent(s.key)}`, { member: memberId, kind })}>
        <span className="series-name">
          <strong>{s.title}</strong>
          <span className="soft small">
            {shortDate(s.latest.date)}
            {s.count > 1 ? `, ${plural(s.count, "reading")}` : ""}
          </span>
          {s.note ? <span className="series-note">{s.note}</span> : null}
        </span>
        <span className={`series-value num${discuss ? " is-discuss" : ""}`}>
          {s.latest.value != null ? pointValue(s.latest, s.unit) : measured(s.latest, s.unit)}
          {s.unit && s.latest.value != null ? <span className="series-unit">{unitGap(s.unit)}{s.unit}</span> : null}
        </span>
        <span className="series-bar">
          {s.latest.value != null && (s.ref_low != null || s.ref_high != null) ? (
            <RangeBar value={s.latest.value} low={s.ref_low} high={s.ref_high} flag={s.latest.flag} unit={s.unit} />
          ) : (
            <span className="series-change">{changeNote(s)}</span>
          )}
        </span>
        <span className="series-spark">
          <Sparkline points={s.points.filter((p) => p.value != null).slice(-12)} low={s.ref_low} high={s.ref_high} />
        </span>
        <span className="series-flag">{discuss ? <span className="tag tag-discuss">To discuss</span> : null}</span>
        <Icon name="chevronRight" size={16} className="series-chevron" />
      </a>
    </li>
  );
}

function HealthList({ route }: { route: Route }) {
  const { members, memberById, refreshMembers, openQuickAdd } = useApp();
  const [memberId, setMember] = useMemberParam(route);
  const history = route.query.get("kind") === "history";
  const kind: Kind = route.query.get("kind") === "vital" ? "vital" : "lab";
  const member = memberById(memberId);
  const res = useResource<LabSeries[]>(
    async (s) => (memberId ? (await api.labs(memberId, kind, s)).map(seriesForDisplay) : []),
    [memberId, kind, member?.unlocked],
  );
  const groups = useMemo(() => groupSeries(res.data ?? []), [res.data]);
  const name = member ? (member.relation?.toLowerCase() === "me" ? "you" : firstName(member.name)) : "";

  const setKind = (k: Kind | "history") => navigate("/health", { member: memberId, kind: k }, true);
  // No lab results but some measurements, and no tab asked for: open on Trends (QA).
  const askedKind = route.query.get("kind");
  useEffect(() => {
    if (askedKind || kind !== "lab" || !memberId || !res.data || res.data.length) return;
    let live = true;
    api.labs(memberId, "vital").then((v) => live && v.length && setKind("vital"), () => {});
    return () => {
      live = false;
    };
  }, [res.data, memberId]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="page">
      <PageHeader
        title={history ? "Lab history" : kind === "lab" ? "Lab review" : "Health trends"}
        actions={
          <>
            {kind === "lab" ? <>
              <LabLibrary memberId={memberId} labs={res.data ?? []} />
              {member && !isLockedNow(member) && <LabEntry memberId={memberId} />}
            </> :
              <Button icon="plus" onClick={() => openQuickAdd({ kind: "measurement", memberId })}>
                Add a measurement
              </Button>}
            <WhoSwitcher members={members} value={memberId} onChange={setMember} prefix="For" />
          </>
        }
      >
        {history ? "Choose readings across dates to see their sources or prepare a report." : kind === "lab" ? "Compare reports and bring your questions to the next visit." : "Measurements over time, from Apple Health and visits."}
      </PageHeader>
      <div className="toolbar">
        <Segmented
          label="Show"
          value={history ? "history" : kind}
          onChange={setKind}
          options={[
            { value: "lab", label: "Results" },
            { value: "history", label: "History" },
            { value: "vital", label: "Measurements" },
          ]}
        />
      </div>
      {!memberId ? (
        <EmptyState icon="family" title="Add someone first" action={<Button onClick={() => navigate("/family")}>Go to Family</Button>} />
      ) : isLockedNow(member) ? (
        <UnlockCard member={member!} onUnlocked={() => void refreshMembers()} />
      ) : res.loading && !res.data ? (
        <Loading>Opening {name === "you" ? "your" : possessive(name)} {kind === "lab" ? "results" : "trends"}…</Loading>
      ) : res.error ? (
        <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />
      ) : (res.data ?? []).length === 0 ? (
        <EmptyState
          icon={kind === "lab" ? "flask" : "trend"}
          title={kind === "lab" ? `No results yet for ${name}` : `No trends yet for ${name}`}
          action={
            <div className="empty-actions">
              <Button variant="primary" icon="plus" onClick={() => navigate("/add", { member: memberId })}>
                Add a record
              </Button>
              {kind === "vital" ? (
                <Button icon="health" onClick={() => openQuickAdd({ kind: "measurement", memberId })}>
                  Add a measurement
                </Button>
              ) : null}
            </div>
          }
        >
          <p>
            {kind === "lab"
              ? "Add a lab report PDF or a download from a patient portal. Each result will appear here with its usual range."
              : "Add an Apple Health export to see weight, heart rate, blood pressure, sleep and steps over time."}
          </p>
        </EmptyState>
      ) : (
        history ? <LabHistory key={memberId} list={res.data ?? []} memberId={memberId} /> :
        kind === "lab" ? <LabReview key={memberId} list={res.data ?? []} memberId={memberId} /> :
        <div className="series-groups">
          {groups.discuss.length ? (
            <section>
              <h2 className="group-title">
                <span className="discuss-mark" aria-hidden="true" />
                Something to discuss with your doctor
              </h2>
              <ul className="series-list">
                {groups.discuss.map((s) => (
                  <SeriesRow key={s.key} s={s} memberId={memberId} kind={kind} />
                ))}
              </ul>
            </section>
          ) : null}
          {groups.usual.length ? (
            <section>
              <h2 className="group-title">In the usual range</h2>
              <ul className="series-list">
                {groups.usual.map((s) => (
                  <SeriesRow key={s.key} s={s} memberId={memberId} kind={kind} />
                ))}
              </ul>
            </section>
          ) : null}
          {groups.other.length ? (
            <section>
              <h2 className="group-title">Activity and body</h2>
              <ul className="series-list">
                {groups.other.map((s) => (
                  <SeriesRow key={s.key} s={s} memberId={memberId} kind={kind} />
                ))}
              </ul>
            </section>
          ) : null}
        </div>
      )}
    </div>
  );
}

type Span = "6m" | "1y" | "3y" | "all";
const SPAN_DAYS: { [K in Span]: number } = { "6m": 183, "1y": 366, "3y": 1096, all: Infinity };

function Explain({ recordId }: { recordId: string | null | undefined }) {
  const [text, setText] = useState("");
  const [status, setStatus] = useState<string | null>(null);
  const [sources, setSources] = useState<SourceRef[]>([]);
  const [look, setLook] = useState<SecondLook | null>(null);
  const [model, setModel] = useState<string | null>(null);
  const [state, setState] = useState<"idle" | "streaming" | "done" | "error">("idle");
  const [error, setError] = useState<string | null>(null);
  const ctrl = useRef<AbortController | null>(null);
  const ctx = useChipContext(sources);
  const { status: appStatus } = useApp();

  useEffect(() => () => ctrl.current?.abort(), []);
  const run = async () => {
    if (!recordId) return;
    setLook(null);
    setModel(null);
    setStatus(null);
    setSources([]);
    setText("");
    setError(null);
    setState("streaming");
    const ac = new AbortController();
    ctrl.current = ac;
    try {
      for await (const ev of api.explain({ record_id: recordId }, ac.signal)) {
        if (ac.signal.aborted) return;
        if (ev.event === "token") setText((t) => t + ev.data.text);
        else if (ev.event === "second_look") setLook(ev.data);
        else if (ev.event === "done") setModel(ev.data.model ?? null);
        else if (ev.event === "status") setStatus(ev.data.text);
        else if (ev.event === "context") setSources((cur) => ev.data.sources ?? cur); // the latest list replaces the last
        else if (ev.event === "error") {
          setText("");
          setLook(null);
          setError(ev.data.message);
          setState("error");
          return;
        }
      }
      setState("done");
    } catch (e) {
      if (ac.signal.aborted) return;
      setText("");
      setLook(null);
      setError(errorWords(toApiError(e)));
      setState("error");
    }
  };

  if (state === "idle") {
    return (
      <div className="explain-cta">
        <Button variant="primary" icon="leaf" onClick={run} disabled={!recordId || !appStatus.ready}>
          Explain this
        </Button>
        {appStatus.ready ? <span className="soft small">In plain words, using this result and its history.</span> : null}
        <GettingReady what="explanations" compact />
      </div>
    );
  }
  return (
    <section className="explain" aria-live="polite">
      <header>
        <h2>In plain words</h2>
        {state === "streaming" ? (
          <Button size="sm" variant="quiet" icon="stop" onClick={() => { ctrl.current?.abort(); setState(text ? "done" : "idle"); }}>
            Stop
          </Button>
        ) : (
          <Button size="sm" variant="quiet" icon="refresh" onClick={run}>
            Explain again
          </Button>
        )}
      </header>
      {state === "streaming" && !text ? <Working>{status ?? "Reading the result…"}</Working> : null}
      {look?.verdict === "recheck" && <SecondLookMark look={look} />}
      {text ? <Markdown md={text} ctx={ctx} streaming={state === "streaming"} /> : null}
      {state === "streaming" && text && status ? (
        <div className="turn-status">
          <Working key={status.replace(/\d+%/, "")}>{status}</Working>
        </div>
      ) : null}
      {error ? <Notice>{error}</Notice> : null}
      {state === "done" && look?.verdict === "ok" ? <SecondLookMark look={look} /> : null}
      {state === "done" && model ? <AnswerSources ctx={ctx} model={model} look={look} /> : null}
    </section>
  );
}

function HealthDetail({ route }: { route: Route }) {
  const { memberById, openPanel, status } = useApp();
  const key = route.path[1]!;
  const [memberId] = useMemberParam(route);
  const kind: Kind = route.query.get("kind") === "vital" ? "vital" : "lab";
  const member = memberById(memberId);
  // Ask for just this series (`?key=`); fall back to the whole list for older links.
  const res = useResource<LabSeries[]>(
    async (s) => {
      if (!memberId) return [];
      const one = await api.labs(memberId, kind, s, key).catch(() => [] as LabSeries[]);
      const list = one.length ? one : await api.labs(memberId, kind, s);
      return list.map(seriesForDisplay);
    },
    [memberId, kind, key],
  );
  const s = res.data?.find((x) => x.key === key || x.code === key || x.title.toLowerCase() === key.toLowerCase() || slugKey(x.title) === slugKey(key));
  const [span, setSpan] = useState<Span>("all");

  const visible = useMemo(() => {
    if (!s) return [] as LabPoint[];
    const days = SPAN_DAYS[span];
    if (!Number.isFinite(days)) return s.points;
    const cutoff = today().getTime() - days * 86_400_000;
    return s.points.filter((p) => (parseDate(p.date)?.getTime() ?? 0) >= cutoff);
  }, [s, span]);

  const fromHistory = route.query.get("from") === "history";
  const back = { href: href("/health", { member: memberId, kind: kind === "vital" ? "vital" : fromHistory ? "history" : null }),
    label: fromHistory ? "Lab history" : "Health" };
  if (res.loading && !res.data) {
    // The page's shape while it loads, so nothing jumps when the chart arrives.
    return (
      <div className="page health-detail" aria-busy="true">
        <a className="back-link" href={back.href}>
          <Icon name="chevronLeft" size={16} />
          {back.label}
        </a>
        <header className="hd-head">
          <div>
            <span className="skel skel-title" />
            <span className="skel skel-line" />
          </div>
          <span className="skel skel-value" />
        </header>
        <section className="hd-chart-card skel-chart">
          <span className="sr-only">Opening the result…</span>
        </section>
      </div>
    );
  }
  if (res.error) return <div className="page"><LoadError error={res.error} memberId={memberId} onRetry={res.reload} /></div>;
  if (!s) {
    return (
      <div className="page">
        <PageHeader title="Not found" back={back} />
        <EmptyState icon="flask" title="This result is not in Haven" action={<Button onClick={() => navigate(back.href.slice(1))}>Back to Health</Button>} />
      </div>
    );
  }
  const discuss = isDiscuss(s.latest.flag);
  const varied = kind === "lab" && varyingRanges(visible);
  const mixed = kind === "lab" ? historyCaution(visible) : null;
  const current = kind === "lab" ? reviewRows([s]).find((r) => r.point === s.latest || r.point.record_id === s.latest.record_id) : undefined;
  const range = kind === "lab" ? reference(s.latest, s.unit) : rangeText(s.ref_low, s.ref_high, s.unit);
  const first = s.points.find((p) => p.date);
  const spanAvailable = (d: number) => {
    const t0 = parseDate(first?.date)?.getTime() ?? 0;
    return today().getTime() - t0 > d * 86_400_000 * 0.6;
  };
  const spanOptions = (["6m", "1y", "3y", "all"] as Span[])
    .filter((x) => x === "all" || spanAvailable(SPAN_DAYS[x]))
    .map((x) => ({ value: x, label: x === "6m" ? "6 months" : x === "1y" ? "1 year" : x === "3y" ? "3 years" : "All" }));

  return (
    <div className="page health-detail">
      <a className="back-link" href={back.href}>
        <Icon name="chevronLeft" size={16} />
        {back.label}
      </a>
      <header className="hd-head">
        <div>
          <h1>{s.title}</h1>
          <p className="soft">
            {plural(s.count, "reading")}
            {member ? ` for ${member.relation?.toLowerCase() === "me" ? "you" : firstName(member.name)}` : ""}{first?.date ? ` since ${monthYearLong(first.date)}` : ""}
          </p>
        </div>
        <div className={`hd-latest${discuss ? " is-discuss" : ""}`}>
          <span className="hd-value">
            {s.latest.value != null ? pointValue(s.latest, s.unit) : measured(s.latest, s.unit)}
            {s.unit && s.latest.value != null ? <span className="hd-unit">{unitGap(s.unit)}{s.unit}</span> : null}
          </span>
          <span className="hd-when soft small">{s.latest.date ? "Latest, " + longDate(s.latest.date, { omitThisYear: true }) : "Date unknown"}</span>
          {s.latest.note || s.note ? <span className="hd-note">{s.latest.note || s.note}</span> : null}
          {kind === "lab" ? <FlagMark point={s.latest} /> : s.latest.flag ? (
            <span className={`hd-flag${discuss ? " is-discuss" : ""}`}>
              {discuss ? <span className="discuss-mark" aria-hidden="true" /> : <Icon name="checkCircle" size={14} />}
              {flagWords(s.latest.flag)}
            </span>
          ) : null}
        </div>
      </header>

      {current?.point.file_id && current.point.record_id && memberId ? <div className="hd-paper">
        {s.what && <p>{s.what}</p>}
        <ReadReportButton fileId={current.point.file_id} memberId={memberId} recordId={current.point.record_id} />
      </div> : s.what && <p className="hd-gloss">{s.what}</p>}
      <section className="hd-chart-card">
        <div className="hd-chart-bar">
          <span className="soft small chart-key">
            {range && !varied && !mixed ? <i className="band-swatch" aria-hidden="true" /> : null}
            {varied ? "Ranges vary by reading. See each range in History." : range
              ? s.latest.value2 != null
                ? `Usual range ${rangeText(s.ref_low, s.ref_high, null)} for the top number and ${rangeText(BP_DIASTOLIC.low, BP_DIASTOLIC.high, null)} for the bottom, ${s.unit}`
                : `${s.latest.range_source === "record" ? "Record range" : "General reference"} ${range}`
              : s.points.every((p) => p.value == null)
                ? "Reported in words, not numbers"
                : "No usual range for this measurement"}
          </span>
          {spanOptions.length > 1 ? <Segmented size="sm" label="Time range" value={span} onChange={setSpan} options={spanOptions} /> : null}
        </div>
        {visible.length === 0 ? <p className="soft">No readings in this period. Choose a longer time range.</p> :
          mixed ? <p className="reading-caution">{mixed} Check the original records in History before comparing these results.</p> :
          visible.some((p) => p.value != null && p.date) ? (
          <TrendChart
            points={visible.filter((p) => p.value != null)}
            low={varied ? null : s.ref_low}
            high={varied ? null : s.ref_high}
            unit={s.unit}
            title={s.title}
            onOpen={(p) => p.record_id && openPanel({ kind: "record", id: p.record_id, label: s.title })}
          />
        ) : null}
        {visible.some((p) => p.value == null && p.text) ? (
          // Results in words have nothing to chart: each reading as a dot with its words.
          <ul className="word-points" aria-label={`${s.title} in words`}>
            {visible
              .filter((p) => p.value == null && p.text)
              .map((p, i) => (
                <li key={i} className={isDiscuss(p.flag) ? "is-discuss" : ""}>
                  <span className="word-dot" aria-hidden="true" />
                  <strong>{p.text}</strong>
                  <span className="soft small">{shortDate(p.date)}</span>
                </li>
              ))}
          </ul>
        ) : null}
      </section>

      {current && memberId && <ReadingGuide reading={current} memberId={memberId} />}
      <div className="hd-actions">
        {status.sample && !status.ready ? null : current && memberId ? <div className="explain-cta">
          <Button variant="primary" icon="ask" disabled={!status.ready || !current.point.record_id}
            onClick={() => askHaven(memberId, `Can you explain my ${s.title} result in plain language? What does its history tell us?`, readingIds([current]))}>
            Explain this
          </Button>
          <GettingReady what="explanations" compact />
        </div> : <Explain key={s.latest.record_id} recordId={s.latest.record_id} />}
        {current && memberId && <QuestionForVisit reading={current} memberId={memberId} />}
      </div>

      <section className="hd-history">
        <h2>History</h2>
        <div className="history-scroll" role="region" aria-label="All readings" tabIndex={0}>
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col" className="num-col">Value</th>
              <th scope="col">Flag</th>
              {kind === "lab" && <th scope="col">Reference range</th>}
            </tr>
          </thead>
          <tbody>
            {[...s.points].reverse().map((p, i) => (
              <tr key={i} onClick={() => p.record_id && openPanel({ kind: "record", id: p.record_id, label: s.title })} className={p.record_id ? "is-link" : ""}>
                <td>
                  {p.record_id ? (
                    <button type="button" className="link-cell" onClick={(e) => { e.stopPropagation(); openPanel({ kind: "record", id: p.record_id!, label: s.title }); }}>
                      {when(p)}
                    </button>
                  ) : (
                    when(p)
                  )}
                </td>
                <td className={`num num-col${isDiscuss(p.flag) ? " is-discuss" : ""}`}>
                  {p.value != null ? pointValue(p, s.unit) : measured(p, s.unit)}
                  {p.value != null ? (
                    <>
                      {unitGap(s.unit)}
                      <span className="soft">{s.unit}</span>
                    </>
                  ) : null}
                </td>
                <td className="soft">{p.note || <FlagMark point={p} />}{p.revision && <div>{revisionLabel(p.revision)}</div>}</td>
                {kind === "lab" && <td>{reference(p, s.unit) || "Unavailable"}
                  {p.range_source && <span className="soft small range-origin">{p.range_source === "record" ? p.provider || "From record" : "General guide"}</span>}
                </td>}
              </tr>
            ))}
          </tbody>
        </table>
        </div>
      </section>
    </div>
  );
}

export function Health({ route }: { route: Route }) {
  const { focusId, memberById } = useApp();
  const id = route.query.get("member") ?? focusId;
  const key = [id, memberById(id)?.unlocked, route.query.get("kind"), route.path[1]].join(":");
  return route.path[1] ? <HealthDetail key={key} route={route} /> : <HealthList key={key} route={route} />;
}
