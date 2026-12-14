import { useMemo, useState, type PointerEvent } from "react";
import { groupEvidence, type EvidenceGroup, type EvidencePoint } from "../lib/evidence";
import { formatValue, isDiscuss, longDate, monthYearShort, plural } from "../lib/format";
import { flagLabel, measured, reference, revisionLabel } from "../lib/labs";
import { chartDomain, linePath, nearestIndex, position } from "../lib/range";
import type { ChipContext } from "./Answer";
import { useWidth } from "./Charts";
import { Icon } from "./Icon";
import { Button, Dialog } from "./ui";
import { VisitQuestions } from "./VisitQuestions";

function Reading({ point: p, ctx, dated }: { point: EvidencePoint; ctx: ChipContext; dated?: boolean }) {
  const value = measured(p, p.unit);
  const range = reference(p, p.unit);
  const changed = p.original_value != null && p.value != null && p.value !== p.original_value;
  const status = p.flag === "normal" && p.value == null ? "Marked normal" : flagLabel(p.flag);
  const when = longDate(p.date) || "Date unknown";
  return <button type="button" className="evidence-reading" title={"Open " + p.title + " · " + when}
    onClick={() => ctx.onOpen("record", p.record_id, p.title)}>
    <span className="evidence-name">{p.title} <Icon name="arrowRight" size={14} /></span>
    {dated && <span>{when}</span>}
    <span className="evidence-number">
      <strong>{value}</strong>
      {p.flag && <span className={isDiscuss(p.flag) ? "flagged" : "plain"}>{status}</span>}
    </span>
    {range && <span>{p.range_source === "guide" ? "General range" : "Report range"} {range}</span>}
    {changed && <span>As recorded {formatValue(p.original_value)} {p.original_unit}</span>}
    {p.revision && <span>{revisionLabel(p.revision)}</span>}
    <span className="sr-only">Open source for {longDate(p.date)}</span>
  </button>;
}

function Plot({ group, dates, active, choose, labels }: {
  group: EvidenceGroup; dates: string[]; active: string; choose: (date: string) => void; labels: boolean;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const first = Date.parse(dates[0]);
  const span = Date.parse(dates.at(-1)!) - first;
  const xs = dates.map(d => 45 + (width - 59) * (Date.parse(d) - first) / span);
  const domain = chartDomain(null, null, group.points.map(p => p.value));
  const dots = dates.map((date, i) => {
    const p = group.points.find(p => p.date === date);
    return { date, x: xs[i], y: p?.value == null ? null : 12 + 62 * (1 - position(p.value, domain)), flag: p?.flag };
  });
  const pick = (e: PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - rect.left) * width / rect.width;
    choose(dates[nearestIndex(xs, x)]);
  };
  return <div ref={ref} className="evidence-plot" aria-hidden="true">
    <svg viewBox={`0 0 ${width} ${labels ? 100 : 86}`} onPointerDown={e => {
      if (e.button !== 0) return;
      e.currentTarget.setPointerCapture(e.pointerId);
      pick(e);
    }} onPointerMove={e => { if (e.currentTarget.hasPointerCapture(e.pointerId)) pick(e); }}>
      {[domain.max, domain.min].map((tick, i) => <g key={i}>
        <line className="chart-grid" x1={45} x2={width - 14} y1={12 + 62 * i} y2={12 + 62 * i} />
        <text className="chart-tick" x={36} y={16 + 62 * i} textAnchor="end">{formatValue(tick).length <= 5 ? formatValue(tick) : ""}</text>
      </g>)}
      {dots.map(p => <line key={p.date} className={p.date === active ? "chart-cross" : "chart-grid"}
        x1={p.x} x2={p.x} y1={8} y2={78} strokeDasharray={p.date === active ? undefined : "2 4"} />)}
      <path className="chart-line" d={linePath(dots)} />
      {dots.map(p => p.y == null ? null : (
        <g key={p.date} className={isDiscuss(p.flag) ? "flagged" : "plain"}>
          {p.date === active && <circle cx={p.x} cy={p.y} r={10} fill="none" stroke="currentColor" strokeWidth={1.5} />}
          <circle cx={p.x} cy={p.y} r={p.date === active ? 6 : 4.7} fill="currentColor" stroke="var(--surface)" strokeWidth={1.6} />
        </g>
      ))}
      {labels && <>
        <text className="chart-tick" x={45} y={94}>{monthYearShort(dates[0])}</text>
        <text className="chart-tick" x={width - 12} y={94} textAnchor="end">{monthYearShort(dates.at(-1))}</text>
      </>}
    </svg>
  </div>;
}

