// 儿童成长：身高体重的变化曲线、疫苗接种记录、按年龄的照护提示。
// 生长曲线只用真实记录里的数据点，不虚构百分位或诊断。

import { TrendChart } from "../../components/Charts";
import { Icon } from "../../components/Icon";
import { ageParts, recordValue, zhShortDate } from "../../lib/format";
import type { HealthRecord, Member } from "../../api/types";
import { childMembers, ofKind, recordName, seriesFor } from "./data";
import { Disclaimer, ScenarioShell, Section } from "./Shell";

export function Growth({ initialMemberId }: { initialMemberId?: string | null }) {
  return (
    <ScenarioShell
      title="儿童成长"
      icon="people"
      intro="把孩子的身高、体重和疫苗记录放在一起看。曲线只画已有数据点，节点的快慢请结合儿保医生的意见。"
      memberFilter={(m) => childMembers([m]).length > 0}
      initialMemberId={initialMemberId}
      emptyHint="添加家庭成员时填写出生日期，未满 18 岁的成员会自动出现在这个场景。"
    >
      {({ records, member }: { records: HealthRecord[]; member: Member }) => {
        const heights = seriesFor(records, "Height");
        const weights = seriesFor(records, "Weight");
        const vaccines = ofKind(records, member.id, "immunization");
        const age = ageParts(member.birth_date);

        return (
          <>
            <div className="scn-hero">
              <div className="scn-hero-stat">
                <span className="soft small">年龄</span>
                <strong>{age ? (age.months >= 24 ? `${Math.floor(age.months / 12)} 岁${age.months % 12 ? ` ${age.months % 12} 个月` : ""}` : `${age.months} 个月`) : "—"}</strong>
              </div>
              <div className="scn-hero-stat">
                <span className="soft small">最近身高</span>
                <strong>{heights.length ? recordValue(records.find((r) => r.id === heights[heights.length - 1]!.record_id)!) : "—"}</strong>
              </div>
              <div className="scn-hero-stat">
                <span className="soft small">最近体重</span>
                <strong>{weights.length ? recordValue(records.find((r) => r.id === weights[weights.length - 1]!.record_id)!) : "—"}</strong>
              </div>
            </div>

            <p className="scn-note">{growthTip(age?.years)}</p>

            {heights.length > 1 ? (
              <Section title="身高变化" note={`${heights.length} 次记录`}>
                <TrendChart points={heights} unit="cm" title="身高" height={220} />
              </Section>
            ) : null}
            {weights.length > 1 ? (
              <Section title="体重变化" note={`${weights.length} 次记录`}>
                <TrendChart points={weights} unit="kg" title="体重" height={220} />
              </Section>
            ) : null}
            {heights.length < 2 && weights.length < 2 ? (
              <Section title="生长记录">
                <p className="soft small">记录几次身高和体重后，这里会画出变化曲线。目前数据点还太少。</p>
              </Section>
            ) : null}

            <Section title="疫苗接种" note={`${vaccines.length} 条记录`}>
              {vaccines.length ? (
                <ul className="scn-list">
                  {vaccines.map((v) => (
                    <li key={v.id} className="scn-row">
                      <Icon name="syringe" size={16} />
                      <span className="scn-row-main"><strong>{recordName(v)}</strong></span>
                      {v.occurred_at ? <span className="soft small">{zhShortDate(v.occurred_at)}</span> : null}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="soft small">还没有疫苗记录。接种信息请以当地预防接种门诊的证/卡为准。</p>
              )}
            </Section>

            <Disclaimer text="生长曲线仅显示你已记录的数值，不含标准百分位，不能用来判断发育是否正常。请儿保医生结合月龄和生长曲线图评估。" />
          </>
        );
      }}
    </ScenarioShell>
  );
}

function growthTip(age: number | undefined): string {
  if (age == null) return "记录出生日期后，这里会按年龄给出适合这个阶段的照护提示。";
  if (age < 1) return "这个阶段建议按月记录身高体重，并按当地免疫规划完成接种。";
  if (age < 3) return "这个阶段生长较快，建议定期记录身高体重，关注饮食和睡眠。";
  if (age < 6) return "这个阶段可以关注视力、口腔和日常活动，按幼儿园安排体检。";
  if (age < 12) return "学龄期建议每年记录身高增长，关注坐姿、视力和运动习惯。";
  return "青春期生长变化较快，建议按学校体检和医生建议定期记录。";
}
