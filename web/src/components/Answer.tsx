// Everything an answer is made of: markdown with source chips, the emergency card, the
// answer card (design §9) and the second-look mark.

import { Fragment, useMemo, useState, type ReactNode } from "react";
import type { AnswerCard, Care, Emergency, SecondLook, SourceRef } from "../api/types";
import { useApp } from "../app/state";
import { cleanStreaming, parseMarkdown, splitSections, type Block, type Inline } from "../lib/markdown";
import { shortDate } from "../lib/format";
import { sourceLabel } from "../lib/evidence";
import { AnswerEvidence } from "./AnswerEvidence";
import { Icon, KIND_ICON } from "./Icon";
import { Button, Dialog } from "./ui";
import { VisitQuestions } from "./VisitQuestions";

// ---------------------------------------------------------------- markdown + chips

export interface ChipContext {
  sources: SourceRef[];
  onOpen: (source: "record" | "ref", id: string, label: string) => void;
}

function chipLabel(ctx: ChipContext, source: "record" | "ref", id: string): { label: string; kind: string; date?: string | null } {
  const s = ctx.sources.find((x) => (source === "record" ? x.record_id === id : x.reference_id === id));
  if (s) return { label: sourceLabel(s), kind: s.kind ?? (source === "ref" ? "reference" : "record"), date: s.date };
  return { label: source === "ref" ? "Reference" : "A record", kind: source === "ref" ? "reference" : "document" };
}

export function SourceChip({ source, id, ctx }: { source: "record" | "ref"; id: string; ctx: ChipContext }) {
  const c = chipLabel(ctx, source, id);
  const date = c.date ? shortDate(c.date) : "";
  return (
    <button
      type="button"
      className={`chip-source${source === "ref" ? " is-ref" : ""}`}
      onClick={() => ctx.onOpen(source, id, c.label)}
      title={source === "ref" ? `Open the reference: ${c.label}` : `Open the record: ${c.label}`}
    >
      <Icon name={KIND_ICON[c.kind] ?? "document"} size={13} strokeWidth={1.8} />
      <span className="chip-source-label">{c.label}</span>
      {date ? <span className="chip-source-date">{date}</span> : null}
    </button>
  );
}

/** `seen` holds the chips already shown in this paragraph or list item: each source once. */
function renderInline(nodes: Inline[], ctx: ChipContext | null, key = "", seen: Set<string> = new Set()): ReactNode[] {
  return nodes.map((n, i) => {
    const k = `${key}${i}`;
    switch (n.t) {
      case "text":
        return <Fragment key={k}>{n.text}</Fragment>;
      case "br":
        return <br key={k} />;
      case "strong":
        return <strong key={k}>{renderInline(n.children, ctx, k + "-", seen)}</strong>;
      case "em":
        return <em key={k}>{renderInline(n.children, ctx, k + "-", seen)}</em>;
      case "code":
        return <code key={k}>{n.text}</code>;
      case "link":
        // Answers never send people off the Mac; the address is shown, not followed.
        return (
          <span key={k} className="md-link" title={n.href}>
            {n.text}
          </span>
        );
      case "chip": {
        const id = `${n.source}:${n.id}`;
        if (!ctx || seen.has(id)) return null;
        seen.add(id);
        return <SourceChip key={k} source={n.source} id={n.id} ctx={ctx} />;
      }
    }
  });
}

