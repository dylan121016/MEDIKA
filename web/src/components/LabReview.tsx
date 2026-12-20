import { useMemo, useState } from "react";
import { VisitQuestions } from "./VisitQuestions";
import { ReadReportButton } from "./DocumentViewer";
import { FlagMark } from "./FlagMark";
import { LabReport } from "./LabReport";
import { ReadingGuide } from "./ReadingGuide";
import type { LabPoint, LabSeries } from "../api/types";
import { useApp } from "../app/state";
import { isDiscuss, longDate, plural } from "../lib/format";
import { change, flagLabel, historyCaution, labDates, matchLab, measured, readiness, readingIds, reference, reviewRows, revisionLabel, varyingRanges, visitQuestion, when, type Reading } from "../lib/labs";
import { askHaven, COMPARE_READINGS, href } from "../lib/router";
import { RangeBar, Sparkline, TrendChart } from "./Charts";
import { Icon } from "./Icon";
import { Button, Notice } from "./ui";

function toTrend(r: Reading, memberId: string) {
  return href(`/health/${encodeURIComponent(r.series.key)}`, { member: memberId });
}

// Kept as one string so the localisation layer can translate the whole clause
// instead of the stray words ("than", "on") that break Chinese word order.
function tCompare(same: boolean, reading: string, whenText: string): string {
  return `${same ? "from" : "than"} 读数 ${reading} on ${whenText}.`;
}

export function QuestionForVisit({ reading, memberId }: { reading: Reading; memberId: string }) {
  const [open, setOpen] = useState(false);
  return open ? (
    <VisitQuestions initial={[visitQuestion(reading)]} memberId={memberId} newTitle="化验复查" close={() => setOpen(false)} />
  ) : (
    <Button size="sm" icon="calendarPlus" onClick={() => setOpen(true)}>保存问题</Button>
  );
}

function SourceButton({ point: p, series }: { point: LabPoint; series: LabSeries }) {
  const { openPanel } = useApp();
  const interval = reference(p, series.unit);
  return (
    <button className="reading-source" type="button" disabled={!p.record_id} onClick={() => p.record_id && openPanel({ kind: "record", id: p.record_id, label: series.title })}>
      <Icon name="document" size={18} />
      <span>
        <strong>{measured(p, series.unit)}</strong> on {when(p)}
        <span>{[revisionLabel(p.revision), p.provider || (p.source === "manual" ? "手动录入" : "查看记录"),
          interval && (p.range_source === "guide" ? "通用参考" : "记录范围") + interval].filter(Boolean).join(" · ")}</span>
        {p.original_unit && p.original_value != null && p.original_value !== p.value && <span>Originally {p.original_value} {p.original_unit}</span>}
      </span>
      <Icon name="chevronRight" size={16} />
    </button>
  );
}

