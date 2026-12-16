// 体检解读：把化验结果按年份归档，挑出有多次记录的指标做逐年对比，
// 归纳需要留意的项。只对比已有数据，不给出诊断或分级。

import { Sparkline } from "../../components/Charts";
import { Icon } from "../../components/Icon";
import { recordValue, zhShortDate } from "../../lib/format";
import type { HealthRecord } from "../../api/types";
import {
  inRange, labMembers, latestByTitle, needsAttention,
  recordName, seriesFor, trendWord, zhName,
} from "./data";
import { Disclaimer, ScenarioShell, Section } from "./Shell";

interface YearBucket { year: string; items: HealthRecord[] }

function byYear(records: HealthRecord[], memberId: string): YearBucket[] {
  const labs = records
    .filter((r) => r.member_id === memberId && r.kind === "lab" && r.occurred_at)
    .sort((a, b) => b.occurred_at!.localeCompare(a.occurred_at!));
  const map = new Map<string, HealthRecord[]>();
  for (const r of labs) {
    const y = r.occurred_at!.slice(0, 4);
    const list = map.get(y) ?? [];
    list.push(r);
    map.set(y, list);
  }
  return [...map.entries()].map(([year, items]) => ({ year, items }));
}

/** 有 2 次以上数值记录的指标，按最新一次日期倒序。 */
function repeatedTitles(records: HealthRecord[], memberId: string): string[] {
  const counts = new Map<string, number>();
  for (const r of records) {
    if (r.member_id !== memberId || r.kind !== "lab" || r.value_num == null) continue;
    const t = r.display_name || r.title;
    counts.set(t, (counts.get(t) ?? 0) + 1);
  }
  return [...counts.entries()].filter(([, n]) => n >= 2).sort((a, b) => b[1] - a[1]).map(([t]) => t);
}

export function Checkup({ initialMemberId }: { initialMemberId?: string | null }) {
  return (
    <ScenarioShell
      title="体检解读"
      icon="flask"
      intro="按年份回看化验结果，对比多次检查的变化。数值和趋势都来自你已有的报告。"
      memberFilter={(m, all) => labMembers([m], all).length > 0}
      initialMemberId={initialMemberId}
      emptyHint="导入化验报告或添加化验记录后，这里会按年份归档并对比变化。"
    >
      {({ records, member }) => {
        const years = byYear(records, member.id);
        const titles = repeatedTitles(records, member.id);
        const flags = needsAttention(records, member.id);
        const latestFlags = flags.filter((r) => r.kind === "lab");

        return (
          <>
            <div className="scn-year-strip">
              {years.map((b) => (
                <div key={b.year} className="scn-year-chip">
                  <strong>{b.year} 年</strong>
                  <span className="soft small">{b.items.length} 项化验</span>
                </div>
              ))}
            </div>

            {titles.length ? (
              <Section title="逐年对比" note="只在有多次记录时显示">
                <div className="scn-compare">
                  {titles.map((t) => {
                    const pts = seriesFor(records, t);
                    const latest = latestByTitle(records, t);
                    const ok = latest ? inRange(latest) : null;
                    return (
                      <div className="scn-compare-row" key={t}>
                        <div className="scn-compare-name">
                          <strong>{zhName(t)}</strong>
                          <span className={`scn-tag ${ok === false ? "bad" : ok === true ? "good" : ""}`}>
                            {ok === false ? "需留意" : ok === true ? "范围内" : "无参考范围"}
                          </span>
                        </div>
                        <Sparkline points={pts} low={latest?.ref_low} high={latest?.ref_high} width={120} height={32} />
                        <span className="scn-compare-val">{latest ? recordValue(latest) : "—"}</span>
                        <span className="scn-compare-trend soft small">{trendWord(pts)}</span>
                      </div>
                    );
                  })}
                </div>
              </Section>
            ) : null}

            <Section title="按年份归档" note={`${years.length} 个年份`}>
              {years.map((b) => (
                <details className="scn-year" key={b.year} open={b === years[0]}>
                  <summary><strong>{b.year} 年</strong><span className="soft small"> · {b.items.length} 项</span></summary>
                  <ul className="scn-list">
                    {b.items.map((r) => (
                      <li key={r.id} className={`scn-row${r.flag && r.flag !== "normal" ? " is-flag" : ""}`}>
                        <Icon name="flask" size={15} />
                        <span className="scn-row-main"><strong>{recordName(r)}</strong>
                          {r.summary ? <span className="soft small scn-row-sub">{r.summary}</span> : null}
                        </span>
                        <span className="scn-row-val">{recordValue(r)}</span>
                        <span className="soft small">{zhShortDate(r.occurred_at)}</span>
                      </li>
                    ))}
                  </ul>
                </details>
              ))}
            </Section>

            {latestFlags.length ? (
              <Section title="需要留意的化验" note={`${latestFlags.length} 条`}>
                <ul className="scn-list">
                  {latestFlags.slice(0, 8).map((r) => (
                    <li key={r.id} className="scn-row is-flag">
                      <Icon name="info" size={16} />
                      <span className="scn-row-main"><strong>{recordName(r)}</strong>
                        <span className="soft small scn-row-sub">{recordValue(r)} · {zhShortDate(r.occurred_at)}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              </Section>
            ) : null}

            <Disclaimer text="对比只展示你已记录的结果，参考范围以原报告为准。不同医院的方法与单位可能不同，跨院数值请让医生解读。" />
          </>
        );
      }}
    </ScenarioShell>
  );
}
