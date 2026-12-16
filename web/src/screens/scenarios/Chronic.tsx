// 慢病随访：针对有慢性病诊断的家人，把长期关注的指标、达标情况、
// 在用药物和随访记录放到一页。原项目没有"按慢病组织"的视图。

import { Sparkline } from "../../components/Charts";
import { Icon } from "../../components/Icon";
import { recordValue, zhShortDate } from "../../lib/format";
import {
  chronicMembers, chronicOf, inRange, latestByTitle, needsAttention,
  ofKind, recordName, seriesFor, trendWord, zhName,
} from "./data";
import { Disclaimer, ScenarioShell, Section } from "./Shell";
import type { HealthRecord, LabPoint, Member } from "../../api/types";

/** 每种慢病默认关注哪些指标；也作为指标分组的依据。 */
const WATCH: { [condition: string]: string[] } = {
  "Type 2 diabetes": ["Hemoglobin A1c", "Glucose, fasting", "eGFR", "Creatinine"],
  "High blood pressure": ["Blood pressure", "Resting heart rate", "LDL cholesterol"],
  "Iron deficiency anemia": ["Hemoglobin", "Ferritin"],
};
const DEFAULT_WATCH = ["Hemoglobin A1c", "Blood pressure", "Weight"];

function watchedTitles(conditions: HealthRecord[]): string[] {
  const set = new Set<string>();
  for (const c of conditions) {
    for (const t of WATCH[c.title] ?? []) set.add(t);
  }
  if (set.size === 0) for (const t of DEFAULT_WATCH) set.add(t);
  return [...set];
}

function MetricCard({ title, points, latest }: { title: string; points: LabPoint[]; latest?: HealthRecord }) {
  const ok = latest ? inRange(latest) : null;
  const tone = ok === false ? "bad" : ok === true ? "good" : "muted";
  return (
    <div className={`scn-metric is-${tone}`}>
      <div className="scn-metric-top">
        <span className="scn-metric-name">{title}</span>
        <Sparkline points={points} low={latest?.ref_low} high={latest?.ref_high} width={92} height={30} />
      </div>
      <div className="scn-metric-value">{latest ? recordValue(latest) : "—"}</div>
      <div className="scn-metric-foot soft small">
        {ok === false ? "超出通常范围" : ok === true ? "在通常范围内" : "无参考范围"}
        {points.length > 1 ? ` · ${trendWord(points)}` : ""}
        {latest?.occurred_at ? ` · ${zhShortDate(latest.occurred_at)}` : ""}
      </div>
    </div>
  );
}

export function Chronic({ initialMemberId }: { initialMemberId?: string | null }) {
  return (
    <ScenarioShell
      title="慢病随访"
      icon="heart"
      intro="有慢性病诊断的家人，长期关注的指标和用药集中在这里。数值变化只作提示，是否调整治疗请听医生的。"
      memberFilter={(m, all) => chronicMembers([m], all).length > 0}
      initialMemberId={initialMemberId}
      emptyHint="当有家人记录了高血压、糖尿病、贫血等长期病症后，这个场景会自动出现。"
    >
      {({ records, member }: { records: HealthRecord[]; member: Member }) => {
        const conditions = chronicOf(records, member.id);
        const titles = watchedTitles(conditions);
        const metrics = titles.map((t) => ({ title: t, points: seriesFor(records, t), latest: latestByTitle(records, t) }))
          .filter((m) => m.latest);
        const meds = ofKind(records, member.id, "medication");
        const visits = ofKind(records, member.id, "encounter");
        const flags = needsAttention(records, member.id);

        return (
          <>
            <Section title="长期病症" note={`${conditions.length} 项`}>
              <ul className="scn-list scn-conditions">
                {conditions.map((c) => (
                  <li key={c.id} className="scn-row">
                    <Icon name="condition" size={16} />
                    <span className="scn-row-main"><strong>{recordName(c)}</strong>
                      {c.summary ? <span className="soft small scn-row-sub">{c.summary}</span> : null}
                    </span>
                    {c.occurred_at ? <span className="soft small">{zhShortDate(c.occurred_at)}</span> : null}
                  </li>
                ))}
              </ul>
            </Section>

            {metrics.length ? (
              <Section title="重点指标" note="参考范围来自原报告">
                <div className="scn-metrics">
                  {metrics.map((m) => <MetricCard key={m.title} title={zhName(m.title)} points={m.points} latest={m.latest} />)}
                </div>
              </Section>
            ) : null}

            {meds.length ? (
              <Section title="在用药物" note={`${meds.length} 种`}>
                <ul className="scn-list">
                  {meds.filter((m) => m.status !== "stopped").map((m) => (
                    <li key={m.id} className="scn-row">
                      <Icon name="medicines" size={16} />
                      <span className="scn-row-main"><strong>{recordName(m)}</strong>
                        {m.summary ? <span className="soft small scn-row-sub">{m.summary}</span> : null}
                      </span>
                      {m.occurred_at ? <span className="soft small">{zhShortDate(m.occurred_at)} 起</span> : null}
                    </li>
                  ))}
                </ul>
              </Section>
            ) : null}

            {flags.length ? (
              <Section title="需要留意的结果" note={`${flags.length} 条`}>
                <ul className="scn-list">
                  {flags.slice(0, 6).map((r) => (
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

            {visits.length ? (
              <Section title="最近的随访" note={`共 ${visits.length} 次`}>
                <ul className="scn-list">
                  {visits.slice(0, 3).map((v) => (
                    <li key={v.id} className="scn-row">
                      <Icon name="visits" size={16} />
                      <span className="scn-row-main"><strong>{recordName(v)}</strong>
                        {v.summary ? <span className="soft small scn-row-sub">{v.summary}</span> : null}
                      </span>
                      {v.occurred_at ? <span className="soft small">{zhShortDate(v.occurred_at)}</span> : null}
                    </li>
                  ))}
                </ul>
              </Section>
            ) : null}

            <Disclaimer />
          </>
        );
      }}
    </ScenarioShell>
  );
}