export function ReadingDetails({ reading: r, memberId, compact = false, list }: { reading: Reading; memberId: string; compact?: boolean; list?: LabSeries[] }) {
  const { openPanel, status } = useApp();
  const { series: s, point: p, prior } = r;
  const interval = reference(p, s.unit);
  const step = change(r);
  const history = s.points.filter((t) => t.date && t.date <= p.date);
  const multiple = historyCaution(history);
  const varied = varyingRanges(history);
  const ids = readingIds([r]);
  return (
    <div className={compact ? "reading-detail spotlight" : "reading-detail"}>
      {compact && <div className="reading-title">
        <div><h3>{s.title}</h3><span className="soft small">{when(p)}</span></div>
        <div><strong className="num">{measured(p, s.unit)}</strong><FlagMark point={p} /></div>
      </div>}
      {p.flag?.startsWith("critical") && <Notice>已标记为危急值。请核对日期和原始报告。如果是新出现的结果，请及时联系您的医护团队。</Notice>}
      {p.revision && <Notice>{revisionLabel(p.revision)}. Check against the latest report before comparing results.</Notice>}
      {s.what && <p>{s.what}</p>}
      {compact && (history.filter((t) => t.value != null).length > 1 && !multiple ? (
        <TrendChart points={history} low={varied ? null : p.ref_low} high={varied ? null : p.ref_high}
          unit={s.unit} title={s.title} height={162} onOpen={(t) => t.record_id && openPanel({ kind: "record", id: t.record_id, label: s.title })} />
      ) : p.value != null && interval ? (
        <RangeBar value={p.value} low={p.ref_low} high={p.ref_high} unit={s.unit} flag={p.flag} showLabels />
      ) : null)}
      {compact && interval && <p className="reading-range">
        {!varied && !multiple && <i className="band-swatch" aria-hidden="true" />}
        {p.range_source === "guide" ? "通用参考" : "报告范围"} {interval}
      </p>}
      {r.caution ? <p className="reading-caution">{r.caution}. Check the source records before comparing.</p> :
        step && prior ? <p><strong>{step.words}</strong> {tCompare(step.same, measured(prior, s.unit), when(prior))}</p> :
          prior && <p>这些结果包含文字描述或限制。请核对每份报告的措辞。</p>}
      {compact && multiple && !r.caution && <p className="soft small">{multiple} Open the full history to see each report.</p>}
      {varied && prior && <p className="soft small">此历史记录中的参考范围各不相同。每个结果保留各自的范围。</p>}
      {!compact && <div className="reading-sources">
        {prior && <SourceButton point={prior} series={s} />}
        <SourceButton point={p} series={s} />
      </div>}
      <ReadingGuide reading={r} memberId={memberId} list={list} compact={compact} />
      <div className="reading-actions">
        {status.ready && ids.length > 0 && (
          <Button size="sm" variant="primary" icon="ask" onClick={() => askHaven(memberId,
            prior && !r.caution ? `这两次${s.title}结果有什么变化？能看出什么？` :
              prior ? `这两个${s.title}结果可以比较吗？请解释报告显示了什么。` :
                `请用通俗的话解释这个${s.title}结果意味着什么？`, ids)}>
            {prior && step && !step.same ? "询问这项变化" : "询问此事"}
          </Button>
        )}
        {p.file_id && p.record_id && <ReadReportButton fileId={p.file_id} memberId={memberId} recordId={p.record_id} />}
        <a className="trend-link" href={toTrend(r, memberId)}>完整历史 <Icon name="arrowRight" size={16} /></a>
        {compact && p.record_id && <button type="button" className="trend-link" onClick={() => openPanel({ kind: "record", id: p.record_id!, label: s.title })}>来源</button>}
        {!compact && <QuestionForVisit reading={r} memberId={memberId} />}
      </div>
    </div>
  );
}

function readingKey(r: Reading) {
  return r.point.record_id ?? r.series.key + r.point.date;
}

export function LabSpotlight({ list, memberId }: { list: LabSeries[]; memberId: string }) {
  const [selected, setSelected] = useState("");
  const rows = useMemo(() => reviewRows(list), [list]);
  const featured = rows.slice(0, 5);
  const active = featured.find((r) => readingKey(r) === selected) ?? featured[0];
  if (!active) return null;
  const flagged = rows.filter((r) => isDiscuss(r.point.flag)).length;
  return (
    <section className="lab-feature">
      <header>
        <div>
          <h2>最新化验结果</h2>
          <span className="soft small">{plural(rows.length, "result")}{flagged ? `，${flagged} 项已标记` : ""}</span>
        </div>
        <a className="trend-link" href={href("/health", { member: memberId })}>查看所有结果 <Icon name="arrowRight" size={17} /></a>
      </header>
      <div className="lab-workspace">
        <div className="lab-picks" role="group" aria-label="浏览检测项目">
          {featured.map((r) => (
            <button type="button" key={readingKey(r)} aria-pressed={active === r} onClick={() => setSelected(readingKey(r))}>
              <span>
                <strong>{r.series.title}</strong>
                <span className="small soft">{when(r.point, true)}</span>
              </span>
              <span>
                <strong className="num">{measured(r.point, r.series.unit)}</strong>
                <FlagMark point={r.point} />
              </span>
              <Icon name="chevronRight" size={16} />
            </button>
          ))}
        </div>
        <ReadingDetails key={readingKey(active)} reading={active} memberId={memberId} compact />
      </div>
    </section>
  );
}

