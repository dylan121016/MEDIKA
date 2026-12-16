// Insights: a cross-record visual overview. It reuses the API and display conversion of
// the Health screen, but combines labs and daily measurements into one picture.

import { useMemo } from "react";
import { api } from "../api/client";
import type { Route } from "../lib/router";
import { navigate } from "../lib/router";
import { useApp } from "../app/state";
import { WhoSwitcher } from "../components/Avatar";
import { InsightDashboard, type VisualSeries } from "../components/InsightDashboard";
import { Button, EmptyState, ErrorNote, Loading, PageHeader } from "../components/ui";
import { firstName, isLockedNow, seriesForDisplay } from "../lib/format";
import { errorWords, useResource } from "../lib/hooks";
import { UnlockCard } from "./Family";

type Kind = "lab" | "vital";

function useMemberParam(route: Route): [string | null, (id: string | null) => void] {
  const { focusId, setFocusId } = useApp();
  const id = route.query.get("member") ?? focusId;
  return [
    id,
    (next) => {
      if (next) setFocusId(next);
      navigate("/insights", { member: next }, true);
    },
  ];
}

export function Insights({ route }: { route: Route }) {
  const { members, memberById, refreshMembers } = useApp();
  const [memberId, setMember] = useMemberParam(route);
  const member = memberById(memberId);
  const locked = isLockedNow(member);
  const name = member ? (member.relation?.toLowerCase() === "me" ? "你" : firstName(member.name)) : "";

  const load = async (kind: Kind, signal: AbortSignal): Promise<VisualSeries[]> => {
    if (!memberId || locked) return [];
    const list = await api.labs(memberId, kind, signal);
    return list.map(seriesForDisplay).map((s) => ({ ...s, viewKind: kind }));
  };
  const labs = useResource<VisualSeries[]>((s) => load("lab", s), [memberId, locked, member?.unlocked]);
  const vitals = useResource<VisualSeries[]>((s) => load("vital", s), [memberId, locked, member?.unlocked]);

  const series = useMemo<VisualSeries[]>(
    () => [...(labs.data ?? []), ...(vitals.data ?? [])],
    [labs.data, vitals.data],
  );
  const error = labs.error ?? vitals.error;
  const loading = !series.length && (labs.loading || vitals.loading);

  return (
    <div className="page">
      <PageHeader
        title="可视化总览"
        actions={<WhoSwitcher members={members} value={memberId} onChange={setMember} prefix="就诊人" />}
      >
        把检验结果和日常测量放在一起看，找出值得带去就诊的变化。
      </PageHeader>

      {!memberId ? (
        <EmptyState
          icon="family"
          title="先添加一位家庭成员"
          action={<Button onClick={() => navigate("/family")}>前往家庭成员</Button>}
        />
      ) : locked ? (
        <UnlockCard member={member!} onUnlocked={() => void refreshMembers()} />
      ) : loading ? (
        <Loading>正在整理{name ? `${name}的` : ""}健康数据…</Loading>
      ) : error ? (
        <ErrorNote message={errorWords(error)} onRetry={() => { labs.reload(); vitals.reload(); }} />
      ) : series.length === 0 ? (
        <EmptyState
          icon="trend"
          title={`还没有${name ? `${name}的` : ""}可视化数据`}
          action={<Button variant="primary" onClick={() => navigate("/health", { member: memberId })}>打开健康页</Button>}
        >
          <p>添加检验报告或日常测量后，这里会出现趋势小图、记录热力图和状态分布。</p>
        </EmptyState>
      ) : (
        <InsightDashboard series={series} memberId={memberId} />
      )}
    </div>
  );
}
