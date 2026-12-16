// 健康场景中心：把常见家庭健康场景做成专门的一页入口。
// 每个场景都基于已有的真实记录，而不是空壳或静态文案。

import type { Route } from "../lib/router";
import { navigate } from "../lib/router";
import { Icon, type IconName } from "../components/Icon";
import { PageHeader } from "../components/ui";
import { Checkup } from "./scenarios/Checkup";
import { Chronic } from "./scenarios/Chronic";
import { Elder } from "./scenarios/Elder";
import { Growth } from "./scenarios/Growth";

interface ScenarioDef {
  key: string;
  title: string;
  desc: string;
  icon: IconName;
  tint: string;
}

const SCENARIOS: ScenarioDef[] = [
  { key: "chronic", title: "慢病随访", desc: "高血压、糖尿病等长期病症的指标趋势与用药", icon: "heart", tint: "clay" },
  { key: "growth", title: "儿童成长", desc: "孩子的身高体重曲线、疫苗接种与阶段提示", icon: "leaf", tint: "sage" },
  { key: "elder", title: "老人照护", desc: "长辈的用药、过敏史、异常结果与就诊全貌", icon: "shield", tint: "forest" },
  { key: "checkup", title: "体检解读", desc: "化验结果按年份归档，多次检查逐年对比", icon: "flask", tint: "oat-deep" },
];

function Hub() {
  return (
    <div className="page scenario-hub">
      <PageHeader title="健康场景">
        不同的人和不同的阶段，需要看的东西不一样。选一个场景，直接看到相关的记录。
      </PageHeader>
      <div className="scn-hub-grid">
        {SCENARIOS.map((s) => (
          <button
            key={s.key}
            type="button"
            className="scn-hub-card"
            onClick={() => navigate(`/scenarios/${s.key}`)}
          >
            <span className={`scn-hub-icon tint-${s.tint}`}><Icon name={s.icon} size={22} /></span>
            <span className="scn-hub-text">
              <strong>{s.title}</strong>
              <span className="soft small">{s.desc}</span>
            </span>
            <Icon name="chevronRight" size={18} />
          </button>
        ))}
      </div>
      <p className="scn-hub-foot soft small">
        场景只是查看记录的不同角度，数据都来自同一份家庭健康库。所有内容仅供就诊前参考，不构成诊断或治疗建议。
      </p>
    </div>
  );
}

export function Scenarios({ route }: { route: Route }) {
  const key = route.path[1];
  const member = route.query.get("member");
  switch (key) {
    case "chronic":
      return <Chronic initialMemberId={member} />;
    case "growth":
      return <Growth initialMemberId={member} />;
    case "elder":
      return <Elder initialMemberId={member} />;
    case "checkup":
      return <Checkup initialMemberId={member} />;
    default:
      return <Hub />;
  }
}
