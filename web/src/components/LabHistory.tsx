import { useMemo, useState, type KeyboardEvent } from "react";
import type { LabPoint, LabSeries } from "../api/types";
import { useApp } from "../app/state";
import { isDiscuss, longDate, plural, pointValue, shortDate } from "../lib/format";
import { flagLabel, historyCaution, matchLab, measured, reference, revisionLabel, varyingRanges } from "../lib/labs";
import { askHaven, COMPARE_READINGS, href } from "../lib/router";
import { useWidth } from "./Charts";
import { Icon } from "./Icon";
import { LabReport } from "./LabReport";
import { Button } from "./ui";

const MAX = 8;
type Item = { series: LabSeries; point: LabPoint };
const title = (p: LabPoint) => longDate(p.date) || "日期未知";
const name = ({ series: s, point: p }: Item) => `${s.title}, ${measured(p, s.unit)}, ${title(p)}`;
const range = ({ series: s, point: p }: Item) => {
  const ref = reference(p, s.unit);
  return ref ? (p.range_source === "guide" ? "通用指南" : "记录范围") + ref : "无可用范围";
};

/** One slot per observed date, never interpolated. Repeated results keep
 * their record IDs and can be chosen separately, even if the values match. */
function timeline(list: LabSeries[]) {
  const byId = new Map<string, Item>();
  const rows = list.map(series => {
    const days = new Map<string, Item[]>();
    for (const point of series.points) {
      const item = { series, point };
      if (point.record_id) byId.set(point.record_id, item);
      if (!days.has(point.date)) days.set(point.date, []);
      days.get(point.date)!.push(item);
    }
    return { series, days, flagged: series.points.some(p => isDiscuss(p.flag)),
      caution: historyCaution(series.points) || (varyingRanges(series.points) ? "参考范围各不相同。" : null) };
  });
  rows.sort((a, b) => Number(b.flagged) - Number(a.flagged) || a.series.title.localeCompare(b.series.title));
  return { rows, byId };
}

