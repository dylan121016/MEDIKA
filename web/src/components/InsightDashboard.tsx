// A cross-record visual overview. Everything here is drawn from the same LabSeries the
// Health screen uses; it never invents values and never gives a diagnosis.

import type { LabPoint, LabSeries } from "../api/types";
import { formatValue, pointValue, unitGap } from "../lib/format";
import { unitLabel } from "../lib/labels";
import { readingHeatmap, seriesDelta, statusCounts, visualOrder } from "../lib/insights";
import { href } from "../lib/router";
import { Icon } from "./Icon";
import { RangeBar, Sparkline } from "./Charts";

export type VisualSeries = LabSeries & { viewKind: "lab" | "vital" };

function zhDate(value: string | null | undefined): string {
  const day = value?.slice(0, 10) ?? "";
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  return m ? `${Number(m[2])}月${Number(m[3])}日` : day;
}

function deltaWords(s: LabSeries): string {
  const delta = seriesDelta(s);
  if (delta === null) return "只有一个读数";
  if (Math.abs(delta) < Math.max(Math.abs(s.points[0]?.value ?? 0) * 0.01, 1e-9)) return "基本稳定";
  const unit = unitLabel(s.unit);
  // 浮点相减会留下 0.7999999999999997 这类尾数，先收敛到 6 位有效数字。
  const amount = formatValue(Number(Math.abs(delta).toPrecision(6)), unit);
  return `${delta > 0 ? "上升" : "下降"} ${amount}${unit ? unitGap(unit) + unit : ""}`;
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="insight-stat">
      <span className="insight-stat-label">{label}</span>
      <strong className="insight-stat-value num">{value}</strong>
      {hint ? <span className="insight-stat-hint">{hint}</span> : null}
    </div>
  );
}

function TrendCard({ s, memberId }: { s: VisualSeries; memberId: string | null }) {
  const discuss = s.latest.flag != null && s.latest.flag !== "normal";
  const points = s.points.filter((p) => p.value != null).slice(-12);
  return (
    <a
      className={`insight-card${discuss ? " is-discuss" : ""}`}
      href={href(`/health/${encodeURIComponent(s.key)}`, { member: memberId, kind: s.viewKind })}
    >
      <span className="insight-card-top">
        <span className="insight-kind">{s.viewKind === "lab" ? "检验" : "测量"}</span>
        <Icon name="chevronRight" size={15} aria-hidden="true" />
      </span>
      <strong className="insight-card-title">{s.title}</strong>
      <span className="insight-card-value num">
        {pointValue(s.latest as LabPoint, s.unit)}
        {s.unit && s.latest.value != null ? <small>{unitGap(unitLabel(s.unit))}{unitLabel(s.unit)}</small> : null}
      </span>
      <Sparkline points={points} low={s.ref_low} high={s.ref_high} width={132} height={38} />
      {s.latest.value != null && (s.ref_low != null || s.ref_high != null) ? (
        <RangeBar value={s.latest.value} low={s.ref_low} high={s.ref_high} flag={s.latest.flag} unit={s.unit} showLabels />
      ) : null}
      <span className="insight-card-foot">
        <span>{zhDate(s.latest.date)}</span>
        <span>{deltaWords(s)}</span>
      </span>
    </a>
  );
}

export function InsightDashboard({ series, memberId }: { series: VisualSeries[]; memberId: string | null }) {
  const counts = statusCounts(series);
  const heat = readingHeatmap(series, 12);
  const recent = heat.reduce((n, c) => n + c.count, 0);
  const readings = series.reduce((n, s) => n + s.count, 0);
  const total = Math.max(1, counts.total);
  const width = (n: number) => `${Math.round((n / total) * 100)}%`;

  return (
    <div className="insight-dashboard">
      <section className="insight-stats" aria-label="数据摘要">
        <Stat label="指标" value={String(counts.total)} hint="已整理的健康项目" />
        <Stat label="读数" value={String(readings)} hint="全部历史记录" />
        <Stat label="需讨论" value={String(counts.discuss)} hint="不在通常范围或带标记" />
        <Stat label="近 12 周" value={String(recent)} hint="有记录的日期数量" />
      </section>

      <section className="insight-block">
        <div className="insight-heading">
          <div>
            <h2>趋势速览</h2>
            <p>每个小图是一项指标最近 12 次读数。点击可查看完整曲线和来源。</p>
          </div>
          <Icon name="trend" size={20} aria-hidden="true" />
        </div>
        <div className="insight-grid">
          {visualOrder(series).slice(0, 12).map((s) => (
            <TrendCard key={`${s.viewKind}:${s.key}`} s={s} memberId={memberId} />
          ))}
        </div>
        {series.length > 12 ? <p className="insight-more">还有 {series.length - 12} 项指标，可在「健康」页查看。</p> : null}
      </section>

      <section className="insight-block">
        <div className="insight-heading">
          <div>
            <h2>记录热力图</h2>
            <p>颜色表示那天整理进来的读数数量，不代表健康好坏。</p>
          </div>
          <Icon name="calendarPlus" size={20} aria-hidden="true" />
        </div>
        <div className="heatmap-row">
          <div className="heatmap-days" aria-hidden="true">
            <span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span><span>日</span>
          </div>
          <div className="heatmap" role="img" aria-label={`最近 12 周共有 ${recent} 条读数`}>
            {heat.map((cell) => (
              <span
                key={cell.key}
                className={`heat-cell heat-${Math.min(cell.count, 4)}`}
                title={`${zhDate(cell.key)}：${cell.count} 条读数`}
              />
            ))}
          </div>
        </div>
        <div className="heatmap-foot"><span>12 周前</span><span>今天</span></div>
      </section>

      <section className="insight-block">
        <div className="insight-heading">
          <div>
            <h2>状态分布</h2>
            <p>按每项指标的最新读数统计，颜色只用于区分整理状态。</p>
          </div>
          <Icon name="condition" size={20} aria-hidden="true" />
        </div>
        <div className="status-bar" role="img" aria-label={`需讨论 ${counts.discuss} 项，通常范围 ${counts.usual} 项，其他 ${counts.other} 项`}>
          {counts.discuss ? <span className="status-seg status-discuss" style={{ width: width(counts.discuss) }} /> : null}
          {counts.usual ? <span className="status-seg status-usual" style={{ width: width(counts.usual) }} /> : null}
          {counts.other ? <span className="status-seg status-other" style={{ width: width(counts.other) }} /> : null}
        </div>
        <ul className="status-legend">
          <li><i className="status-key status-discuss" />需讨论 <strong className="num">{counts.discuss}</strong></li>
          <li><i className="status-key status-usual" />通常范围 <strong className="num">{counts.usual}</strong></li>
          <li><i className="status-key status-other" />其他 <strong className="num">{counts.other}</strong></li>
        </ul>
      </section>

      <p className="insight-disclaimer">
        这些图形只整理你记录的数据，不用于诊断或治疗。数值和单位以原始报告为准，有疑问请与医生核对。
      </p>
    </div>
  );
}