/** Same dates on each horizontal axis. Don't join across a missing date, convert
 * a text result, or make two independent scales look like a single overlay. */
export function AnswerEvidence({ ctx }: { ctx: ChipContext }) {
  const { groups, dates, calculated, count } = useMemo(() => groupEvidence(ctx.sources), [ctx.sources]);
  const [selected, choose] = useState("");
  if (!count || (!calculated && count < 2)) return null;
  const active = dates.includes(selected) ? selected : dates.at(-1) || "";
  const index = dates.indexOf(active);
  const plots = groups.filter(g => g.plot);
  const unplotted = groups.filter(g => !g.plot).flatMap(g => g.points);
  const hasFlags = plots.some(g => g.points.some(p => isDiscuss(p.flag)));
  const body = <div className="evidence-box">
    <div className="evidence-head">
      <strong>{plural(count, "reading")}{dates.length > 0 && !unplotted.length ? " · " + plural(dates.length, "date") : ""}</strong>
      {dates.length > 0 && <div className="evidence-controls">
        <button type="button" aria-label="Earlier test date" disabled={!index} onClick={() => choose(dates[index - 1])}>
          <Icon name="chevronLeft" size={18} />
        </button>
        <select aria-label="Test date to inspect" value={active} onChange={e => choose(e.target.value)}>
          {dates.map(d => <option key={d} value={d}>{longDate(d)}</option>)}
        </select>
        <button type="button" aria-label="Later test date" disabled={index === dates.length - 1} onClick={() => choose(dates[index + 1])}>
          <Icon name="chevronRight" size={18} />
        </button>
      </div>}
    </div>
    <div aria-live="polite" aria-atomic="true">
      {plots.map((group, i) => {
        const current = group.points.find(p => p.date === active);
        return <div key={group.key} className="evidence-row">
          {current ? <Reading point={current} ctx={ctx} /> : <div className="evidence-missing">
            <strong>{group.title}</strong> No reading on this date
          </div>}
          <Plot group={group} dates={dates} active={active} choose={choose} labels={i === plots.length - 1} />
        </div>;
      })}
    </div>
    {!!unplotted.length && <div className="evidence-list">
      {unplotted.map(p => <Reading key={p.record_id} point={p} ctx={ctx} dated />)}
    </div>}
    <div className="evidence-foot">
      {calculated && <span><Icon name="lock" size={14} /> Calculated on this Mac</span>}
      {hasFlags && <span className="flagged"><i /> Flagged reading</span>}
      {plots.length > 1 && <span>Each test has its own scale</span>}
    </div>
  </div>;
  return <div className="answer-evidence">
    {calculated ? body : <details><summary>Explore {plural(count, "linked reading")}</summary>{body}</details>}
  </div>;
}

export function ComparisonVisit({ ctx, memberId }: { ctx: ChipContext; memberId: string | null }) {
  const [open, show] = useState(false);
  const [saved, done] = useState(false);
  const questions = ctx.sources.flatMap(s => s.reference_id && s.visit_question ? [s.visit_question] : []);
  if (!questions.length) return null;
  return <div className="evidence-visit">
    {saved ? <span>Saved to a visit</span> : (
      <Button size="sm" icon="calendarPlus" onClick={() => show(true)}>
        {questions.length > 1 ? "Save these questions to a visit" : "Save this question to a visit"}
      </Button>
    )}
    {open && <Dialog open title="Save to a visit" onClose={() => show(false)}>
      <VisitQuestions initial={questions} memberId={memberId} newTitle="Questions about my results"
        close={added => { show(false); done(added); }} />
    </Dialog>}
  </div>;
}
