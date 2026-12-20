import { useLayoutEffect, useRef, useState } from "react";
import type { LabSeries } from "../api/types";
import { useApp } from "../app/state";
import { isDiscuss, plural } from "../lib/format";
import { change, historyCaution, matchLab, measured, readingIds, reference, revisionLabel, sameDay, varyingRanges, visitQuestion, when } from "../lib/labs";
import type { ReportRow } from "../lib/report";
import { askHaven } from "../lib/router";
import { RangeBar, Sparkline } from "./Charts";
import { FlagMark } from "./FlagMark";
import { Icon } from "./Icon";
import { ReferenceView } from "./ReferenceView";
import { Button, ErrorNote, IconButton, Loading, Notice } from "./ui";
import { VisitQuestions, type QuestionDraft } from "./VisitQuestions";
import "../styles/reader.css";

type Props = {
  rows: ReportRow[];
  current?: ReportRow;
  draft?: QuestionDraft | "saved";
  updateDraft: (value?: QuestionDraft | "saved") => void;
  memberId: string;
  series: LabSeries[];
  choose: (row: ReportRow) => void;
  loading: boolean;
  error?: string;
  retry: () => void;
  marked: boolean;
  page: number;
};

export function ReportGuide(props: Props) {
  const { rows, current, choose, loading, error, retry, page } = props;
  const [index, setIndex] = useState<"all" | "flags" | null>(null);
  const [query, search] = useState("");
  const body = useRef<HTMLDivElement>(null);
  const active = rows.findIndex(r => r.id === current?.id);
  const flags = rows.filter(r => isDiscuss(r.point.flag));
  const list = index === "flags" ? flags : rows;
  const shown = list.filter(r => matchLab(r.series, query));
  const displayIndex = !!index || !current;
  const jump = (row: ReportRow) => {
    search("");
    setIndex(null);
    choose(row);
  };
  useLayoutEffect(() => {
    if (!body.current) return;
    body.current.scrollTop = 0;
    // A choice in the index or a related-result link replaces the focused button.
    if (document.activeElement === document.body) {
      body.current.querySelector<HTMLElement>("h2")?.focus({ preventScroll: true });
    }
  }, [current?.id, index, page, loading]);
  useLayoutEffect(() => {
    setIndex(null);
    search("");
  }, [current?.id, page]);
  return (
    <aside className="report-guide" aria-label="报告结果">
      {loading ? <Loading>正在查找已保存的结果…</Loading> : error ? <ErrorNote message={error} onRetry={retry} /> :
        !rows.length ? <p className="report-empty">此人的档案中没有与此文件关联的已保存化验读数。请查看原件并完成导入核对。</p> : (
          <>
            <header className="report-nav">
              <div>
                <button type="button" aria-expanded={displayIndex && index !== "flags"} className="report-all"
                  onClick={() => { setIndex(index === "all" && current ? null : "all"); search(""); }}>
                  {plural(rows.length, "result")} <Icon name="chevronDown" size={15} />
                </button>
                {flags.length > 0 && <button type="button" className="report-flags" aria-pressed={index === "flags"}
                  onClick={() => { setIndex(index === "flags" ? null : "flags"); search(""); }}>
                  {flags.length} 项已标记
                </button>}
              </div>
              {current && <div className="report-arrows">
                <IconButton label="上一项结果" icon="chevronLeft" disabled={active <= 0} onClick={() => jump(rows[active - 1]!)} />
                <span className="num">{active + 1} / {rows.length}</span>
                <IconButton label="下一项结果" icon="chevronRight" disabled={active >= rows.length - 1} onClick={() => jump(rows[active + 1]!)} />
              </div>}
            </header>
            <div ref={body} className="report-notes">
              {displayIndex ? <>
                <div className="report-index-top">
                  <h2 tabIndex={-1}>{index === "flags" ? "标记的结果" : "已保存的结果"}</h2>
                  {current && <button type="button" className="trend-link" onClick={() => jump(current)}>返回结果</button>}
                </div>
                {!current && <p className="soft small">第 {page} 页没有选中的结果。请选择一条读数以查看其出处。</p>}
                {list.length > 6 && <input type="search" autoComplete="off" aria-label="搜索此报告" placeholder="在这份报告中查找某项检查"
                  value={query} onChange={e => search(e.target.value)} />}
                {shown.length === 0 && <p role="status">没有符合搜索条件的已保存检验。</p>}
                <div className="report-index">
                  {shown.map(r => <button key={r.id} type="button" onClick={() => jump(r)} aria-pressed={current?.id === r.id}>
                    <span><strong>{r.series.title}</strong>
                      <small>{r.page ? `第 ${r.page} 页` : "页码未知"} · {when(r.point)}</small>
                    </span>
                    <span><strong className="num">{measured(r.point, r.series.unit)}</strong><FlagMark point={r.point} /></span>
                  </button>)}
                </div>
                <p className="soft small">此处只显示已保存的化验读数。请查看原件中是否有备注以及 MEDIKA 遗漏的结果。</p>
              </> : current && <Explanation key={current.id} {...props} row={current} />}
            </div>
          </>
        )}
    </aside>
  );
}

