// Range bar, sparkline and the full trend chart. Hand-drawn SVG so they look like Haven,
// not a dashboard: one series, a soft usual-range band, a 2 px line, ringed dots, and
// "something to discuss" in --discuss (never red). Numbers come from the records.

import { useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { Flag, LabPoint } from "../api/types";
import { flagWords, formatValue, isDiscuss, pairValue, parseDate, rangeText, shortDate, unitGap } from "../lib/format";
import { band, chartDomain, linePath, nearestIndex, niceTicks, position, rangeDomain, relation } from "../lib/range";

export function RangeBar({
  value,
  low,
  high,
  flag,
  unit,
  showLabels,
}: {
  value: number | null | undefined;
  low?: number | null;
  high?: number | null;
  flag?: Flag | null;
  unit?: string | null;
  showLabels?: boolean;
}) {
  if (value === null || value === undefined) return <span className="rangebar rangebar-empty" aria-hidden="true" />;
  const d = rangeDomain(low, high, [value]);
  const b = band(low, high, d);
  const x = position(value, d);
  const discuss = isDiscuss(flag) || (flag == null && relation(value, low, high) !== "within" && relation(value, low, high) !== "unknown");
  const words = rangeText(low, high, unit);
  return (
    <span
      className={`rangebar${discuss ? " is-discuss" : ""}`}
      role="img"
      aria-label={`${formatValue(value, unit)}${unit ? " " + unit : ""}${words ? `, usual range ${words}` : ""}`}
    >
      <span className="rangebar-track">
        {b ? <span className="rangebar-band" style={{ left: `${b.start * 100}%`, width: `${(b.end - b.start) * 100}%` }} /> : null}
        <span className="rangebar-dot" style={{ left: `${x * 100}%` }} />
      </span>
      {showLabels && b ? (
        <span className="rangebar-labels" aria-hidden="true">
          {low != null ? <span style={{ left: `${b.start * 100}%` }}>{formatValue(low)}</span> : null}
          {high != null ? <span style={{ left: `${b.end * 100}%` }}>{formatValue(high)}</span> : null}
        </span>
      ) : null}
    </span>
  );
}

export function Sparkline({
  points,
  low,
  high,
  width = 96,
  height = 28,
}: {
  points: LabPoint[];
  low?: number | null;
  high?: number | null;
  width?: number;
  height?: number;
}) {
  const vals = points.map((p) => p.value);
  const pts = points.filter((p) => p.value !== null);
  if (pts.length < 2) return <svg width={width} height={height} aria-hidden="true" />;
  const d = chartDomain(low, high, vals);
  const pad = 4;
  const xs = points.map((_, i) => pad + (i / Math.max(1, points.length - 1)) * (width - pad * 2));
  const y = (v: number) => height - pad - position(v, d) * (height - pad * 2);
  const b = band(low, high, d);
  const last = points[points.length - 1]!;
  const lastDiscuss = isDiscuss(last.flag);
  return (
    <svg className="sparkline" width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      {b ? (
        <rect
          className="spark-band"
          x={0}
          width={width}
          y={height - pad - b.end * (height - pad * 2)}
          height={(b.end - b.start) * (height - pad * 2)}
          rx={3}
        />
      ) : null}
      <path className="spark-line" d={linePath(points.map((p, i) => ({ x: xs[i]!, y: p.value === null ? null : y(p.value) })))} />
      {last.value !== null ? (
        <circle className={`spark-dot${lastDiscuss ? " is-discuss" : ""}`} cx={xs[xs.length - 1]} cy={y(last.value)} r={3} />
      ) : null}
    </svg>
  );
}

export function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(640);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = (size: number) => setW(Math.max(240, Math.floor(size)));
    measure(el.clientWidth);
    const ro = new ResizeObserver(([entry]) => measure(entry!.contentRect.width));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

const MONTHS_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Blood pressure's bottom number: usual 60 to 79 mmHg (vault D50 flags high from 80, low under 60). */
export const BP_DIASTOLIC = { low: 60, high: 79 };

/**
 * X labels. With a handful of readings, label the readings themselves (real dates); with
 * many, label months or years. Labels closer than 64 px to the previous one are dropped.
 */
function dateTicks(ts: number[], tMin: number, tMax: number, x: (t: number) => number): { t: number; label: string }[] {
  const longSpan = tMax - tMin > 300 * 86_400_000;
  const candidates =
    ts.length <= 6
      ? ts.map((t) => {
          const d = new Date(t);
          return { t, label: longSpan ? `${MONTHS_SHORT[d.getMonth()]} ${d.getFullYear()}` : `${MONTHS_SHORT[d.getMonth()]} ${d.getDate()}` };
        })
      : timeTicks(tMin, tMax);
  const out: { t: number; label: string }[] = [];
  for (const c of candidates) {
    if (!out.length || x(c.t) - x(out[out.length - 1]!.t) >= 64) out.push(c);
  }
  return out;
}

function timeTicks(min: number, max: number): { t: number; label: string }[] {
  const spanDays = (max - min) / 86_400_000;
  const start = new Date(min);
  const out: { t: number; label: string }[] = [];
  if (spanDays > 900) {
    for (let y = start.getFullYear() + 1; y <= new Date(max).getFullYear(); y++) {
      out.push({ t: new Date(y, 0, 1).getTime(), label: String(y) });
    }
    return out;
  }
  const step = spanDays > 400 ? 3 : spanDays > 160 ? 2 : 1;
  const d = new Date(start.getFullYear(), start.getMonth() + 1, 1);
  while (d.getTime() <= max) {
    if (d.getMonth() % step === 0) {
      const label = d.getMonth() === 0 ? String(d.getFullYear()) : MONTHS_SHORT[d.getMonth()]!;
      out.push({ t: d.getTime(), label });
    }
    d.setMonth(d.getMonth() + 1);
  }
  return out;
}

/** The full chart on a result's page. Hover or arrow keys show each value. */
export function TrendChart({
  points,
  low,
  high,
  unit,
  title,
  onOpen,
  height = 260,
}: {
  points: LabPoint[];
  low?: number | null;
  high?: number | null;
  unit?: string | null;
  title: string;
  onOpen?: (p: LabPoint) => void;
  height?: number;
}) {
  const [wrapRef, width] = useWidth<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const data = useMemo(
    () =>
      points
        .map((p) => ({ ...p, t: parseDate(p.date)?.getTime() ?? NaN }))
        .filter((p) => Number.isFinite(p.t) && p.value !== null) as (LabPoint & { t: number; value: number })[],
    [points],
  );

  const m = { top: 16, right: 20, bottom: 30, left: 44 };
  const iw = width - m.left - m.right;
  const ih = height - m.top - m.bottom;

  if (data.length === 0) {
    return (
      <div className="chart chart-empty" ref={wrapRef}>
        <p>No values in this period.</p>
      </div>
    );
  }

  const pair = data.some((p) => p.value2 != null);
  // Blood pressure: the bottom number has its own usual range (D50: high from 80, low under 60).
  const low2 = pair ? BP_DIASTOLIC.low : null;
  const high2 = pair ? BP_DIASTOLIC.high : null;
  const d = chartDomain(low, high, [...data.map((p) => p.value), ...data.map((p) => p.value2 ?? null), low2, high2]);
  const ticks = niceTicks(d, 4).filter((t) => t >= d.min && t <= d.max);
  let tMin = data[0]!.t;
  let tMax = data[data.length - 1]!.t;
  if (tMin === tMax) {
    tMin -= 15 * 86_400_000;
    tMax += 15 * 86_400_000;
  }
  const x = (t: number) => m.left + ((t - tMin) / (tMax - tMin)) * iw;
  const y = (v: number) => m.top + ih - position(v, d) * ih;
  const b = band(low, high, d);
  const b2 = pair ? band(low2, high2, d) : null;
  const xs = data.map((p) => x(p.t));
  const act = active !== null ? data[active] : null;

  const onMove = (e: React.PointerEvent<SVGSVGElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width) setActive(nearestIndex(xs, (e.clientX - rect.left) * width / rect.width));
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      e.preventDefault();
      setActive((a) => {
        const cur = a ?? data.length - 1;
        return Math.min(data.length - 1, Math.max(0, cur + (e.key === "ArrowRight" ? 1 : -1)));
      });
    } else if (e.key === "Enter" && act && onOpen) onOpen(act);
  };

  const tipLeft = act ? Math.min(Math.max(x(act.t), 90), width - 90) : 0;

  return (
    <div
      className="chart"
      ref={wrapRef}
      tabIndex={0}
      role="group"
      aria-label={`${title} chart. Use the left and right arrow keys to hear each value.`}
      onKeyDown={onKey}
      onBlur={() => setActive(null)}
    >
      <svg
        width={width}
        height={height}
        viewBox={`0 0 ${width} ${height}`}
        onPointerMove={onMove}
        onPointerLeave={() => setActive(null)}
        onClick={() => act && onOpen?.(act)}
        style={{ cursor: onOpen ? "pointer" : undefined }}
        aria-hidden="true"
      >
        {ticks.map((t) => (
          <g key={t}>
            <line className="chart-grid" x1={m.left} x2={width - m.right} y1={y(t)} y2={y(t)} />
            <text className="chart-tick" x={m.left - 10} y={y(t)} dy="0.32em" textAnchor="end">
              {formatValue(t)}
            </text>
          </g>
        ))}
        {b ? <rect className="chart-band" x={m.left} width={iw} y={m.top + ih - b.end * ih} height={(b.end - b.start) * ih} rx={4} /> : null}
        {b2 ? <rect className="chart-band chart-band-2" x={m.left} width={iw} y={m.top + ih - b2.end * ih} height={(b2.end - b2.start) * ih} rx={4} /> : null}
        {dateTicks(data.map((p) => p.t), tMin, tMax, x).map((tk) => (
          <text key={tk.t} className="chart-tick" x={x(tk.t)} y={height - 8} textAnchor="middle">
            {tk.label}
          </text>
        ))}
        {act ? <line className="chart-cross" x1={x(act.t)} x2={x(act.t)} y1={m.top} y2={m.top + ih} /> : null}
        {pair ? <path className="chart-line chart-line-2" d={linePath(data.map((p) => ({ x: x(p.t), y: p.value2 != null ? y(p.value2) : null })))} /> : null}
        {pair
          ? data.map((p, i) =>
              p.value2 != null ? <circle key={`b${i}`} className={`chart-dot chart-dot-2${i === active ? " is-active" : ""}`} cx={x(p.t)} cy={y(p.value2)} r={i === active ? 5 : 3.5} /> : null,
            )
          : null}
        <path className="chart-line" d={linePath(data.map((p) => ({ x: x(p.t), y: y(p.value) })))} />
        {data.map((p, i) => (
          <circle
            key={i}
            className={`chart-dot${isDiscuss(p.flag) ? " is-discuss" : ""}${i === active ? " is-active" : ""}`}
            cx={x(p.t)}
            cy={y(p.value)}
            r={i === active ? 6.5 : 5}
          />
        ))}
      </svg>
      {pair ? (
        <div className="chart-legend" aria-hidden="true">
          <span><i className="key key-1" />Systolic (top number)</span>
          <span><i className="key key-2" />Diastolic (bottom number)</span>
        </div>
      ) : null}
      {act ? (
        <div className="chart-tip" style={{ left: tipLeft, top: Math.max(0, y(act.value) - 76) }} role="status">
          <strong className="num">
            {pairValue(act.value, act.value2, unit)}
            {unit ? <span className="chart-tip-unit">{unitGap(unit)}{unit}</span> : null}
          </strong>
          <span>{shortDate(act.date)}</span>
          {act.flag && act.flag !== "normal" ? <span className="chart-tip-flag">{flagWords(act.flag)}</span> : null}
          {act.note ? <span className="chart-tip-note">{act.note}</span> : null}
        </div>
      ) : null}
    </div>
  );
}