function LabRow({ r, list, memberId, chosen, disabled, onToggle, open, expand }: {
  r: Reading; list: LabSeries[]; memberId: string; chosen: boolean; disabled: boolean; onToggle: () => void; open: boolean; expand: () => void;
}) {
  const { series: s, point: p } = r;
  const step = change(r);
  const history = s.points.filter((v) => v.date && v.date <= p.date);
  const label = readiness(r);
  return (
    <li className={open ? "lab-review-item expanded" : "lab-review-item"}>
      <div className="review-cols">
        <input type="checkbox" checked={chosen} disabled={disabled} onChange={onToggle} aria-label={`Select ${s.title} on ${when(p)}`} />
        <button type="button" className="review-tap" onClick={expand} aria-expanded={open}>
          <span className="review-name">
            <strong>{s.title}</strong><span className="soft small">{when(p, true)}</span>
          </span>
          <span className="lab-review-value num">
            <strong>{measured(p, s.unit)}</strong><FlagMark point={p} />
          </span>
          <span className="review-before num">
            {r.prior ? <>{measured(r.prior, s.unit)}<span className="small soft">{when(r.prior, true)}</span></> : <span className="small soft">{r.caution || "无匹配"}</span>}
          </span>
          <span className="review-delta num">
            {step ? <><span title={step.words}>{step.compact}</span>{label !== flagLabel(p.flag) && <span className="small soft">{label}</span>}</> :
              <span className="small soft">{r.caution || (r.prior ? "查看措辞" : "—")}</span>}
          </span>
          <span className="review-spark">
            {history.length > 1 && !historyCaution(history) &&
              <Sparkline points={history.slice(-12)} width={86} height={34} low={varyingRanges(history) ? null : p.ref_low} high={varyingRanges(history) ? null : p.ref_high} />}
          </span>
          <Icon name={open ? "chevronDown" : "chevronRight"} size={17} />
        </button>
      </div>
      {open && <ReadingDetails reading={r} memberId={memberId} list={list} />}
    </li>
  );
}