function Explanation({ row, rows, series, memberId, choose, marked, draft, updateDraft }: Props & { row: ReportRow }) {
  const { status } = useApp();
  const saved = draft === "saved";
  const [saving, save] = useState(!!draft && !saved);
  const [reading, read] = useState(false);
  const { point: p, series: s, prior } = row;
  const interval = reference(p, s.unit);
  const history = s.points.filter(t => t.date && t.date <= p.date);
  const varied = varyingRanges(history);
  const delta = change(row);
  const pairs = sameDay(row, series).flatMap(pair => rows.filter(t => t.id === pair.point.record_id));
  const guide = s.guide;
  const actions = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (saving) {
      actions.current?.querySelector("textarea")?.focus({ preventScroll: true });
      actions.current?.scrollIntoView?.({ block: "nearest" });
    }
  }, [saving]);

  return (
    <>
      <section className="report-fact">
        <p className="report-kicker">{when(p)} {row.page && <> · Page {row.page}</>}</p>
        <h2 tabIndex={-1} aria-live="polite">{s.title}</h2>
        {s.what && <p>{s.what}</p>}
        <div className="report-measure">
          <strong className="num">{measured(p, s.unit)}</strong>
          <FlagMark point={p} />
        </div>
        {p.flag?.startsWith("critical") && <Notice>已标记为危急值。请核对报告日期。如果是新出现的结果，请及时联系您的医护团队。</Notice>}
        {p.revision && <Notice>{revisionLabel(p.revision)}. Verify the final report.</Notice>}
        {interval && p.value != null && (p.ref_low != null || p.ref_high != null) &&
          <RangeBar value={p.value} low={p.ref_low} high={p.ref_high} unit={s.unit} flag={p.flag} />}
        {interval && <p className="report-range">
          {p.range_source === "guide" ? "通用参考" : "报告范围"} <strong>{interval}</strong>
        </p>}
        {p.original_unit && p.original_value != null && p.original_value !== p.value &&
          <p className="small">Recorded as {p.original_value} {p.original_unit} before conversion.</p>}
        {p.note && <p className="small">{p.note}</p>}
        {!marked && <p className="soft small">{row.page ? "请核对原件，MEDIKA 无法定位到唯一对应行。" : "请核对原件，页码未知。"}</p>}
        {row.line && <details className="report-exact">
          <summary>MEDIKA 读取的文字</summary>
          <p>{row.line}</p><small>将这些文字与原件核对。</small>
        </details>}
      </section>
      {row.caution ? <Notice>{row.caution}. Check the source before comparing these results.</Notice> : prior && (
        <section className="report-change">
          <div>
            <h3>Since {when(prior)}</h3>
            {delta ? <p><strong>{delta.words}</strong> {delta.same ? "from" : "than"} {measured(prior, s.unit)}.</p> :
              <p>比较这些读数前，请核对每份报告的确切措辞。</p>}
          </div>
          {delta && !historyCaution(history) && <Sparkline points={history} width={96} height={38}
            low={varied ? undefined : p.ref_low} high={varied ? undefined : p.ref_high} />}
          {varied && <small>这些报告中的参考范围各不相同。</small>}
        </section>
      )}
      {guide && <section className="report-insight">
        <h3>{guide.title}</h3>
        {!reading && <p>{guide.insight}</p>}
        <button type="button" className="trend-link" aria-expanded={reading} onClick={e => {
          if (!reading) {
            const button = e.currentTarget;
            requestAnimationFrame(() => button.closest("section")?.scrollIntoView?.({ block: "start" }));
          }
          read(!reading);
        }}>
          <Icon name="book" size={16} /> {reading ? "关闭读数指南" : "阅读指南"}
        </button>
        {reading && <ReferenceView id={guide.reference_id} />}
      </section>}
      {pairs.length > 0 && <section className="report-related">
        <h3>此报告上还有</h3>
        {pairs.map(other => <button type="button" key={other.id} onClick={() => choose(other)}>
          <span>{other.series.title}</span><strong className="num">{measured(other.point, other.series.unit)}</strong>
          <Icon name="arrowRight" size={16} />
        </button>)}
      </section>}
      <div className="report-actions" ref={actions}>
        {saving ? <VisitQuestions memberId={memberId} initial={[visitQuestion(row)]} newTitle="化验复查"
          draft={saved ? undefined : draft} onEdit={updateDraft}
          close={didSave => { save(false); updateDraft(didSave || saved ? "saved" : undefined); }} /> : <>
          {saved && <p role="status"><Icon name="check" size={16} /> 问题已保存到就诊</p>}
          <div className="reading-actions">
            <Button size="sm" variant={status.ready ? "secondary" : "primary"} icon="calendarPlus" onClick={() => save(true)}>保存问题</Button>
            {status.ready && <Button size="sm" variant="primary" icon="ask" onClick={() => askHaven(memberId,
              prior ? "请解释这些数值。有什么变化？就诊时我应该问些什么？" :
                "用通俗易懂的语言解释这个结果。就诊时我该问些什么？", readingIds([row]))}>
              问 MEDIKA
            </Button>}
          </div>
        </>}
      </div>
    </>
  );
}
