// 家庭时间轴：把全家人的记录按时间汇成一条线，可按成员与类型筛选，
// 突出需要留意的异常结果。原项目只有"单个成员"的记录列表，没有全家视角。

import { useMemo, useState } from "react";
import { api } from "../api/client";
import type { HealthRecord, Member, RecordKind } from "../api/types";
import { useApp } from "../app/state";
import { Avatar } from "../components/Avatar";
import { Icon, type IconName } from "../components/Icon";
import { Button, EmptyState, ErrorNote, Loading, PageHeader, Segmented } from "../components/ui";
import {
  KIND_WORDS, firstName, isDiscuss, recordValue, zhShortDate,
} from "../lib/format";
import { errorWords, useResource } from "../lib/hooks";
import { navigate, type Route } from "../lib/router";

// 时间轴上关注的类别。把 12 种记录类型归并成家人真正会筛选的几类。
type Bucket = "all" | "lab" | "vital" | "visit" | "medicine" | "note";

const BUCKETS: { key: Bucket; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "lab", label: "化验" },
  { key: "vital", label: "日常测量" },
  { key: "visit", label: "就诊" },
  { key: "medicine", label: "用药" },
  { key: "note", label: "症状与记录" },
];

const KINDS: Record<Exclude<Bucket, "all">, RecordKind[]> = {
  lab: ["lab"],
  vital: ["vital"],
  visit: ["encounter", "procedure", "imaging"],
  medicine: ["medication", "immunization", "allergy"],
  note: ["note", "symptom", "condition", "document"],
};

const KIND_ICON: Record<RecordKind, IconName> = {
  lab: "flask",
  vital: "health",
  medication: "medicines",
  condition: "condition",
  allergy: "allergy",
  immunization: "syringe",
  procedure: "stethoscope",
  encounter: "visits",
  document: "document",
  imaging: "scan",
  note: "note",
  symptom: "note",
};

function monthOf(r: HealthRecord): string {
  const d = r.occurred_at ?? r.created_at;
  return d ? d.slice(0, 7) : "";
}

function chineseMonth(month: string): string {
  const [y, m] = month.split("-").map(Number);
  if (!y || !m) return month;
  return `${y} 年 ${m} 月`;
}

function TimelineEntry({ record, member }: { record: HealthRecord; member?: Member }) {
  const { openPanel } = useApp();
  const value = recordValue(record);
  const flagged = isDiscuss(record.flag);
  return (
    <li className={`tlx-entry${flagged ? " is-flagged" : ""}`}>
      <span className="tlx-dot" aria-hidden="true"><Icon name={KIND_ICON[record.kind]} size={14} /></span>
      <button
        type="button"
        className="tlx-entry-main"
        onClick={() => openPanel({ kind: "record", id: record.id, label: record.title })}
      >
        <span className="tlx-entry-head">
          <strong>{record.display_name || record.title}</strong>
          {flagged ? <span className="tlx-flag" title="超出通常范围">需留意</span> : null}
        </span>
        <span className="tlx-entry-meta soft small">
          {member ? <>{firstName(member.name)} · </> : null}
          {KIND_WORDS[record.kind].one}
          {record.occurred_at ? ` · ${zhShortDate(record.occurred_at)}` : ""}
        </span>
        {value ? <span className="tlx-entry-value">{value}</span> : null}
        {record.summary ? <span className="tlx-entry-summary soft small">{record.summary}</span> : null}
      </button>
    </li>
  );
}

export function Timeline({ route }: { route: Route }) {
  const { members, memberById } = useApp();
  const [memberId, setMemberId] = useState<string | null>(route.query.get("member") ?? null);
  const [bucket, setBucket] = useState<Bucket>("all");

  // 一次取全家的记录（最多 500 条），在前端按成员与类别筛选、按月分组。
  const res = useResource<HealthRecord[]>((signal) =>
    api.records({ limit: 500 }, signal).then((page) => page.items), []);

  const groups = useMemo(() => {
    const kinds = bucket === "all" ? null : KINDS[bucket];
    const rows = (res.data ?? []).filter((r) => {
      if (memberId && r.member_id !== memberId) return false;
      if (kinds && !kinds.includes(r.kind)) return false;
      return true;
    });
    rows.sort((a, b) => (b.occurred_at ?? b.created_at).localeCompare(a.occurred_at ?? a.created_at));
    const out: { month: string; items: HealthRecord[] }[] = [];
    for (const r of rows) {
      const m = monthOf(r);
      const last = out[out.length - 1];
      if (last && last.month === m) last.items.push(r);
      else out.push({ month: m, items: [r] });
    }
    return out;
  }, [res.data, memberId, bucket]);

  const total = groups.reduce((n, g) => n + g.items.length, 0);

  return (
    <div className="page timeline-page">
      <PageHeader
        title="家庭时间轴"
        actions={
          <Button variant="primary" icon="plus" onClick={() => navigate("/add", memberId ? { member: memberId } : {})}>
            添加记录
          </Button>
        }
      >
        把全家人的就诊、化验、用药和测量按时间排在一起。点开任意一条可查看原文与来源。
      </PageHeader>

      <div className="tlx-filters">
        <div className="tlx-who">
          <button
            type="button"
            className={`tlx-chip${memberId === null ? " on" : ""}`}
            onClick={() => setMemberId(null)}
          >
            全家人
          </button>
          {members.map((m) => (
            <button
              key={m.id}
              type="button"
              className={`tlx-chip${memberId === m.id ? " on" : ""}`}
              onClick={() => setMemberId(m.id)}
            >
              <Avatar member={m} size={18} />
              {m.relation?.toLowerCase() === "me" ? "我" : firstName(m.name)}
            </button>
          ))}
        </div>
        <Segmented
          options={BUCKETS.map((b) => ({ value: b.key, label: b.label }))}
          value={bucket}
          onChange={(v) => setBucket(v)}
          label="记录类型"
          size="sm"
        />
      </div>

      {res.loading && !res.data ? (
        <Loading>正在整理全家人的记录…</Loading>
      ) : res.error ? (
        <ErrorNote message={errorWords(res.error)} onRetry={res.reload} />
      ) : total === 0 ? (
        <EmptyState icon="records" title="这里还没有记录">
          <p>导入检查单或添加一条记录后，全家的健康事件会按时间出现在这里。</p>
          <Button variant="primary" icon="plus" onClick={() => navigate("/add")}>添加记录</Button>
        </EmptyState>
      ) : (
        <>
          <p className="tlx-count soft small">共 {total} 条记录</p>
          <div className="tlx-stream">
            {groups.map((g) => (
              <section key={g.month} className="tlx-month">
                <h2 className="tlx-month-title">{chineseMonth(g.month)}</h2>
                <ol className="tlx-list">
                  {g.items.map((r) => (
                    <TimelineEntry key={r.id} record={r} member={memberById(r.member_id)} />
                  ))}
                </ol>
              </section>
            ))}
          </div>
          <p className="tlx-disclaimer soft small">
            时间轴只按记录上的日期排序，"需留意"来自原报告里的标记，不代表诊断。请核对原始报告并与医生讨论。
          </p>
        </>
      )}
    </div>
  );
}
