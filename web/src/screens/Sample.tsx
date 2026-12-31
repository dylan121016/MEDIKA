import { useApp } from "../app/state";
import { Avatar } from "../components/Avatar";
import { Icon } from "../components/Icon";
import { askMedika, href } from "../lib/router";
import { closeSample, supportsSource } from "../lib/shell";

export function SampleNotice() {
  return (
    <div className="sample-notice">
      <a href="#/sample">示例家庭</a>
      <span>虚构记录。退出后更改会消失。</span>
      {supportsSource("closeSample") && <button type="button" onClick={closeSample}>结束导览 <Icon name="close" size={14} /></button>}
    </div>
  );
}

/** Each stop opens the real screen for a record in this temporary vault. */
export function Sample() {
  const { members, membersLoaded, status } = useApp();
  // 示例家庭在服务端使用英文原名，界面通过中文名显示；按关系而不是中文名匹配，避免两套数据对不上。
  const me = members.find(m => m.relation?.toLowerCase() === "me");
  const partner = members.find(m => m.relation?.toLowerCase() === "partner") ?? members.find(m => m.relation?.toLowerCase() === "spouse");
  const mother = members.find(m => m.relation?.toLowerCase() === "mother") ?? members.find(m => m.relation?.toLowerCase() === "father");
  const elena = me, daniel = partner, rosa = mother;
  const stops = [
    { member: elena, title: "查看林静的铁水平", path: "/health/ferritin",
      hint: "查看五次铁蛋白读数，将每一次与当天的参考范围对比。" },
    { member: daniel, title: "将张伟的糖化血红蛋白与报告核对", path: "/health/hba1c",
      hint: "选择「阅读报告」，然后点击页面上高亮的行以查看其含义。" },
    { member: rosa, title: "为王秀兰的肾脏就诊做准备", path: "/health",
      hint: "选择读数、生成报告，并为她的就诊添加问题。" },
  ];
  return <div className="page sample">
    <p className="today-date">探索 MEDIKA</p>
    <h1>认识林家</h1>
    <p className="sample-intro">浏览数年的虚构记录。在任意页面选择“示例家庭”即可返回此处。</p>
    <div className="sample-stops">
      {stops.map(({ member, title, hint, path }) => member && (
        <a key={path} href={href(path, { member: member.id })}>
          <Avatar member={member} size={50} />
          <span><strong>{title}</strong><span>{hint}</span></span>
          <Icon name="arrowRight" size={19} />
        </a>
      ))}
      {membersLoaded && elena && (
        <button type="button" onClick={() => askMedika(elena.id, "我的铁蛋白和血红蛋白是如何一起变化的？")}>
          <Icon name="ask" size={28} />
          <span><strong>在问答中比较两项检测</strong><span>一起查看林静的铁蛋白和血红蛋白。选择任意日期即可核对数值。</span></span>
          <Icon name="arrowRight" size={19} />
        </button>
      )}
    </div>
    <div className="sample-foot">
      <a href="#/today" className="btn btn-primary btn-md">查看家庭概览 <Icon name="arrowRight" /></a>
      <p className="soft">请勿在本次体验中输入个人信息。{status.ready ? "" : "本次导览包含图表问题。你可在自己的窗口中设置模型，以进行开放式问答。"}
        {!supportsSource("closeSample") && "完成后在终端中按 Control-C 停止示例服务器。"}</p>
    </div>
  </div>;
}
