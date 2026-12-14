// Visits: prepare a one-page brief for the doctor, print it or save it as a PDF, and keep
// notes afterwards.

import { useEffect, useRef, useState } from "react";
import { api, briefHtmlUrl } from "../api/client";
import type { BriefStatus, Visit } from "../api/types";
import { useApp } from "../app/state";
import { Markdown } from "../components/Answer";
import { Avatar } from "../components/Avatar";
import { Icon } from "../components/Icon";
import { LoadError } from "../components/Locked";
import { GettingReady } from "../components/GettingReady";
import { Button, Dialog, EmptyState, ErrorNote, Field, IconButton, Loading, Notice, PageHeader, Select, TextArea, TextInput, Working } from "../components/ui";
import { daysFrom, firstName, longDate, possessive, relativeDay, relativeDayInline, today, isoDate } from "../lib/format";
import { errorWords, toApiError, useResource } from "../lib/hooks";
import { navigate, type Route } from "../lib/router";
import { hasShell, printPage } from "../lib/shell";

type V = Visit;


function VisitDialog({
  open,
  onClose,
  visit,
  defaultMember,
  onDelete,
}: {
  open: boolean;
  onClose: () => void;
  visit?: V;
  defaultMember?: string | null;
  onDelete?: () => void;
}) {
  const { members, focusId, toast } = useApp();
  const [memberId, setMemberId] = useState(visit?.member_id ?? defaultMember ?? focusId ?? members[0]?.id ?? "");
  const [title, setTitle] = useState(visit?.title ?? "");
  const [date, setDate] = useState(visit?.visit_date ?? "");
  const [clinician, setClinician] = useState(visit?.clinician ?? "");
  const [reason, setReason] = useState(visit?.reason ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open && !visit) {
      setMemberId(defaultMember ?? focusId ?? members[0]?.id ?? "");
      setTitle("");
      setDate("");
      setClinician("");
      setReason("");
      setError(null);
    }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async () => {
    if (!title.trim()) return setError("Give the visit a name, like “Yearly check-up”.");
    setBusy(true);
    try {
      if (visit) {
        await api.updateVisit(visit.id, { title: title.trim(), visit_date: date || null, clinician: clinician.trim() || null, reason: reason.trim() || null });
        toast("Visit saved");
        onClose();
      } else {
        const v = await api.createVisit({ member_id: memberId, title: title.trim(), visit_date: date || null, clinician: clinician.trim() || null, reason: reason.trim() || null });
        onClose();
        navigate(`/visits/${v.id}`, { prepare: "1" });
      }
    } catch (e) {
      setError(errorWords(toApiError(e)));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={visit ? "Edit the visit" : "Prepare for a visit"}
      width={540}
      footer={
        <>
          {visit && onDelete ? (
            <Button variant="quiet" icon="trash" onClick={onDelete}>
              Delete visit
            </Button>
          ) : null}
          <span className="grow" />
          <Button variant="quiet" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" busy={busy} onClick={save}>
            {visit ? "Save" : "Continue"}
          </Button>
        </>
      }
    >
      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        {!visit ? (
          <Field label="Who is the visit for?">
            {(id) => (
              <Select id={id} value={memberId} onChange={(e) => setMemberId(e.target.value)}>
                {members.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        ) : null}
        <Field label="What is it?">{(id) => <TextInput id={id} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Yearly check-up, follow-up, specialist…" data-autofocus />}</Field>
        <div className="form-row">
          <Field label="When" hint="Optional">
            {(id, d) => <TextInput id={id} aria-describedby={d} type="date" value={date} onChange={(e) => setDate(e.target.value)} />}
          </Field>
          <Field label="With" hint="Optional">
            {(id, d) => <TextInput id={id} aria-describedby={d} value={clinician} onChange={(e) => setClinician(e.target.value)} placeholder="Dr. Ruiz" />}
          </Field>
        </div>
        <Field label="What do you want to talk about?" hint="In your own words. Haven uses this to decide what to put in the brief.">
          {(id, d) => <TextArea id={id} aria-describedby={d} rows={3} value={reason} onChange={(e) => setReason(e.target.value)} />}
        </Field>
        {error ? <Notice>{error}</Notice> : null}
        <button type="submit" hidden />
      </form>
    </Dialog>
  );
}

function DateBlock({ date }: { date?: string | null }) {
  if (!date) {
    return (
      <span className="date-block is-empty" aria-hidden="true">
        <Icon name="visits" size={20} />
      </span>
    );
  }
  const [y, m, d] = date.split("-").map(Number);
  const month = new Date(y!, m! - 1, d!).toLocaleString("en-US", { month: "short" });
  return (
    <span className="date-block" aria-hidden="true">
      <span className="date-block-month">{month}</span>
      <span className="date-block-day num">{d}</span>
    </span>
  );
}

function VisitRow({ v }: { v: V }) {
  const { memberById } = useApp();
  const past = !!v.visit_date && v.visit_date < isoDate(today());
  const m = memberById(v.member_id);
  return (
    <li className="visit-li">
      <a className="visit-row" href={`#/visits/${v.id}`}>
        <DateBlock date={v.visit_date} />
        <span className="visit-row-main">
          <strong>{v.title}</strong>
          <span className="soft small">{[v.clinician, v.visit_date ? relativeDayInline(v.visit_date) : "No date yet"].filter(Boolean).join(", ")}</span>
        </span>
        {m ? (
          <span className="visit-row-who">
            <Avatar member={m} size={24} />
            {firstName(m.name)}
          </span>
        ) : null}
        {past ? (
          <span className={`visit-row-state${v.after_notes ? " is-ready" : ""}`}>{v.after_notes ? "Notes saved" : "Add notes"}</span>
        ) : v.brief_md ? (
          <span className="visit-row-state is-ready">Brief ready</span>
        ) : (
          <span className="visit-row-state" aria-hidden="true" />
        )}
        <Icon name="chevronRight" size={16} className="series-chevron" />
      </a>
      {!past && !v.brief_md ? (
        // Outside the row's link, so it is its own control.
        <button type="button" className="visit-row-prepare" onClick={() => navigate(`/visits/${v.id}`, { prepare: "1" })}>
          Prepare
        </button>
      ) : null}
    </li>
  );
}

function VisitList({ route }: { route: Route }) {
  const res = useResource<V[]>(() => api.visits(), []);
  const [creating, setCreating] = useState(route.query.get("new") === "1");
  const t = isoDate(today());
  const list = res.data ?? [];
  const upcoming = list.filter((v) => !v.visit_date || v.visit_date >= t).sort((a, b) => (a.visit_date ?? "9999").localeCompare(b.visit_date ?? "9999"));
  const past = list.filter((v) => v.visit_date && v.visit_date < t).sort((a, b) => (b.visit_date ?? "").localeCompare(a.visit_date ?? ""));
  return (
    <div className="page">
      <PageHeader
        title="Visits"
        actions={
          <Button variant="primary" icon="calendarPlus" onClick={() => setCreating(true)}>
            Prepare for a visit
          </Button>
        }
      >
        A one-page brief for the doctor with what matters from the records and your questions. Print it, or save it as a PDF.
      </PageHeader>
      {res.loading && !res.data ? (
        <Loading>Opening visits…</Loading>
      ) : res.error ? (
        <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />
      ) : list.length === 0 ? (
        <EmptyState icon="visits" title="No visits yet" action={<Button variant="primary" onClick={() => setCreating(true)}>Prepare for a visit</Button>}>
          <p>Add an appointment and Haven will put together what the doctor needs to know, with room for your questions.</p>
        </EmptyState>
      ) : (
        <>
          <section className="visit-section">
            <h2 className="group-title">Coming up</h2>
            {upcoming.length ? (
              <ul className="visit-list">
                {upcoming.map((v) => (
                  <VisitRow key={v.id} v={v} />
                ))}
              </ul>
            ) : (
              <p className="soft">Nothing booked.</p>
            )}
          </section>
          {past.length ? (
            <section className="visit-section">
              <h2 className="group-title">Before</h2>
              <ul className="visit-list">
                {past.map((v) => (
                  <VisitRow key={v.id} v={v} />
                ))}
              </ul>
            </section>
          ) : null}
        </>
      )}
      <VisitDialog
        open={creating}
        defaultMember={route.query.get("member")}
        onClose={() => {
          setCreating(false);
          if (route.query.get("new")) navigate("/visits", {}, true);
        }}
      />
    </div>
  );
}

function Questions({ visit, onSaved }: { visit: V; onSaved: (v: V) => void }) {
  const [text, setText] = useState("");
  const qs = visit.questions ?? [];
  const save = async (next: string[]) => {
    const v = (await api.updateVisit(visit.id, { questions: next })) as V;
    onSaved({ ...v, questions: v.questions ?? next });
  };
  return (
    <section className="visit-side-block">
      <h2>Your questions</h2>
      {qs.length ? (
        <ol className="visit-questions">
          {qs.map((q, i) => (
            <li key={i}>
              <span>{q}</span>
              <IconButton icon="close" size={14} label={`Remove: ${q}`} onClick={() => void save(qs.filter((_, j) => j !== i))} />
            </li>
          ))}
        </ol>
      ) : (
        <p className="soft small">Questions you save from answers appear here. You can add your own too.</p>
      )}
      <form
        className="inline-add"
        onSubmit={(e) => {
          e.preventDefault();
          if (!text.trim()) return;
          void save([...qs, text.trim()]);
          setText("");
        }}
      >
        <label htmlFor="add-q" className="sr-only">
          Add a question
        </label>
        <TextInput id="add-q" value={text} onChange={(e) => setText(e.target.value)} placeholder="Add a question" />
        <Button type="submit" size="sm" disabled={!text.trim()}>
          Add
        </Button>
      </form>
    </section>
  );
}

function AfterNotes({ visit, onSaved }: { visit: V; onSaved: (v: V) => void }) {
  const [text, setText] = useState(visit.after_notes ?? "");
  const [state, setState] = useState<"idle" | "saving" | "saved">("idle");
  const save = async () => {
    if (text === (visit.after_notes ?? "")) return;
    setState("saving");
    const v = await api.updateVisit(visit.id, { after_notes: text });
    onSaved({ ...visit, ...v });
    setState("saved");
    setTimeout(() => setState("idle"), 1800);
  };
  return (
    <section className="visit-side-block">
      <h2>After the visit</h2>
      <label htmlFor="after" className="sr-only">
        Notes after the visit
      </label>
      <TextArea id="after" rows={6} value={text} onChange={(e) => setText(e.target.value)} onBlur={save} placeholder="What did the doctor say? Any changes, tests or a follow-up date?" />
      <p className="soft small" aria-live="polite">
        {state === "saving" ? "Saving…" : state === "saved" ? "Saved" : "Saved on this Mac when you click away."}
      </p>
    </section>
  );
}

function VisitDetail({ id, route }: { id: string; route: Route }) {
  const { memberById, status } = useApp();
  const res = useResource<V>(() => api.visit(id), [id]);
  const [visit, setVisit] = useState<V | null>(null);
  const [streamText, setStreamText] = useState<string | null>(null);
  const [statusLine, setStatusLine] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [editVisit, setEditVisit] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const ctrl = useRef<AbortController | null>(null);
  const autoPrepared = useRef(false);
  const [briefStatus, setBriefStatus] = useState<BriefStatus | null>(null);
  const [confirmAgain, setConfirmAgain] = useState(false);
  // Stale (the visit changed since the brief was written) or hand-edited (Prepare again
  // would replace the edits): asked of the server whenever the visit changes.
  useEffect(() => {
    if (!visit?.brief_md) return setBriefStatus(null);
    const ac = new AbortController();
    api.briefStatus(visit.id, ac.signal).then(setBriefStatus, () => setBriefStatus(null));
    return () => ac.abort();
  }, [visit?.id, visit?.updated_at, visit?.brief_md]); // eslint-disable-line react-hooks/exhaustive-deps
  const prepareAgain = () => (briefStatus?.edited ? setConfirmAgain(true) : void prepare());

  useEffect(() => {
    if (res.data) setVisit(res.data);
  }, [res.data]);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      setTimeout(() => {
        if (!mounted.current) ctrl.current?.abort();
      }, 0);
    };
  }, []);

  const prepare = async () => {
    if (!visit) return;
    setError(null);
    setEditing(false);
    setStreamText("");
    setStatusLine(null);
    const ac = new AbortController();
    ctrl.current = ac;
    let text = "";
    try {
      for await (const ev of api.brief(visit.id, ac.signal)) {
        if (ev.event === "status") setStatusLine(ev.data.text);
        else if (ev.event === "token") {
          text += ev.data.text;
          setStreamText(text);
        } else if (ev.event === "error") {
          setError(ev.data.message);
          return;
        }
      }
      if (ac.signal.aborted) return;
      const fresh = (await api.visit(visit.id)) as V;
      setVisit({ ...fresh, brief_md: fresh.brief_md ?? text });
    } catch (e) {
      if (!ac.signal.aborted) setError(errorWords(toApiError(e)));
    } finally {
      setStreamText(null);
      ctrl.current = null;
    }
  };

  useEffect(() => {
    if (visit && route.query.get("prepare") === "1" && !autoPrepared.current && !visit.brief_md) {
      autoPrepared.current = true;
      navigate(`/visits/${id}`, {}, true);
      void prepare();
    }
  }, [visit]); // eslint-disable-line react-hooks/exhaustive-deps

  if (res.loading && !visit) return <div className="page"><Loading>Opening the visit…</Loading></div>;
  if (res.error || !visit) return <div className="page"><LoadError error={res.error} memberId={route.query.get("member")} onRetry={res.reload} /></div>;

  const m = memberById(visit.member_id);
  const streaming = streamText !== null;
  const brief = streaming ? streamText : visit.brief_md;

  return (
    <div className="page visit-detail">
      <a className="back-link" href="#/visits">
        <Icon name="chevronLeft" size={16} />
        Visits
      </a>
      <header className="visit-head">
        <DateBlock date={visit.visit_date} />
        <div className="visit-head-text">
          <h1>{visit.title}</h1>
          {visit.clinician ? <p className="visit-line">With {visit.clinician}</p> : null}
          <p className="soft visit-line">
            {[m ? `For ${m.relation?.toLowerCase() === "me" ? "you" : m.name}` : null, visit.visit_date ? (((d) => d !== null && d >= -6 && d <= 21 ? `${longDate(visit.visit_date)}, ${relativeDay(visit.visit_date).toLowerCase()}` : longDate(visit.visit_date))(daysFrom(visit.visit_date))) : "No date yet"].filter(Boolean).join(", ")}
          </p>
          {visit.reason ? <p className="visit-reason">{visit.reason}</p> : null}
        </div>
        <div className="visit-head-actions">
          <Button variant="quiet" icon="pencil" onClick={() => setEditVisit(true)}>
            Edit visit
          </Button>
        </div>
      </header>

      <div className="visit-body">
        <section className="brief-col">
          <div className="brief-bar">
            <h2>The brief</h2>
            <div className="brief-actions">
              {brief && !streaming && !editing ? (
                <>
                  <Button size="sm" variant="quiet" icon="pencil" onClick={() => { setDraft(visit.brief_md ?? ""); setEditing(true); }}>
                    Edit brief
                  </Button>
                  <Button size="sm" variant="quiet" icon="refresh" onClick={prepareAgain}>
                    Prepare again
                  </Button>
                  <Button size="sm" variant="primary" icon="print" onClick={() => printPage(hasShell() ? new URL(briefHtmlUrl(visit.id), window.location.href).href : undefined)}>
                    Print or save as PDF
                  </Button>
                </>
              ) : null}
              {streaming ? (
                <Button size="sm" variant="quiet" icon="stop" onClick={() => ctrl.current?.abort()}>
                  Stop
                </Button>
              ) : null}
            </div>
          </div>
          {briefStatus?.stale && brief && !streaming && !editing ? (
            <Notice
              tone="calm"
              icon="info"
              action={<Button size="sm" variant="quiet" icon="refresh" onClick={prepareAgain}>Prepare again</Button>}
            >
              Out of date: the visit changed since this brief was written.
            </Notice>
          ) : null}
          {briefStatus?.previous_md && !briefStatus.edited && brief && !streaming && !editing ? (
            <p className="soft small brief-previous">
              Your edited version is kept.{" "}
              <button
                type="button"
                className="link-quiet"
                onClick={async () => {
                  const v = await api.updateVisit(visit.id, { brief_md: briefStatus.previous_md });
                  setVisit({ ...visit, ...v });
                }}
              >
                Restore my version
              </button>
            </p>
          ) : null}
          {confirmAgain ? (
            <Notice
              tone="discuss"
              icon="info"
              action={
                <>
                  <Button size="sm" variant="danger" onClick={() => { setConfirmAgain(false); void prepare(); }}>Replace my edits</Button>
                  <Button size="sm" variant="quiet" onClick={() => setConfirmAgain(false)}>Keep them</Button>
                </>
              }
            >
              You edited this brief. Your changes will be replaced by a new one.
            </Notice>
          ) : null}
          {editing ? (
            <div className="brief-edit">
              <label htmlFor="brief-md" className="sr-only">
                Edit the brief
              </label>
              <TextArea id="brief-md" rows={18} value={draft} onChange={(e) => setDraft(e.target.value)} />
              <div className="form-actions">
                <Button variant="quiet" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button
                  variant="primary"
                  onClick={async () => {
                    const v = await api.updateVisit(visit.id, { brief_md: draft });
                    setVisit({ ...visit, ...v });
                    setEditing(false);
                  }}
                >
                  Save the brief
                </Button>
              </div>
            </div>
          ) : brief ? (
            <div className="paper-frame">
            <p className="paper-caption">As it will print</p>
            <article className="paper print-brief" aria-busy={streaming}>
              {streaming && !streamText ? <Working>{statusLine ?? "Gathering the records…"}</Working> : null}
              <Markdown md={brief} ctx={null} streaming={streaming} />
              <p className="paper-foot">
                Prepared with Haven from {m ? possessive(firstName(m.name)) : "the family's"} records on {longDate(briefStatus?.generated_at?.slice(0, 10) ?? isoDate(today()))}. Please check anything important against the original records.
              </p>
            </article>
            </div>
          ) : streaming ? (
            <article className="paper">
              <Working>{statusLine ?? "Gathering the records…"}</Working>
            </article>
          ) : (
            <div className="brief-empty">
              <p>
                Haven will gather what matters for this visit: conditions, current medicines, allergies, recent results and changes, and your questions, on one page.
              </p>
              <Button variant="primary" icon="leaf" onClick={prepare} disabled={!status.ready}>
                Prepare the brief
              </Button>
              <GettingReady what="the brief" compact />
            </div>
          )}
          {error ? <Notice>{error}</Notice> : null}
        </section>
        <aside className="visit-side">
          <Questions visit={visit} onSaved={setVisit} />
          <AfterNotes visit={visit} onSaved={setVisit} />
        </aside>
      </div>

      <VisitDialog
        open={editVisit}
        visit={visit}
        onClose={() => {
          setEditVisit(false);
          res.reload();
        }}
        onDelete={() => {
          setEditVisit(false);
          setDeleting(true);
        }}
      />
      <Dialog
        open={deleting}
        onClose={() => setDeleting(false)}
        title="Delete this visit?"
        footer={
          <>
            <Button variant="quiet" onClick={() => setDeleting(false)}>
              Keep it
            </Button>
            <Button variant="danger" onClick={async () => { await api.deleteVisit(visit.id).catch(() => {}); navigate("/visits"); }}>
              Delete
            </Button>
          </>
        }
      >
        <p>The brief, your questions and your notes for this visit will be deleted from this Mac.</p>
      </Dialog>
    </div>
  );
}

export function Visits({ route }: { route: Route }) {
  const id = route.path[1];
  return id ? <VisitDetail id={id} route={route} /> : <VisitList route={route} />;
}
