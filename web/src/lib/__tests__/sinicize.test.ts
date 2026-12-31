import { describe, it, expect } from "vitest";
import { translate } from "../i18n";

describe("proper-noun China localisation", () => {
  const cases: [string, string][] = [
    ["Elena Rivera", "林静"],
    ["Daniel Rivera", "张伟"],
    ["Lucy Rivera", "张悦"],
    ["Rosa Delgado", "王秀兰"],
    ["Good evening, Elena", "晚上好，林静"],
    // Real signed-in account name and the "Ask about …" placeholder: the generic
    // rule must not swallow the specific one, leaving "询问your results…".
    // Empty-state copy (only renders on an empty real profile, e.g. the user's 迪伦 profile).
    ["Using your records · On this Mac", "使用你的记录 · 在本机运行"],
    ["No results yet for 迪伦", "迪伦还没有检验结果"],
    ["No records for 张伟 yet", "暂无张伟的记录"],
    ["Ask a health question for", "询问健康问题"],
    [", even without records. When records help, you can open the sources behind the answer.", "，即使没有记录也可以提问。有相关记录时，你可以查看答案所依据的来源。"],
    ["How can I tell a cold from the flu?", "如何区分普通感冒和流感？"],
    ["Lab reports, portal downloads, Apple Health exports and photos of paper all live here, in order, for life.", "化验报告、门户下载文件、Apple Health 导出数据和纸质报告照片都按时间顺序保存在这里，长期留存。"],
    ["Add an appointment and MEDIKA will put together what the doctor needs to know, with room for your questions.", "添加一次预约后，MEDIKA 会整理出医生需要了解的信息，并留出空间记录您的问题。"],
    ["You are not", "你目前没有"],
    ["taking anything that MEDIKA knows of.", "在服用任何 MEDIKA 已知的药物"],
    ["Good evening, Dylan", "晚上好，迪伦"],
    ["Dylan", "迪伦"],
    ["Ask about your results, medicines or symptoms…", "询问你的结果、药物或症状…"],
    ["Ask about Dylan's results, medicines or symptoms…", "询问迪伦的结果、药物或症状…"],
    // Medicine names embedded in an already-Chinese saved conversation title.
    ["张悦正在服用Albuterol inhaler 90 mcg 2 puffs。用途…", "张悦正在服用沙丁胺醇吸入剂 90 mcg 2 喷。用途…"],
    ["Elena (you)", "林静（你）"],
    ["Meet the Rivera family", "认识林家"],
    ["Follow Elena's ferritin and hemoglobin together. Pick any date to check the numbers.", "一起查看林静的铁蛋白和血红蛋白。选择任意日期即可核对数值。"],
    ["Check Daniel's A1c against the report", "将张伟的糖化血红蛋白与报告核对"],
    ["Photo of Lucy's childhood immunization card.", "张悦童年免疫接种卡片的照片。"],
    ["Dr. Amara Okafor", "刘医生"],
    ["Dr. Helen Park", "赵医生"],
    ["Dr. Sam Okoye", "陈医生"],
    ["Dr. Elena Ruiz", "王医生"],
    ["与 Okafor 医生的体检", "与刘医生的体检"],
    ["Amara Okafor医生，19天后", "刘医生，19天后"],
    ["Riverside Clinical Lab", "滨江临床检验中心"],
    ["Lakeside Kidney Care", "湖畔肾病诊疗中心"],
    ["Lakeside Community Hospital", "湖畔社区医院"],
    ["Maple Grove Family Medicine", "枫林家庭医学科"],
    ["Nani's eGFR of 58", "外婆的 eGFR of 58"],
    // fully localised units, dosage forms and clinician + date strings
    ["Ibuprofen 400 mg tablet", "布洛芬片，400 mg"],
    ["6.2 hours", "6.2 小时"],
    ["57 bpm", "57 次/分"],
    ["5,912 steps", "5,912 步"],
    ["259 thousand/µL", "259 ×10⁹/L"],
    ["2 puffs", "2 喷"],
    ["Sunnyvale Children's Clinic", "阳光儿童医院"],
    ["Dr. Helen Park, Jan 17, 2027", "赵医生，2027年1月17日"],
    ["Dr. Helen Park, January 17, 2027", "赵医生，2027年1月17日"],
    // things that must NOT change
    ["MEDIKA", "MEDIKA"],
  ];
  for (const [input, expected] of cases) {
    it(`${input} -> ${expected}`, () => {
      expect(translate(input)).toBe(expected);
    });
  }
});