export function LabReview({ list, memberId }: { list: LabSeries[]; memberId: string }) {
  const dates = useMemo(() => labDates(list), [list]);
  const [date, setDate] = useState("latest");
  const [baseline, setBaseline] = useState("previous");
  const [filter, setFilter] = useState<"all" | "flagged" | "changed">("all");
  const [search, setSearch] = useState("");
  const [report, setReport] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [opened, setOpened] = useState<string | null>(null);
  const { status } = useApp();
  const rows = useMemo(() => reviewRows(list, date, baseline), [list, date, baseline]);
  const flagged = rows.filter((r) => isDiscuss(r.point.flag));
  const changed = rows.filter((r) => !r.caution && r.prior?.flag && r.point.flag && r.point.flag !== r.prior.flag);
  const visible = (filter === "all" ? rows : filter === "flagged" ? flagged : changed).filter((r) => matchLab(r.series, search));
  const selected = rows.filter((r) => picked.includes(readingKey(r)));
  const ids = readingIds(selected);
  const [question, setQuestion] = useState("");
  function reset() {
    setReport(false);
    setPicked([]);
    setOpened(null);
    setQuestion("");
    setFilter("all");
  }
  return (
    <section className="lab-review" aria-label="化验复查">
      <div className="review-filters">
        <label>结果来自
          <select value={date} onChange={(e) => { setDate(e.target.value); setBaseline("previous"); reset(); }}>
            <option value="latest">每项检验的最新结果</option>
            {dates.map((d) => <option key={d} value={d}>{longDate(d) || "日期未知"}</option>)}
          </select>
        </label>
        <label>与…比较
          <select value={baseline} onChange={(e) => { setBaseline(e.target.value); reset(); }}>
            <option value="previous">上一次读数</option>
            {dates.filter((d) => d && d < (date === "latest" ? dates[0]! : date)).map((d) => <option key={d} value={d}>{longDate(d)}</option>)}
          </select>
        </label>
        <label className="lab-search">查找检测项目
          <input type="search" placeholder="试试低密度脂蛋白或铁" value={search} onChange={(e) => setSearch(e.target.value)} />
        </label>
      </div>
      <div className="review-options" role="group" aria-label="筛选结果">
        {([["all", "全部", rows.length], ["flagged", "已标记", flagged.length], ["changed", "标记已更改", changed.length]] as const).map(([id, name, n]) =>
          <button type="button" key={id} onClick={() => setFilter(id)} aria-pressed={id === filter}>{name} <span>{n}</span></button>)}
      </div>
      {selected.length > 0 ? (
        <div className="ask-selection">
          <div><strong>已选择 {plural(ids.length, "reading")}</strong>
            <button type="button" className="trend-link" onClick={() => { setPicked([]); setQuestion(""); }}>清除选择</button>
          </div>
          <p>{selected.map((r) => r.series.title).join(", ")}</p>
          {status.ready && <form onSubmit={(e) => {
            e.preventDefault();
            askHaven(memberId, question.trim() || "请综合解读这些选中的检查结果。有什么变化？下次就诊时我应该问些什么？", ids);
          }}>
            <input aria-label="关于所选结果的问题" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="这些读数合在一起是什么意思？" />
            <Button type="submit" variant="primary" icon="ask">问 MEDIKA</Button>
          </form>}
          <div className="report-action">
            {ids.length > 1 && <Button size="sm" icon="health" onClick={() => askHaven(memberId, COMPARE_READINGS, ids)}>
              Compare readings
            </Button>}
            <Button size="sm" icon="print" onClick={() => setReport(true)}>准备报告</Button>
            <span>打印、PDF、CSV 或 FHIR</span>
          </div>
          {report && <LabReport memberId={memberId} ids={ids}
            currentIds={selected.flatMap(r => r.point.record_id ? [r.point.record_id] : [])} close={() => setReport(false)} />}
        </div>
      ) : (
        <p className="lab-review-hint">打开某项检测可查看其来源。最多选择八项读数进行比较或生成报告。</p>
      )}
      {visible.length > 0 ? (
        <div className="review-table">
          <div className="review-head" aria-hidden="true"><span>检测</span><span>结果</span><span>更早</span><span>修改</span><span>历史</span></div>
          <ul>
            {visible.map((r) => {
              const key = readingKey(r);
              const chosen = picked.includes(key);
              return <LabRow key={key} r={r} list={list} memberId={memberId} chosen={chosen}
                open={opened === key} expand={() => setOpened(opened === key ? null : key)}
                disabled={!r.point.record_id || (!chosen && readingIds([...selected, r]).length > 8)}
                onToggle={() => setPicked(chosen ? picked.filter((x) => x !== key) : [...picked, key])} />;
            })}
          </ul>
        </div>
      ) : <div className="review-empty">没有符合这些筛选条件的结果。 <Button variant="quiet" size="sm" onClick={() => { setFilter("all"); setSearch(""); }}>显示全部</Button></div>}
      <p className="lab-review-hint">Check the original report before comparing results. Test methods and reference ranges can differ between labs. A flag alone can’t tell you what caused a change. {rows.some((r) => r.series.unit === "%") && "标注 pp 的变化以百分点表示。"}</p>
    </section>
  );
}
