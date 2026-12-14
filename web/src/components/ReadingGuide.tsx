import type { LabSeries } from "../api/types";
import { useApp } from "../app/state";
import { longDate } from "../lib/format";
import { measured, sameDay, type Reading } from "../lib/labs";
import { askHaven } from "../lib/router";
import { Icon } from "./Icon";

export function ReadingGuide({ reading, memberId, list, compact = false }: {
  reading: Reading; memberId: string; list?: LabSeries[]; compact?: boolean;
}) {
  const { openPanel, status } = useApp();
  const guide = reading.series.guide;
  if (!guide) return null;
  const pairs = list ? sameDay(reading, list) : [];
  const ids = [reading, ...pairs].flatMap(r => r.point.record_id ? [r.point.record_id] : []);
  const source = () => openPanel({ kind: "ref", id: guide.reference_id, label: guide.title });
  if (compact) {
    return (
      <div className="guide-short">
        {guide.insight}{" "}
        <button type="button" className="trend-link" onClick={source}>Reading guide</button>
      </div>
    );
  }
  return (
    <section className="reading-guide" aria-label="Reading guide">
      <div>
        <span className="guide-heading">{guide.title}</span>
        <p>{guide.insight}</p>
        <button type="button" className="trend-link" onClick={source}>
          <Icon name="info" size={16} /> Read the guide
        </button>
      </div>
      {pairs.length > 0 && <div className="paired">
        <span className="guide-heading">Also on {longDate(reading.point.date)}</span>
        {pairs.map(({ series, point }) =>
          <button className="paired-source" type="button" key={point.record_id}
            onClick={() => openPanel({ kind: "record", id: point.record_id!, label: series.title })}>
            <span>{series.title}</span>
            <strong className="num">{measured(point, series.unit)}</strong>
            <Icon name="chevronRight" size={14} />
          </button>)}
        {status.ready && reading.point.record_id &&
          <button type="button" className="trend-link" onClick={() => askHaven(memberId,
            "What do these results from the same day tell us together? What context is missing?", ids)}>
            <Icon name="ask" size={16} /> Ask about these together
          </button>}
      </div>}
    </section>
  );
}
