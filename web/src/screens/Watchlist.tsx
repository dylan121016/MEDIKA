// 复查关注清单：汇总全家人所有"需留意"的化验/测量结果，按成员分组。
// 体检或复查前，一眼看清哪些指标上次不在通常范围，带着问题去就诊。

import { useMemo } from "react";
import { api } from "../api/client";
import type { Flag, HealthRecord } from "../api/types";
import { useApp } from "../app/state";
import { Avatar } from "../components/Avatar";
import { Icon } from "../components/Icon";
import { Button, EmptyState, ErrorNote, Loading, PageHeader } from "../components/ui";
import { KIND_WORDS, firstName, isDiscuss, recordValue, zhShortDate } from "../lib/format";
import { errorWords, useResource } from "../lib/hooks";
import { navigate } from "../lib/router";

function flagText(flag: Flag | null | undefined): string {
  switch (flag) {
    case "critical_high":
    case "critical_low":
      return "明显超出通常范围";
    case "high":
      return "高于通常范围";
    case "low":
      return "低于通常范围";
    case "abnormal":
      return "与通常不同";
    default:
      return "需留意";
  }
}

function WarningRow({ record }: { record: HealthRecord }) {
  const { openPanel } = useApp();
  return (
    <li className="wl-item">
      <button type="button" className="wl-item-btn" onClick={() => openPanel({ kind: "record", id: record.id, label: record.title })}>
        <span className="wl-item-main">
          <strong>{record.display_name || record.title}</strong>
          <span className="wl-item-value">{recordValue(record)}</span>
        </span>
        <span className="wl-item-meta soft small">
          <span className="wl-flag">{flagText(record.flag)}</span>
          <span>·</span>
          <span>{KIND_WORDS[record.kind].one}</span>
          {record.occurred_at ? <><span>·</span><span>{zhShortDate(record.occurred_at)}</span></> : null}
        </span>
        {record.summary ? <span className="wl-item-summary soft small">{record.summary}</span> : null}
      </button>
    </li>
  );
}

export function Watchlist() {
  const { memberById } = useApp();
  const res = useResource<HealthRecord[]>((signal) =>
    api.records({ limit: 500 }, signal).then((page) => page.items), []);

  // 只保留需要留意的记录，按成员分组，每组内按日期倒序。
  const byMember = useMemo(() => {
    const flagged = (res.data ?? []).filter((r) => isDiscuss(r.flag));
    flagged.sort((a, b) => (b.occurred_at ?? b.created_at).localeCompare(a.occurred_at ?? a.created_at));
    const map = new Map<string, HealthRecord[]>();
    for (const r of flagged) {
      const list = map.get(r.member_id) ?? [];
      list.push(r);
      map.set(r.member_id, list);
    }
    return [...map.entries()].map(([id, items]) => ({ member: memberById(id), items }));
  }, [res.data, memberById]);

  const count = byMember.reduce((n, g) => n + g.items.length, 0);

  return (
    <div className="page watchlist-page">
      <PageHeader
        title="复查关注"
        actions={<Button variant="primary" icon="plus" onClick={() => navigate("/add")}>添加记录</Button>}
      >
        全家人需要留意的化验与测量结果集中在这里。复查前看一眼，带着具体问题去问医生。
      </PageHeader>

      {res.loading && !res.data ? (
        <Loading>正在整理需要留意的记录…</Loading>
      ) : res.error ? (
        <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />
      ) : count === 0 ? (
        <EmptyState icon="shield" title="暂时没有需要留意的记录">
          <p>当化验或测量结果超出通常范围时，会自动出现在这里。没有内容不等于一切正常，仍请按医嘱复查。</p>
        </EmptyState>
      ) : (
        <>
          <p className="wl-count soft small">共 {count} 条需要留意的结果，涉及 {byMember.length} 位家人</p>
          <div className="wl-groups">
            {byMember.map((g) => (
              <section key={g.member?.id ?? "unknown"} className="wl-group">
                <h2 className="wl-group-head">
                  {g.member ? <Avatar member={g.member} size={26} /> : <Icon name="person" size={20} />}
                  <span>{g.member ? (g.member.relation?.toLowerCase() === "me" ? "我" : firstName(g.member.name)) : "未指定成员"}</span>
                  <span className="wl-group-count soft small">{g.items.length} 条</span>
                </h2>
                <ul className="wl-list">
                  {g.items.map((r) => <WarningRow key={r.id} record={r} />)}
                </ul>
              </section>
            ))}
          </div>
          <p className="wl-disclaimer soft small">
            "需留意"来自原报告上的标记，只表示与通常范围不同，不代表诊断，也不说明严重程度。请核对原始报告并与医生讨论；急症请拨打 120。
          </p>
        </>
      )}
    </div>
  );
}