// Let people move across one test or down a date without tabbing through
// the entire table. Keep repeated readings reachable and skip empty cells.
function move(event: KeyboardEvent<HTMLTableElement>) {
  const { key, target } = event;
  if (event.metaKey || event.ctrlKey || event.altKey ||
      !(target instanceof HTMLButtonElement) || !target.classList.contains("matrix-value")) return;
  const cell = target.closest("td");
  const row = target.closest("tr");
  if (!cell || !row || !["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(key)) return;
  event.preventDefault();
  const buttons = (el: Element) => Array.from(el.querySelectorAll<HTMLButtonElement>(".matrix-value")).filter(b => !b.disabled);
  const horizontal = key !== "ArrowUp" && key !== "ArrowDown";
  const column = Array.from(row.children).indexOf(cell);
  const path = horizontal ? buttons(row) : Array.from(event.currentTarget.querySelectorAll("tbody tr"))
    .flatMap(other => buttons(other.children[column]!));
  const index = path.indexOf(target);
  const next = key === "Home" ? 0 : key === "End" ? path.length - 1 :
    index + (key === "ArrowLeft" || key === "ArrowUp" ? -1 : 1);
  path[next]?.focus();
}

function Value({ item, chosen, full, toggle }: { item: Item; chosen: boolean; full: boolean; toggle: () => void }) {
  const { series, point: p } = item;
  const flagged = isDiscuss(p.flag);
  const words = p.note || (p.flag === "normal" && p.value == null ? "标记为正常" : flagLabel(p.flag));
  const label = [name(item), words, revisionLabel(p.revision), range(item), p.provider].filter(Boolean).join(" · ");
  const different = p.value == null && p.original_unit && p.original_unit !== series.unit;
  return <button type="button"
    className={`matrix-value${p.flag?.startsWith("critical") ? " critical" : flagged ? " flagged" : ""}`}
    title={label} aria-pressed={chosen}
    disabled={!p.record_id || (full && !chosen)} onClick={toggle}>
    <span className="sr-only">{series.title}, {title(p)}, </span>
    <strong className="num">{different ? measured(p, series.unit) : pointValue(p, series.unit)}</strong>
    {flagged && <span>{flagLabel(p.flag)}</span>}
    {p.revision && <span>{revisionLabel(p.revision)}</span>}
    <span className="sr-only"> {[
      !different && p.value !== null && series.unit, !flagged && words, range(item), p.provider,
    ].filter(Boolean).join(", ")}</span>
    {chosen && <Icon name="check" size={13} strokeWidth={2.5} />}
  </button>;
}

function Selection({ items, memberId, remove, clear }: {
  items: Item[]; memberId: string; remove: (id: string) => void; clear: () => void;
}) {
  const { openPanel, status } = useApp();
  const [report, setReport] = useState(false);
  const [question, setQuestion] = useState("");
  const ids = items.map(i => i.point.record_id!);
  return <section className="matrix-chosen" aria-label="已选读数" tabIndex={-1}>
    <div className="matrix-chosen-head">
      <h2>已选择 {plural(items.length, "reading")}</h2>
      <button type="button" className="trend-link" onClick={clear}>清除选择</button>
      {ids.length > 1 && <Button size="sm" icon="health" onClick={() => askHaven(memberId, COMPARE_READINGS, ids)}>
        比较读数
      </Button>}
      <Button icon="print" size="sm" onClick={() => setReport(true)}>准备报告</Button>
    </div>
    {status.ready && <form onSubmit={e => {
      e.preventDefault();
      askHaven(memberId, question.trim() || "这些结果有什么变化？请解释每一项检查，并告诉我下次就诊时该问些什么。", ids);
    }}>
      <input aria-label="关于所选结果的问题" value={question} onChange={e => setQuestion(e.target.value)}
        placeholder="这些读数合在一起是什么意思？" />
      <Button type="submit" variant="primary" icon="ask">问 MEDIKA</Button>
    </form>}
    <ul>{items.map(item => {
      const { series: s, point: p } = item;
      return <li key={p.record_id}>
        <button type="button" className="matrix-record" title="打开来源"
          onClick={() => openPanel({ kind: "record", id: p.record_id!, label: s.title })}>
          <Icon name="document" size={18} />
          <span><strong>{s.title}</strong><span>{[title(p), revisionLabel(p.revision), p.provider].filter(Boolean).join(" · ")}</span></span>
          <span><strong className="num">{measured(p, s.unit)}</strong><span>{range(item)}</span></span>
          <Icon name="chevronRight" size={16} />
        </button>
        <button type="button" className="matrix-remove" aria-label={`移除 ${name(item)}`} onClick={() => remove(p.record_id!)}>
          <Icon name="close" size={16} />
        </button>
      </li>;
    })}</ul>
    {report && <LabReport memberId={memberId} ids={ids} currentIds={ids} close={() => setReport(false)} />}
  </section>;
}

export function LabHistory({ list, memberId }: { list: LabSeries[]; memberId: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [search, setSearch] = useState("");
  const [flagged, setFlagged] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [offset, setOffset] = useState(0);
  const { rows, byId } = useMemo(() => timeline(list), [list]);
  const selected = picked.flatMap(id => byId.has(id) ? [byId.get(id)!] : []);
  const shown = useMemo(() => rows.filter(row => (!flagged || row.flagged) && matchLab(row.series, search)), [rows, search, flagged]);
  const dates = useMemo(() => Array.from(new Set(shown.flatMap(row => Array.from(row.days.keys())))).sort().reverse(), [shown]);
  const capacity = Math.min(8, Math.max(1, Math.floor((width - (width < 530 ? 124 : 185)) / (width < 600 ? 92 : 102))));
  const maxOffset = Math.max(0, dates.length - capacity);
  const anchor = Math.min(offset, dates.length - 1);
  const skip = Math.min(offset, maxOffset);
  const columns = dates.slice(skip, skip + capacity).reverse();
  const allIds = selected.map(i => i.point.record_id!);
  const remove = (id: string) => setPicked(allIds.filter(v => v !== id));
  const count = allIds.length;
  const all = count === MAX;
  const jump = () => {
    const target = ref.current?.querySelector<HTMLElement>(".matrix-chosen");
    target?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "start" });
  };
  return <div className="lab-matrix" ref={ref}>
    <div className="matrix-tools">
      <label className="matrix-search">
        <Icon name="search" size={17} />
        <input type="search" aria-label="查找检测项目" placeholder="查找检测项目" value={search}
          onChange={e => { setSearch(e.target.value); setOffset(0); }} />
      </label>
      <button type="button" className="matrix-filter" aria-pressed={flagged}
        onClick={() => { setFlagged(!flagged); setOffset(0); }}>
        <span aria-hidden="true" />曾被标记
      </button>
      {dates.length > capacity && <div className="matrix-dates">
        <button type="button" aria-label="更早日期" disabled={skip === maxOffset}
          onClick={() => setOffset(Math.min(maxOffset, skip + capacity))}><Icon name="chevronLeft" size={18} /></button>
        <select aria-label="跳转到日期" value={dates[anchor]} onChange={e => setOffset(Number(e.target.selectedIndex))}>
          {dates.map((d, i) => <option value={d} key={d}>{i === 0 && d ? "最近日期" : longDate(d) || "日期未知"}</option>)}
        </select>
        <button type="button" aria-label="更晚日期" disabled={!skip}
          onClick={() => setOffset(Math.max(0, skip - capacity))}><Icon name="chevronRight" size={18} /></button>
      </div>}
    </div>
    <div className="matrix-top">
      <span>最多选择八个读数。使用日期按钮选择列。</span>
      <span aria-live="polite">{count > 0 &&
        <button className="trend-link" type="button" onClick={jump}>
          Review {count} selected <Icon name="chevronDown" size={15} />
        </button>}
      </span>
    </div>
    {shown.length ? <div className="matrix-scroll" tabIndex={0} role="region" aria-label="按检验日期排列的结果">
      <table onKeyDown={move}>
        <caption className="sr-only">选择要比较的读数。使用方向键在读数之间移动。</caption>
        <colgroup><col className="matrix-title" />{columns.map(d => <col key={d} />)}</colgroup>
        <thead><tr>
          <th scope="col">{plural(shown.length, "test")}<span>{plural(dates.filter(Boolean).length, "date")}</span></th>
          {columns.map(d => {
            const column = shown.flatMap(row => row.days.get(d) ?? []).flatMap(i => i.point.record_id ? [i.point.record_id] : []);
            const complete = column.every(id => allIds.includes(id));
            const merged = [...new Set([...allIds, ...column])];
            const label = longDate(d) || "日期未知";
            const day = shortDate(d).split(",")[0] || "";
            const year = d.slice(0, 4) || "";
            const text = d ? <>{day} <span>{year}</span></> : <span>日期未知</span>;
            return <th key={d} scope="col">
              {d && column.length > 0 && column.length <= MAX ?
                <button type="button" aria-pressed={complete}
                  title={`${complete ? "移除" : "选择"}${label}的${plural(column.length, "reading")}`}
                  disabled={!complete && merged.length > MAX}
                  onClick={() => setPicked(complete ? allIds.filter(id => !column.includes(id)) : merged)}>
                  {text}<span className="sr-only">，所有可见读数</span>
                </button> : text}
            </th>;
          })}
        </tr></thead>
        <tbody>{shown.map(({ series: s, days, caution }) =>
          <tr key={s.key}>
            <th scope="row">
              <a href={href(`/health/${encodeURIComponent(s.key)}`, { member: memberId, from: "history" })}>{s.title}</a>
              {s.unit && <span>{s.display_unit || s.unit}</span>}
              {caution && <small>{caution}</small>}
            </th>
            {columns.map(d => <td key={d}>
              {days.get(d)?.map((item, i) => {
                const id = item.point.record_id;
                return <Value key={id || i} item={item} chosen={!!id && allIds.includes(id)} full={all}
                  toggle={() => id && (allIds.includes(id) ? remove(id) : setPicked([...allIds, id]))} />;
              }) ?? <span className="matrix-gap"><span className="sr-only">无结果</span><span aria-hidden="true">—</span></span>}
            </td>)}
          </tr>)}</tbody>
      </table>
    </div> : <div className="matrix-empty">没有匹配的检验。请尝试其他名称或筛选条件。</div>}
    <div className="matrix-legend">
      <p>每项读数都有各自的范围。破折号表示未记录结果。不同实验室的检验可能采用不同方法。</p>
      {all && <span>8 selected · Limit reached</span>}
    </div>
    {selected.length > 0 && <Selection memberId={memberId} items={selected} clear={() => setPicked([])} remove={remove} />}
  </div>;
}