function renderBlocks(blocks: Block[], ctx: ChipContext | null): ReactNode[] {
  return blocks.map((b, i) => {
    switch (b.t) {
      case "heading":
        return b.level === 2 ? <h3 key={i}>{renderInline(b.children, ctx)}</h3> : <h4 key={i}>{renderInline(b.children, ctx)}</h4>;
      case "paragraph":
        return <p key={i}>{renderInline(b.children, ctx)}</p>;
      case "list": {
        const items = b.items.map((it, j) => <li key={j}>{renderInline(it, ctx)}</li>);
        return b.ordered ? <ol key={i}>{items}</ol> : <ul key={i}>{items}</ul>;
      }
      case "code":
        return (
          <pre key={i}>
            <code>{b.text}</code>
          </pre>
        );
      case "rule":
        return <hr key={i} />;
      case "table":
        return (
          <div key={i} className="md-table">
            <table>
              <thead>
                <tr>
                  {b.head.map((c, j) => (
                    <th key={j} scope="col">
                      {renderInline(c, ctx)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {b.rows.map((r, j) => (
                  <tr key={j}>
                    {r.map((c, k) => (
                      <td key={k}>{renderInline(c, ctx)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
    }
  });
}

export function Markdown({ md, ctx, streaming = false }: { md: string; ctx: ChipContext | null; streaming?: boolean }) {
  const blocks = useMemo(() => parseMarkdown(cleanStreaming(md, streaming)), [md, streaming]);
  return <div className="md">{renderBlocks(blocks, ctx)}</div>;
}

/** An answer in its two parts: what the records show, and what it could mean. */
export function AnswerBody({ md, ctx, streaming, quietRecords }: { md: string; ctx: ChipContext; streaming?: boolean; quietRecords?: boolean }) {
  const clean = cleanStreaming(md, !!streaming);
  const s = useMemo(() => splitSections(clean), [clean]);
  if (s.records === null && s.meaning === null) return <Markdown md={clean} ctx={ctx} />;
  return (
    <div className="answer-body">
      {s.intro ? <Markdown md={s.intro} ctx={ctx} /> : null}
      {s.records?.trim() && quietRecords ? (
        // Under an emergency card the card stands alone; the records wait one click away.
        <details className="answer-part answer-part-quiet">
          <summary className="answer-part-title">
            <Icon name="records" size={16} />
            What your records show
          </summary>
          <Markdown md={s.records} ctx={ctx} />
        </details>
      ) : s.records?.trim() ? (
        <section className="answer-part">
          <h3 className="answer-part-title">
            <Icon name="records" size={16} />
            What your records show
          </h3>
          <AnswerEvidence ctx={ctx} />
          <Markdown md={s.records} ctx={ctx} />
        </section>
      ) : null}
      {s.meaning?.trim() ? (
        <section className="answer-part">
          <h3 className="answer-part-title">
            <Icon name="leaf" size={16} />
            What it could mean
          </h3>
          <Markdown md={s.meaning} ctx={ctx} />
        </section>
      ) : null}
    </div>
  );
}

/** Builds a ChipContext that opens the shared side panel. */
export function useChipContext(sources: SourceRef[]): ChipContext {
  const { openPanel } = useApp();
  return useMemo(
    () => ({ sources, onOpen: (source, id, label) => openPanel({ kind: source === "ref" ? "ref" : "record", id, label }) }),
    [sources, openPanel],
  );
}

/** Show the model that actually wrote this answer, even after changing
 * preferences. Historical answers may only have sources. */
export function AnswerSources({ ctx, model, look }: {
  ctx: ChipContext;
  model?: string | null;
  look?: SecondLook | null;
}) {
  const { models } = useApp();
  const name = (id: string) => models.find((m) => m.id === id)?.name ?? id;
  const records = ctx.sources.filter((s) => s.record_id);
  const refs = ctx.sources.filter((s) => !s.record_id && s.reference_id);
  const count = records.length + refs.length;
  if (!count && !model) return null;
  const group = (title: string, sources: SourceRef[]) => sources.length ? (
    <div className="source-group">
      <strong>{title}</strong>
      <ul>
        {sources.map((s, i) => (
          <li key={i}>
            <button type="button" onClick={() => ctx.onOpen(s.record_id ? "record" : "ref", (s.record_id ?? s.reference_id)!, s.label)}>
              {sourceLabel(s)}
              {s.date ? <span className="soft"> {shortDate(s.date)}</span> : null}
            </button>
          </li>
        ))}
      </ul>
    </div>
  ) : null;
  const quantity = count + (count === 1 ? " source" : " sources");
  return (
    <details className="sources">
      <summary>{model ? "How Haven answered" + (count ? " · " + quantity : "") : "Based on " + quantity}</summary>
      <div className="source-details">
        {group("Linked records", records)}
        {group("Reference texts", refs)}
        {model ? (
          <div className="source-model">
            <Icon name="lock" size={16} />
            <div>
              <strong>{name(model)} · On this Mac</strong>
              {count ? <p>Open a source to compare it with the explanation. The model can draw conclusions beyond what the sources say.</p>
                : <p>This explanation has no linked records or references.</p>}
              {look?.reviewer ? <p>{look.reviewer === model ? "The same model" : name(look.reviewer)} reviewed the draft for possible errors. This is an automated check.</p>
                : look ? <p>Haven ran automated checks. No separate model review was recorded.</p> : null}
            </div>
          </div>
        ) : null}
      </div>
    </details>
  );
}

// ---------------------------------------------------------------- emergency

export function CopyNumber({ number, large }: { number: string; large?: boolean }) {
  const [copied, setCopied] = useState<"idle" | "yes" | "no">("idle");
  const copy = async () => {
    let ok = false;
    try {
      await navigator.clipboard.writeText(number);
      ok = true;
    } catch {
      // WKWebView can refuse the async clipboard; fall back to a hidden field.
      const t = document.createElement("textarea");
      t.value = number;
      t.setAttribute("readonly", "");
      t.className = "sr-only";
      document.body.appendChild(t);
      t.select();
      try {
        ok = document.execCommand("copy");
      } catch {
        ok = false;
      }
      t.remove();
    }
    setCopied(ok ? "yes" : "no");
    setTimeout(() => setCopied("idle"), 2400);
  };
  return (
    <button type="button" className={`call-number${large ? " is-large" : ""}`} onClick={copy} aria-label={`Call ${number}. Press to copy the number.`}>
      <Icon name="phone" size={large ? 22 : 18} />
      <span className="call-number-digits num">{number}</span>
      <span className="call-number-hint" aria-live="polite">
        {copied === "yes" ? "Copied" : copied === "no" ? "Dial it on your phone" : "Copy number"}
      </span>
    </button>
  );
}

export function EmergencyCard({ e }: { e: Emergency }) {
  return (
    <section className={`emergency emergency-${e.level}`} role="alert" aria-labelledby="emergency-title">
      <div className="emergency-main">
        <h2 id="emergency-title">{e.headline}</h2>
        {e.steps.length ? (
          <ol className="emergency-steps">
            {e.steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ol>
        ) : null}
      </div>
      <div className="emergency-call">
        <p>{e.level === "emergency" ? `Call ${e.call} from your phone` : `Get help today. In an emergency, call ${e.call}.`}</p>
        <CopyNumber number={e.call} large />
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- answer card

export const CARE: { [K in Care]: { title: string; tone: "urgent" | "discuss" | "calm"; step: number } } = {
  self_care: { title: "Care for it at home", tone: "calm", step: 0 },
  routine: { title: "Mention it at your next visit", tone: "calm", step: 1 },
  this_week: { title: "Book a visit this week", tone: "calm", step: 2 },
  today: { title: "See a doctor today", tone: "discuss", step: 3 },
  now: { title: "Get care now", tone: "urgent", step: 4 },
};

const CARE_SCALE = ["At home", "Next visit", "This week", "Today", "Now"];

function routineResult(card: AnswerCard): boolean {
  return card.kind === "result" && (card.care === "self_care" || card.care === "routine");
}

export function CareLevel({ card }: { card: AnswerCard }) {
  if (routineResult(card)) {
    return (
      <div className="care care-calm">
        <div className="care-head">
          <span className="care-kicker">Reading a test result</span>
          <strong className="care-title">Bring the original report</strong>
          <p className="care-reason">{card.care_reason}</p>
        </div>
      </div>
    );
  }
  // These checks describe what to ask, without declaring it safe to wait.
  if (card.kind === "medicine_check" && (card.care === "self_care" || card.care === "today")) {
    const missed = card.care === "today";
    return (
      <div className="care care-discuss">
        <div className="care-head">
          <span className="care-kicker">{missed ? "Missed dose" : "Before using this medicine"}</span>
          <strong className="care-title">{missed ? "Call a pharmacist or the prescriber now" : "Check with a pharmacist or doctor"}</strong>
          <p className="care-reason">{card.care_reason}</p>
        </div>
      </div>
    );
  }
  const c = CARE[card.care];
  return (
    <div className={`care care-${c.tone}`}>
      <div className="care-head">
        <span className="care-kicker">When to get care</span>
        <strong className="care-title">{c.title}</strong>
        {card.care_reason ? <p className="care-reason">{card.care_reason}</p> : null}
      </div>
      <ol className="care-scale" aria-label={`Level ${c.step + 1} of 5: ${c.title}`}>
        {CARE_SCALE.map((s, i) => (
          <li key={s} className={i === c.step ? "on" : i < c.step ? "past" : ""} aria-current={i === c.step ? "step" : undefined}>
            <span className="care-scale-mark" />
            <span className="care-scale-label">{s}</span>
          </li>
        ))}
      </ol>
      {card.care === "now" && card.call ? <CopyNumber number={card.call} /> : null}
    </div>
  );
}

export function AnswerCardView({
  card,
  visitFor,
}: {
  card: AnswerCard;
  visitFor?: string | null;
}) {
  const [added, setAdded] = useState<Set<string>>(new Set());
  const [additions, add] = useState<string[] | null>(null);
  // Older saved result cards may include a home plan inferred from a lab alone.
  const atHome = routineResult(card) ? [] : card.at_home;
  const remaining = card.ask_the_doctor.filter((q) => !added.has(q));
  const said = (t: string | null | undefined) => !!t && !/^(none|n\/a|-|nothing)\.?$/i.test(t.trim());
  return (
    <section className="answer-card" aria-label="Summary">
      <CareLevel card={card} />

      {!routineResult(card) && card.possibilities.length ? (
        <div className="ac-section">
          <h3>What it could be</h3>
          <p className="ac-note">These are possible explanations to discuss with a clinician.</p>
          <ul className="possibilities">
            {card.possibilities.map((p, i) => (
              <li key={i} className="possibility">
                <div className="possibility-head">
                  <span className="possibility-name">{p.name}</span>
                  {p.common === true ? <span className="tag">Common</span> : p.common === false ? <span className="tag tag-quiet">Less common</span> : null}
                </div>
                <div className="possibility-why">
                  {said(p.why_it_fits) ? (
                    <div>
                      <span className="why-label">Points toward</span>
                      <p>{p.why_it_fits}</p>
                    </div>
                  ) : null}
                  {said(p.why_it_may_not) ? (
                    <div>
                      <span className="why-label">Points away</span>
                      <p>{p.why_it_may_not}</p>
                    </div>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {atHome.length || card.watch_for.length ? (
        <div className="ac-two">
          {atHome.length ? (
            <div className="ac-section">
              <h3>At home</h3>
              <ul className="ac-list">
                {atHome.map((t, i) => (
                  <li key={i}>{t}</li>
                ))}
              </ul>
            </div>
          ) : null}
          {card.watch_for.length ? (
            <div className="ac-section">
              <h3>Watch for</h3>
              <ul className="ac-list ac-list-watch">
                {card.watch_for.map((t, i) => (
                  <li key={i}>{t}</li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      ) : null}

      {card.ask_the_doctor.length ? (
        <div className="ac-section">
          <div className="ac-section-head">
            <h3>Questions for the doctor</h3>
            {visitFor !== undefined && remaining.length > 1 ? (
              <Button size="sm" variant="quiet" icon="calendarPlus" onClick={() => add(remaining)}>
                Add all to a visit
              </Button>
            ) : null}
          </div>
          <ul className="questions">
            {card.ask_the_doctor.map((q, i) => (
              <li key={i}>
                <span>{q}</span>
                {visitFor !== undefined ? (
                  added.has(q) ? (
                    <span className="added">
                      <Icon name="check" size={14} /> Added
                    </span>
                  ) : (
                    <Button size="sm" variant="quiet" onClick={() => add([q])}>
                      Add to visit
                    </Button>
                  )
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {additions && <Dialog open title="Save to a visit" onClose={() => add(null)}>
        <VisitQuestions initial={additions} memberId={visitFor ?? null} newTitle="Questions for my clinician" close={(saved) => {
          if (saved) setAdded((s) => new Set([...s, ...additions]));
          add(null);
        }} />
      </Dialog>}
    </section>
  );
}

export function SecondLookMark({ look }: { look: SecondLook }) {
  if (look.verdict === "ok") {
    return (
      <p className="second-look is-ok">
        <Icon name="info" size={16} />
        <span>Automated checks can miss mistakes. Confirm important details with your clinician.{look.note ? ` ${look.note}` : ""}</span>
      </p>
    );
  }
  return (
    <div className="second-look is-recheck" role="alert">
      <Icon name="info" size={16} />
      <div>
        <strong>Check this before relying on the answer</strong>
        <p>{look.note ?? "Part of the answer may not match your records."}</p>
      </div>
    </div>
  );
}
