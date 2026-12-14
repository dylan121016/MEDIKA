// Maths for range bars, sparklines and charts. Pure functions (tested in range.test.ts).
// A usual range may be two-sided (70 to 99), or one-sided: "under 100" (high only) or
// "over 40" (low only). The domain always shows the whole usual range plus every value,
// with breathing room, so the marker is never pinned to an edge.

export interface Domain {
  min: number;
  max: number;
}

const finite = (n: number | null | undefined): n is number => typeof n === "number" && Number.isFinite(n);

/** A lower bound of zero (or below) means "no lower limit": "under 100", not "0 to 99". */
export function effectiveLow(low: number | null | undefined): number | null {
  return finite(low) && low > 0 ? low : null;
}

/** For a single value on a range bar: the whole usual range and the value, with room. */
export function rangeDomain(
  lowIn: number | null | undefined,
  high: number | null | undefined,
  values: ReadonlyArray<number | null | undefined>,
): Domain {
  const low = effectiveLow(lowIn);
  const pts = values.filter(finite);
  const anchors: number[] = [...pts];
  if (finite(low)) anchors.push(low);
  if (finite(high)) anchors.push(high);
  // One-sided ranges get a visible band: "under 100" shows down to 60% of the limit,
  // "over 40" shows up to 140% of it.
  if (finite(high) && !finite(low)) anchors.push(high >= 0 ? high * 0.6 : high * 1.4);
  if (finite(low) && !finite(high)) anchors.push(low >= 0 ? low * 1.4 : low * 0.6);
  if (anchors.length === 0) return { min: 0, max: 1 };

  let lo = Math.min(...anchors);
  let hi = Math.max(...anchors);
  let span = hi - lo;
  if (span === 0) span = Math.abs(hi) * 0.2 || 1;
  const pad = span * 0.18;
  lo -= pad;
  hi += pad;
  // Most health values cannot be negative; never show a negative axis for them.
  if (Math.min(...anchors) >= 0 && lo < 0) lo = 0;
  return { min: lo, max: hi };
}

/**
 * For a trend (chart, sparkline). Honest about size: the axis always covers the usual range
 * (a one-sided "under 100" covers its limit) and every value, never shrinks to a sliver that
 * makes a small change look dramatic (at least 40% of the largest value tall), and starts and
 * ends on round ticks with a gridline above the highest point. Bands for "under X" run down
 * to the axis floor; "over X" bands run up to the top.
 */
export function chartDomain(
  lowIn: number | null | undefined,
  high: number | null | undefined,
  values: ReadonlyArray<number | null | undefined>,
): Domain {
  const low = effectiveLow(lowIn);
  const pts = values.filter(finite);
  if (pts.length === 0) return rangeDomain(low, high, values);
  const edges = [low, high].filter(finite);
  let lo = Math.min(...pts, ...edges);
  const top = Math.max(...pts, ...edges);
  const nonNegative = Math.min(...pts, ...edges) >= 0;
  const minSpan = Math.abs(top) * 0.4 || 1;
  if (top - lo < minSpan) lo = top - minSpan;
  if (nonNegative && lo < 0) lo = 0;
  const step = niceStep(top - lo, 4);
  let min = Math.floor(lo / step) * step;
  if (nonNegative && min < 0) min = 0;
  let max = Math.ceil(top / step) * step;
  if (max - top < step * 0.25) max += step; // a gridline above the highest point
  return { min: Number(min.toFixed(10)), max: Number(max.toFixed(10)) };
}

function niceStep(span: number, count: number): number {
  const raw = (span > 0 ? span : 1) / Math.max(1, count);
  const mag = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
}

/** Where a value sits in the domain, 0..1, clamped. */
export function position(value: number, d: Domain): number {
  if (d.max === d.min) return 0.5;
  return Math.min(1, Math.max(0, (value - d.min) / (d.max - d.min)));
}

/** The usual-range band as fractions of the domain; open ends run to the edge. */
export function band(
  lowIn: number | null | undefined,
  high: number | null | undefined,
  d: Domain,
): { start: number; end: number } | null {
  const low = effectiveLow(lowIn);
  if (!finite(low) && !finite(high)) return null;
  const start = finite(low) ? position(low, d) : 0;
  const end = finite(high) ? position(high, d) : 1;
  return { start: Math.min(start, end), end: Math.max(start, end) };
}

/** Where a value is relative to the usual range (computed in code, never by a model). */
export function relation(
  value: number,
  low: number | null | undefined,
  high: number | null | undefined,
): "below" | "within" | "above" | "unknown" {
  if (!finite(low) && !finite(high)) return "unknown";
  if (finite(low) && value < low) return "below";
  if (finite(high) && value > high) return "above";
  return "within";
}

/** Clean axis ticks (1, 2, 2.5, 5 × 10^n steps), about `count` of them, inside the domain. */
export function niceTicks(d: Domain, count = 4): number[] {
  const span = d.max - d.min;
  if (!(span > 0)) return [d.min];
  const raw = span / Math.max(1, count);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const first = Math.ceil(d.min / step) * step;
  const ticks: number[] = [];
  for (let v = first; v <= d.max + step * 1e-9; v += step) ticks.push(Number(v.toFixed(10)));
  return ticks;
}

/** SVG path through points (x, y in pixels); gaps (null values) break the line. */
export function linePath(points: ReadonlyArray<{ x: number; y: number | null }>): string {
  let d = "";
  let pen = false;
  for (const p of points) {
    if (p.y === null) {
      pen = false;
      continue;
    }
    d += `${pen ? "L" : "M"}${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
    pen = true;
  }
  return d;
}

/** Index of the point whose x is nearest to `x` (for the chart crosshair). */
export function nearestIndex(xs: ReadonlyArray<number>, x: number): number {
  let best = -1;
  let bestDist = Infinity;
  xs.forEach((px, i) => {
    const dist = Math.abs(px - x);
    if (dist < bestDist) {
      best = i;
      bestDist = dist;
    }
  });
  return best;
}
