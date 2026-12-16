// 老人照护：把长辈的在用药物、过敏史、需留意的结果和最近就诊放在一起，
// 方便子女陪同就诊前快速了解全貌。不做用药相互作用判断，只呈现已有记录。

import { Icon } from "../../components/Icon";
import { recordValue, zhShortDate } from "../../lib/format";
import type { HealthRecord, Member } from "../../api/types";
import { elderMembers, needsAttention, ofKind, recordName } from "./data";
import { Disclaimer, ScenarioShell, Section } from "./Shell";

export function Elder({ initialMemberId }: { initialMemberId?: string | null }) {
  return (
    <ScenarioShell
      title="老人照护"
      icon="shield"
      intro="长辈的用药、过敏史和需要留意的结果集中在一页。陪诊或代问医生前，先看一眼这里。"
      memberFilter={(m) => elderMembers([m]).length > 0}
      initialMemberId={initialMemberId}
      emptyHint="当有 60 岁及以上的家人并记录健康信息后，这个场景会自动出现。"
    >
      {({ records, member }: { records: HealthRecord[]; member: Member }) => {
        const meds = ofKind(records, member.id, "medication").filter((m) => m.status !== "stopped");
        const allergies = ofKind(records, member.id, "allergy");
        const flags = needsAttention(records, member.id);
        const visits = ofKind(records, member.id, "encounter");
        const conditions = ofKind(records, member.id, "condition").filter((c) => c.status === "active");

        return (
          <>
            <div className="scn-notice">
              <Icon name="info" size={18} />
              <span>多种药物同时使用时，增减或替换都请先咨询医生或药师，不要自行停药。</span>
            </div>

            <Section title="在用药物" note={`${meds.length} 种`}>
              {meds.length ? (
                <ul className="scn-list">
                  {meds.map((m) => (
                    <li key={m.id} className="scn-row">
                      <Icon name="medicines" size={16} />
                      <span className="scn-row-main"><strong>{recordName(m)}</strong>
                        {m.summary ? <span className="soft small scn-row-sub">{m.summary}</span> : null}
                      </span>
                      {m.occurred_at ? <span className="soft small">{zhShortDate(m.occurred_at)} 起</span> : null}
                    </li>
                  ))}
                </ul>
              ) : <p className="soft small">还没有用药记录。</p>}
            </Section>

            <Section title="过敏史" note={`${allergies.length} 项`}>
              {allergies.length ? (
                <ul className="scn-list">
                  {allergies.map((a) => (
                    <li key={a.id} className="scn-row is-alert">
                      <Icon name="allergy" size={16} />
                      <span className="scn-row-main"><strong>{recordName(a)}</strong>
                        {a.summary ? <span className="soft small scn-row-sub">{a.summary}</span> : null}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : <p className="soft small">还没有过敏记录。就诊时仍请主动告知医生既往过敏情况。</p>}
            </Section>

            <Section title="长期病症" note={`${conditions.length} 项`}>
              {conditions.length ? (
                <ul className="scn-list">
                  {conditions.map((c) => (
                    <li key={c.id} className="scn-row">
                      <Icon name="condition" size={16} />
                      <span className="scn-row-main"><strong>{recordName(c)}</strong>
                        {c.summary ? <span className="soft small scn-row-sub">{c.summary}</span> : null}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : <p className="soft small">暂无记录。</p>}
            </Section>

            <Section title="需要留意的结果" note={`${flags.length} 条`}>
              {flags.length ? (
                <ul className="scn-list">
                  {flags.slice(0, 8).map((r) => (
                    <li key={r.id} className="scn-row is-flag">
                      <Icon name="info" size={16} />
                      <span className="scn-row-main"><strong>{recordName(r)}</strong>
                        <span className="soft small scn-row-sub">{recordValue(r)} · {zhShortDate(r.occurred_at)}</span>
                      </span>
                    </li>
                  ))}
                </ul>
              ) : <p className="soft small">暂时没有超出通常范围的结果。仍请按医嘱定期复查。</p>}
            </Section>

            {visits.length ? (
              <Section title="最近的就诊" note={`共 ${visits.length} 次`}>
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
