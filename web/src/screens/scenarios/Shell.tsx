// 健康场景的共用外壳：加载全家记录、选择成员、统一的加载/错误/空状态。
// 四个场景只需提供内容渲染函数，专注于各自的视图。

import { useState, type ReactNode } from "react";
import { api } from "../../api/client";
import type { HealthRecord, Member } from "../../api/types";
import { useApp } from "../../app/state";
import { Avatar } from "../../components/Avatar";
import { Icon, type IconName } from "../../components/Icon";
import { Button, EmptyState, ErrorNote, Loading, PageHeader } from "../../components/ui";
import { firstName } from "../../lib/format";
import { errorWords, useResource } from "../../lib/hooks";
import { navigate } from "../../lib/router";

export type MemberFilter = (m: Member, records: HealthRecord[]) => boolean;

export function ScenarioShell({
  title,
  intro,
  icon,
  memberFilter,
  initialMemberId,
  emptyHint,
  children,
}: {
  title: string;
  intro: string;
  icon: IconName;
  /** 该场景适用的成员；不传则所有成员。 */
  memberFilter?: MemberFilter;
  /** 从路由带来的成员 id。 */
  initialMemberId?: string | null;
  emptyHint: string;
  children: (args: {
    records: HealthRecord[];
    allRecords: HealthRecord[];
    member: Member;
    members: Member[];
  }) => ReactNode;
}) {
  const { members } = useApp();
  const [pickedId, setPickedId] = useState<string | null>(initialMemberId ?? null);
  const res = useResource<HealthRecord[]>((signal) =>
    api.records({ limit: 500 }, signal).then((page) => page.items), []);

  const allRecords = res.data ?? [];
  const applicable = memberFilter ? members.filter((m) => memberFilter(m, allRecords)) : members;
  const chosen = applicable.find((m) => m.id === pickedId) ?? applicable[0] ?? null;

  let body: ReactNode;
  if (res.loading && !res.data) {
    body = <Loading>正在整理健康数据…</Loading>;
  } else if (res.error) {
    body = <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />;
  } else if (applicable.length === 0) {
    body = (
      <EmptyState icon={icon} title="这个场景暂时没有适用的人">
        <p>{emptyHint}</p>
        <Button onClick={() => navigate("/family")}>去添加家庭成员</Button>
      </EmptyState>
    );
  } else if (chosen) {
    const mine = allRecords.filter((r) => r.member_id === chosen.id);
    body = (
      <>
        <div className="scn-who" role="group" aria-label="选择家人">
          {applicable.map((m) => (
            <button
              key={m.id}
              type="button"
              className={`scn-chip${m.id === chosen.id ? " on" : ""}`}
              onClick={() => setPickedId(m.id)}
              aria-pressed={m.id === chosen.id}
            >
              <Avatar member={m} size={20} />
              {m.relation?.toLowerCase() === "me" ? "我" : firstName(m.name)}
            </button>
          ))}
        </div>
        {children({ records: mine, allRecords, member: chosen, members })}
      </>
    );
  } else {
    body = <EmptyState icon={icon} title="暂时没有数据" />;
  }

  return (
    <div className="page scenario-page">
      <PageHeader
        title={title}
        back={{ href: "#/scenarios", label: "健康场景" }}
        actions={<Button variant="primary" icon="plus" onClick={() => navigate("/add", chosen ? { member: chosen.id } : {})}>添加记录</Button>}
      >
        {intro}
      </PageHeader>
      {body}
    </div>
  );
}

/** 场景里的小节标题。 */
export function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="scn-section">
      <div className="scn-section-head">
        <h2>{title}</h2>
        {note ? <span className="soft small">{note}</span> : null}
      </div>
      {children}
    </section>
  );
}

/** 底部统一免责声明。 */
export function Disclaimer({ text }: { text?: string }) {
  return (
    <p className="scn-disclaimer soft small">
      {text ?? "这里的内容按你已有的记录整理，仅供就诊前参考，不构成诊断或治疗建议。急症请拨打 120。"}
    </p>
  );
}

export function MiniIcon({ name }: { name: IconName }) {
  return <Icon name={name} size={16} />;
}
