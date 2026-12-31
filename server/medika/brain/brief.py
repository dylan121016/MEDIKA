"""The visit brief: one page a doctor would actually want (design §10.8).

Code writes every fact (medicines, allergies, conditions, results with flags and trends,
what changed since the last visit); the model writes only a short summary and the
questions to ask, from those facts, with thinking off and a JSON schema. Any model line
that quotes a number not in the facts is dropped. The finished markdown is saved on the
visit (``brief_md``) and rendered to print-ready HTML by ``render_html``.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json as _json
import logging
import re
from collections.abc import AsyncIterator
from datetime import date
from typing import TYPE_CHECKING

from medika.brain import prompts
from medika.brain.context import FLAG_WORDS, Context, build_context, numbers_in
from medika.brain.checks import ReadingCheck, diagnosis_phrases, direction_mismatches, number_mismatches, shape_mismatches
from medika.brain.guard import safe_summary
from medika.contracts import ChatMessage, Member, Record, SSEEvent, Visit, VisitPatch
from medika.errors import MEDIKAError, MemberLocked, ModelUnavailable
from medika.knowledge import calculators as calc

if TYPE_CHECKING:
    from medika.brain.service import MEDIKABrain

log = logging.getLogger(__name__)


# The print page never reaches the browser's translation layer, so every visible string
# is Chinese here. Exact terms first; the regex pass catches the same fragments the web
# UI's SINICIZE rules catch (medicine names, forms, the demo household's names).
_ZH_EXACT = {
    # People and places in the seeded household (same renderings as the web UI).
    "Elena Rivera": "林静", "Elena": "林静", "Daniel Rivera": "张伟", "Daniel": "张伟",
    "Lucy Rivera": "张悦", "Lucy": "张悦", "Rosa Delgado": "王秀兰", "Rosa": "王秀兰",
    "Dr. Amara Okafor": "刘医生", "Amara Okafor": "刘医生", "Dr. Helen Park": "赵医生",
    "Helen Park": "赵医生", "Dr. Sam Okoye": "陈医生", "Sam Okoye": "陈医生",
    "Maple Grove Family Medicine": "枫林家庭医学科", "Riverside Clinical Lab": "滨江临床检验中心",
    "Lakeside Kidney Care": "湖畔肾病诊疗中心", "Sunnyvale Children's Clinic": "阳光儿童医院",
    "Lakeside Community Hospital": "湖畔社区医院", "Bay Imaging": "海湾影像中心",
    # Visits, reasons and the questions the family writes.
    "Kidney check": "肾脏复查", "Asthma review": "哮喘复诊", "Blood pressure check": "血压检查",
    "Follow-up on kidney function": "肾功能复查", "Night cough": "夜间咳嗽",
    "Blood pressure readings at home": "家庭血压记录",
    "Is my dose right?": "我的用药剂量合适吗？", "Is my kidney function stable?": "我的肾功能稳定吗？",
    "Should my eGFR be 999?": "我的 eGFR 应该是 999 吗？",
    "What should we keep an eye on before the next visit?": "下次就诊前我们需要留意什么？",
    # Medicines, frequencies and dosage forms.
    "Ferrous sulfate 325 mg tablet": "硫酸亚铁 325 mg 片",
    "Vitamin D3 2,000 IU": "维生素 D3 2,000 IU", "Vitamin D3 1,000 IU": "维生素 D3 1,000 IU",
    "Atorvastatin 20 mg tablet": "阿托伐他汀 20 mg 片",
    "Atorvastatin 10 mg tablet": "阿托伐他汀 10 mg 片",
    "Fish oil 1,000 mg capsule": "鱼油 1000 mg 胶囊",
    "Albuterol inhaler 90 mcg": "沙丁胺醇吸入剂 90 mcg",
    "Epinephrine auto-injector 0.15 mg": "肾上腺素自动注射笔 0.15 mg",
    "Lisinopril 20 mg tablet": "赖诺普利 20 mg 片",
    "Amlodipine 5 mg tablet": "氨氯地平 5 mg 片",
    "Acetaminophen 500 mg tablet": "对乙酰氨基酚 500 mg 片",
    "Ibuprofen 400 mg tablet": "布洛芬 400 mg 片",
    "once": "单次", "once a day": "每天一次", "once a day with food": "每日一次，随餐服用",
    "once a day in the evening": "每日一次，晚间服用",
    "once, for a severe allergic reaction": "单次使用，用于严重过敏反应",
    "every 4 hours as needed, and before sport": "按需每 4 小时一次，运动前使用",
    "up to 3 times a day as needed": "按需每日最多 3 次",
    "as needed": "按需", "2 puffs": "2 喷", "2,000 IU": "2,000 IU",
    # Conditions and allergies.
    "Iron deficiency anemia": "缺铁性贫血", "Hyperlipidemia": "高脂血症",
    "Prediabetes": "糖尿病前期", "Mild intermittent asthma": "轻度间歇性哮喘",
    "Essential hypertension": "原发性高血压", "Chronic kidney disease, stage 3a": "慢性肾脏病 3a 期",
    "Osteoarthritis of the right knee": "右膝骨关节炎", "Anemia in chronic kidney disease": "慢性肾脏病伴贫血",
    "Penicillin": "青霉素", "Seasonal pollen": "季节性花粉", "Peanut": "花生",
    "Sulfonamide antibiotics": "磺胺类抗生素", "hives": "荨麻疹", "rash": "皮疹",
    "sneezing and itchy eyes": "打喷嚏和眼睛发痒", "hives and lip swelling": "荨麻疹和嘴唇肿胀",
    # Lab tests and result words.
    "Blood pressure": "血压", "Blood oxygen (SpO2)": "血氧（SpO2）",
    "Body temperature": "体温", "Blood sugar": "血糖",
    "Resting heart rate": "静息心率", "Weight": "体重", "Height": "身高",
    "Sleep": "睡眠", "Steps": "步数",
    "White blood cells": "白细胞", "Red cell size (MCV)": "红细胞体积（MCV）",
    "Total cholesterol": "总胆固醇", "Vitamin B12": "维生素 B12", "Vitamin C": "维生素 C",
    "Creatinine": "肌酐", "Potassium": "钾", "Sodium": "钠", "BUN": "尿素氮（BUN）",
    "Kidney waste (BUN)": "尿素氮（BUN）", "Hemoglobin": "血红蛋白", "Hemoglobin A1c": "糖化血红蛋白 A1c",
    "Glucose": "血糖", "Ferritin": "铁蛋白", "MCV": "红细胞平均体积（MCV）",
    "Vitamin D, 25-Hydroxy": "维生素 D（25-羟基）",
    "Vitamin D (25-hydroxy)": "维生素 D（25-羟基）",
    "TSH": "促甲状腺激素（TSH）", "TSH (thyroid stimulating hormone)": "促甲状腺激素（TSH）",
    "Albumin/Creatinine Ratio, Urine": "尿白蛋白/肌酐比值",
    "Urine protein ratio (UACR)": "尿蛋白肌酐比（UACR）",
    "LDL cholesterol": "低密度脂蛋白胆固醇", "HDL cholesterol": "高密度脂蛋白胆固醇",
    "LDL Cholesterol": "低密度脂蛋白胆固醇", "LDL Chol Calc (NIH)": "低密度脂蛋白胆固醇计算值（NIH）",
    "HDL Cholesterol": "高密度脂蛋白胆固醇", "Triglycerides": "甘油三酯",
    "Cholesterol, Total": "总胆固醇", "ALT (SGPT)": "丙氨酸氨基转移酶（ALT）",
    "Lead, blood": "血铅", "Lead (blood)": "铅（血液）",
    "WBC": "白细胞计数", "Platelets": "血小板",
    "eGFR (CKD-EPI 2021)": "估算肾小球滤过率（eGFR，CKD-EPI 2021）",
    "eGFR": "估算肾小球滤过率（eGFR）", "Kidney filtering rate (eGFR)": "肾脏滤过率（eGFR）",
    "above the usual range": "高于常用范围", "below the usual range": "低于常用范围",
    "far above the usual range, which needs prompt medical attention": "远高于常用范围，需要尽快就医",
    "far below the usual range, which needs prompt medical attention": "远低于常用范围，需要尽快就医",
    "within the usual range": "在常用范围内", "marked as unusual by the lab": "检验室标记为异常",
    "about the same": "基本不变", "higher": "升高", "lower": "降低",
    "higher (better)": "升高（好转）", "higher (worse)": "升高（变差）",
    "lower (better)": "降低（好转）", "lower (worse)": "降低（变差）",
    "date unknown": "日期未知", "date not set": "未设置日期",
    "A little below the usual range, common in active people": "略低于常用范围，常见于活动量较大的人",
    "No public reference range was verified; use the range on the report": "未核实公开的参考范围，请以报告上的范围为准",
}
_ZH_SUB = tuple((re.compile(p, flags), to) for p, to, flags in (
    (r"\bAcetaminophen\b", "对乙酰氨基酚", 0), (r"\bAlbuterol\b", "沙丁胺醇", 0),
    (r"\bAmlodipine\b", "氨氯地平", 0), (r"\bAtorvastatin\b", "阿托伐他汀", 0),
    (r"\bIbuprofen\b", "布洛芬", 0), (r"\bLisinopril\b", "赖诺普利", 0),
    (r"\bLevothyroxine\b", "左甲状腺素", 0), (r"\bFish oil\b", "鱼油", re.I),
    (r"\bFerrous sulfate\b", "硫酸亚铁", 0), (r"\bVitamin D3\b", "维生素 D3", 0),
    (r"\bMedika\b", "MEDIKA", re.I),
    (r"\bup to (\d+) times a day as needed\b", r"按需每日最多 \1 次", re.I),
    (r"\bDr\.?\s*Amara Okafor\b", "刘医生", 0), (r"\bDr\.?\s*Helen Park\b", "赵医生", 0),
    (r"\bDr\.?\s*Sam Okoye\b", "陈医生", 0), (r"\bDr\.?\s*Elena Ruiz\b", "王医生", 0),
    (r"\bElena Rivera\b", "林静", 0), (r"\bDaniel Rivera\b", "张伟", 0),
    (r"\bLucy Rivera\b", "张悦", 0), (r"\bRosa Delgado\b", "王秀兰", 0),
    (r"\bElena\b", "林静", 0), (r"\bDaniel\b", "张伟", 0),
    (r"\bLucy\b", "张悦", 0), (r"\bRosa\b", "王秀兰", 0),
    (r"\babove the usual range\b", "高于常用范围", re.I),
    (r"\bbelow the usual range\b", "低于常用范围", re.I),
    (r"\bwithin the usual range\b", "在常用范围内", re.I),
    (r"\btop number\b", "高压", re.I),
    (r"\bSulfonamide antibiotics\b", "磺胺类抗生素", 0),
    (r"\bSeasonal pollen\b", "季节性花粉", 0),
    (r"\bPeanut\b", "花生", 0), (r"\bPenicillin\b", "青霉素", 0),
    (r"\bhives and lip swelling\b", "荨麻疹和嘴唇肿胀", 0),
    (r"\bsneezing and itchy eyes\b", "打喷嚏和眼睛发痒", 0),
    (r"\bhives\b", "荨麻疹", 0), (r"\brash\b", "皮疹", 0),
    (r"\bEpinephrine auto-injector\b", "肾上腺素自动注射笔", 0),
    (r"\binhaler\b", "吸入剂", re.I), (r"\btablet\b", "片", re.I),
    (r"\bcapsule\b", "胶囊", re.I), (r"\bpuffs?\b", "喷", re.I),
    (r"\bElena('|’)s\b", "林静的", re.I), (r"\bDaniel('|’)s\b", "张伟的", re.I),
    (r"\bLucy('|’)s\b", "张悦的", re.I), (r"\bRosa('|’)s\b", "王秀兰的", re.I),
))
_HAN_GAP = re.compile(r"([\u4e00-\u9fff，。、；：？！（）《》…—]) +(?=[\u4e00-\u9fff，。、；：？！（）《》…—])")


def zh(text: str | None) -> str:
    """Chinese rendering of a stored fact, using the same terms as the web UI."""
    if not text:
        return ""
    s = str(text).strip()
    if s in _ZH_EXACT:
        return _ZH_EXACT[s]
    for pattern, to in _ZH_SUB:
        s = pattern.sub(to, s)
    return _HAN_GAP.sub(r"\1", s)


def _zh_date(iso: str | None) -> str:
    d = calc.parse_date(iso)
    return f"{d.year}年{d.month}月{d.day}日" if d else (iso or "")


def _zh_month(iso: str | None) -> str:
    d = calc.parse_date(iso)
    return f"{d.year}年{d.month}月" if d else (iso or "")


def _zh_age(age) -> str:
    if age.days < 0:
        return "尚未出生"
    if age.days < 91:
        weeks = age.days // 7
        return f"{age.days}天" if weeks < 1 else f"{weeks}周"
    if age.months < 24:
        return f"{age.months}个月"
    return f"{age.years}岁"


def _zh_range(text: str | None) -> str:
    s = zh(text)
    s = re.sub(r"^up to (.+)$", r"不超过 \1", s)
    s = re.sub(r"^(.+) or more$", r"\1 或以上", s)
    s = re.sub(r"^under (.+)$", r"低于 \1", s)
    return re.sub(r"^(\d+(?:\.\d+)?)\s+to\s+(.+)$", r"\1 至 \2", s)


def _date_words(d: str | None) -> str:
    return _zh_date(d) if calc.parse_date(d) else "未设置日期"


def _last_visit_date(brain: MEDIKABrain, member: Member, visit: Visit) -> str | None:
    """The most recent earlier encounter or visit, as YYYY-MM-DD."""
    before = min(visit.visit_date or date.today().isoformat(), date.today().isoformat())
    dates: list[str] = []
    for v in brain.vault.list_visits(member_id=member.id):
        if v.id != visit.id and v.visit_date and v.visit_date < before:
            dates.append(v.visit_date)
    from medika.contracts import RecordQuery

    page = brain.vault.list_records(RecordQuery(member_id=member.id, kinds=["encounter"], limit=20))
    for r in page.items:
        if r.occurred_at and r.occurred_at[:10] < before:
            dates.append(r.occurred_at[:10])
    return max(dates) if dates else None


def _changes(brain: MEDIKABrain, member: Member, ctx: Context, since: str | None) -> list[str]:
    """What changed since the last visit, computed from records (never by the model)."""
    if since is None:
        return []
    out: list[str] = []
    for f in ctx.facts:
        if f.date > since and f.flag:
            words = zh(f.note.rstrip(".").lower()) if f.note else zh(FLAG_WORDS.get(f.flag, f.flag).split(",")[0])
            name = zh(f.name)
            line = f"新增{name}结果：{f.shown_value}，{_zh_date(f.date)}（{words}）"
            if f.direction:
                if f.direction == "about the same":
                    line += "，与前一次基本相同"
                else:
                    line += f"，比前一次{zh(f.direction)}"
            out.append(line + "。")
    from medika.contracts import RecordQuery

    page = brain.vault.list_records(RecordQuery(member_id=member.id, kinds=["medication", "condition"],
                                                limit=100))
    for r in page.items:
        when = (r.occurred_at or "")[:10]
        if when and when > since:
            noun = "用药" if r.kind == "medication" else "疾病"
            status = "，已标记停用" if r.status == "stopped" else ""
            out.append(f"{zh(r.title)}（{noun}{status}），记录于{_zh_date(when)}。")
    return out[:10]


def _n(v: float) -> str:
    return str(int(v)) if v == int(v) else f"{v:g}"


def _med_line(r: Record) -> str:
    d = r.detail or {}
    dose = " ".join(zh(str(d[k])) for k in ("dose", "frequency") if d.get(k))
    return zh(r.title) + (f"，{dose}" if dose else "") + (
        f"（记录于{_zh_date(r.occurred_at)}）" if r.occurred_at else "")


def compose_brief(member: Member, visit: Visit, ctx: Context, overview, changes: list[str],
                  since: str | None, model_part: dict | None) -> str:
    age = calc.age(member.birth_date)
    sex = {"male": "男", "female": "女"}.get(str(member.sex).lower(), "")
    who = zh(member.name) + (f"，{_zh_age(age)}" if age else "") + (f"，{sex}" if sex else "")
    lines = [f"# 就诊简报：{zh(member.name)}", ""]
    lines.append(f"**患者：** {who}")
    lines.append(f"**就诊：** {zh(visit.title)}")
    lines.append(f"**日期：** {_date_words(visit.visit_date)}")
    if visit.clinician:
        lines.append(f"**医生：** {zh(visit.clinician)}")
    lines.append("")
    lines += ["## 就诊原因", zh(visit.reason) or "尚未填写。", ""]
    summary = zh((model_part or {}).get("summary"))
    if summary:
        lines += ["## 简要情况", summary, ""]
    lines.append("## 近期变化" + (f"（自{_date_words(since)}以来）" if since else ""))
    lines += [f"- {c}" for c in changes] or ["- 自上次就诊以来暂无记录变化。"]
    lines.append("")
    lines.append("## 需确认的当前用药")
    if overview.medications:
        lines.append("以下信息来自健康档案。请确认哪些还在服用，以及是否有调整。")
    lines += [f"- {_med_line(r)}" for r in overview.medications] or ["- 暂无记录。"]
    lines.append("")
    lines.append("## 过敏史")
    lines += [f"- {zh(r.title)}" + (
        f"（反应：{zh(re.sub(r'^reaction:\s*', '', r.summary.rstrip('.'), flags=re.I))}）" if r.summary else "")
        for r in overview.allergies] or ["- 暂无记录。"]
    lines.append("")
    if overview.conditions:
        lines.append("## 疾病与状况")
        lines += [f"- {zh(r.title)}" + (f"（记录于{_zh_date(r.occurred_at)}）" if r.occurred_at else "")
                  for r in overview.conditions]
        lines.append("")
    # Results the visit is about first (blood pressure for a blood pressure check), then the
    # ones out of the usual range, then the rest.
    from medika.brain.context import _word_set, mentions

    about = " ".join(x for x in (visit.title, visit.reason or "", *visit.questions) if x)
    mine = [f for f in ctx.facts if f.member_name == member.name]
    mine.sort(key=lambda f: (0 if mentions(about, _word_set(f.name) | _word_set(f.key.replace("_", " ")))
                             else 1, 0 if f.flag not in (None, "normal") else 1))
    results = mine[:14]
    if results:
        lines += ["## 关键结果", "", "| 检查项目 | 最近结果 | 常用范围 | 趋势 |", "|---|---|---|---|"]
        for f in results:
            if f.note:
                flag = zh(f.note.rstrip(".").lower())
            else:
                flag = zh(FLAG_WORDS.get(f.flag, "").split(",")[0]) if f.flag and f.flag != "normal" else ""
            latest = f"{f.shown_value}，{_zh_date(f.date) or '日期未知'}" + (f"（{flag}）" if flag else "")
            trend = ""
            if len(f.points) >= 2:
                pts = f.points if len(f.points) <= 4 else f.points[-4:]
                trend = " → ".join(_n(v) for _, v in pts) + f"（自{_zh_month(pts[0][0])}起）"
            usual = _zh_range(f.range_text) + ("（高压）" if f.value2 is not None and f.range_text else "")
            if f.value2 is not None and trend:
                trend = "高压：" + trend
            lines.append(f"| {zh(f.name)} | {latest} | {usual} | {trend} |")
        lines.append("")
    questions = list(visit.questions) + [q for q in (model_part or {}).get("questions", [])
                                         if q not in visit.questions]
    lines.append("## 想问医生的问题")
    lines += [f"- {zh(q)}" for q in questions[:8]] or ["- 下次就诊前我们需要留意什么？"]
    lines.append("")
    # No footer here: the Visits screen shows its own; the print page adds FOOTER (render_html).
    return "\n".join(lines).rstrip() + "\n"


FOOTER = ("本页由 MEDIKA 根据家庭健康档案在家生成，仅供健康信息参考，不能作为医疗诊断。"
          "如发现任何内容有误，请及时核对。")


# ---------------------------------------------------------------- staleness and hand edits
# Stored in the vault's meta table (key "brief:<visit id>"), so no schema change is needed:
# the visit fields the brief was written from, and a hash of the text MEDIKA wrote.



def _inputs_hash(visit: Visit) -> str:
    data = [visit.title, visit.clinician, visit.visit_date, visit.reason, list(visit.questions)]
    return hashlib.sha256(_json.dumps(data, ensure_ascii=False).encode()).hexdigest()[:16]


def _text_hash(md: str | None) -> str:
    return hashlib.sha256((md or "").strip().encode()).hexdigest()[:16]


def record_generated(vault, visit: Visit, md: str) -> None:
    from medika.contracts import now_iso

    old = brief_meta(vault, visit.id)
    if visit.brief_md and old and _text_hash(visit.brief_md) != old.get("text"):
        previous = visit.brief_md  # hand edits replaced by "Prepare again": keep them
    else:
        previous = (old or {}).get("previous_md")
    vault.set_meta(f"brief:{visit.id}", _json.dumps({
        "inputs": _inputs_hash(visit), "text": _text_hash(md), "at": now_iso(),
        "previous_md": previous,
    }))


def brief_meta(vault, visit_id: str) -> dict | None:
    raw = vault.get_meta(f"brief:{visit_id}")
    try:
        return _json.loads(raw) if raw else None
    except ValueError:
        return None


def brief_status(vault, visit: Visit) -> dict:
    """``stale``: the visit or its questions changed since MEDIKA wrote the brief.
    ``edited``: the saved brief is not the text MEDIKA wrote (hand edits). ``previous_md``:
    hand-edited text that a later "Prepare again" replaced, so nothing is lost."""
    meta = brief_meta(vault, visit.id)
    if not visit.brief_md:
        return {"has_brief": False, "stale": False, "edited": False, "generated_at": None,
                "previous_md": None}
    if meta is None:  # written before this existed, or by hand
        return {"has_brief": True, "stale": False, "edited": True, "generated_at": None,
                "previous_md": None}
    return {
        "has_brief": True,
        "stale": meta.get("inputs") != _inputs_hash(visit),
        "edited": meta.get("text") != _text_hash(visit.brief_md),
        "generated_at": meta.get("at"),
        "previous_md": meta.get("previous_md"),
    }


async def visit_brief_stream(brain: MEDIKABrain, visit_id: str) -> AsyncIterator[SSEEvent]:
    visit = brain.vault.get_visit(visit_id)
    if brain.vault.is_locked(visit.member_id):
        raise MemberLocked("此档案已锁定，请输入密码后打开。")
    try:
        member = brain.vault.get_member(visit.member_id)
        yield SSEEvent.status(f"正在读取{zh(member.name)}的健康记录…")
        question = " ".join(x for x in (visit.title, visit.reason or "") if x)
        ctx = await asyncio.to_thread(build_context, brain.vault, member.id, question,
                                      budget_tokens=3000)
        overview = await asyncio.to_thread(brain.vault.overview, member.id)
        since = await asyncio.to_thread(_last_visit_date, brain, member, visit)
        changes = await asyncio.to_thread(_changes, brain, member, ctx, since)
        model_part = None
        if brain.models is not None:
            yield SSEEvent.status("正在撰写就诊简报…")
            try:
                client = await brain.models.ensure_loaded("doctor")
                facts = ctx.text + "\nCHANGES SINCE THE LAST VISIT:\n" + "\n".join(changes)
                user = (f"Visit: {visit.title}\nReason: {visit.reason or 'not given'}\n"
                        f"Questions the family already has: {visit.questions or 'none'}\n\n{facts}")
                result = await client.chat(
                    [ChatMessage(role="system", content=prompts.BRIEF_SYSTEM),
                     ChatMessage(role="user", content=user)],
                    json_schema=prompts.BRIEF_SCHEMA, max_tokens=1500, temperature=0.2,
                )
                from medika.brain.card import extract_json

                model_part = extract_json(result.content) or None
                if model_part:
                    allowed = ctx.numbers | numbers_in(user)
                    model_part = _keep_true(model_part, allowed, ctx)
            except ModelUnavailable:
                model_part = None  # the code-written brief still works without the model
        md = compose_brief(member, visit, ctx, overview, changes, since, model_part)
        visit = brain.vault.get_visit(visit_id)  # current fields, in case they changed meanwhile
        record_generated(brain.vault, visit, md)
        brain.vault.update_visit(visit_id, VisitPatch(brief_md=md))
        for i in range(0, len(md), 400):
            yield SSEEvent.token(md[i: i + 400])
        yield SSEEvent.done(None)
    except MEDIKAError as exc:
        yield SSEEvent.error(exc.message)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("visit brief failed")
        yield SSEEvent.error("这台 Mac 上出现了问题，请重试。")


def _keep_true(part: dict, allowed: set[str], ctx: Context) -> dict:
    """Check model text independently from the code-written visit facts."""
    readings = ReadingCheck(ctx.facts)

    def ok(line: str) -> bool:
        return (safe_summary(line) and not readings.mismatch(line) and not diagnosis_phrases(line)
                and not number_mismatches(line, allowed, ctx.facts, skip_questions=False)
                and not direction_mismatches(line, ctx.facts) and not shape_mismatches(line, ctx.facts))

    summary = str(part.get("summary") or "").replace("—", ",").strip()
    questions = [str(q).replace("—", ",").strip() for q in part.get("questions") or [] if str(q).strip()]
    return {
        "summary": summary if summary and ok(summary) else None,
        "questions": [q for q in questions if ok(q)][:6],
    }


# ---------------------------------------------------------------- print-ready HTML

BRIEF_CSS = """
@page { size: A4; margin: 14mm 16mm; }
:root { color-scheme: light; }
* { box-sizing: border-box; }
html, body { background: #fff; color: #1d211e; }
body { font: 10.5pt/1.45 "Inter", -apple-system, "PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", Arial, sans-serif; margin: 0 auto; max-width: 760px; padding: 24px; }
h1 { font: 600 20pt/1.2 "Fraunces", "Songti SC", Georgia, serif; margin: 0 0 6px; }
h2 { font: 600 11.5pt/1.3 "Inter", -apple-system, "PingFang SC", "Microsoft YaHei", Arial, sans-serif; margin: 16px 0 6px; padding-bottom: 3px; border-bottom: 1px solid #d9d4c7; text-transform: none; }
p { margin: 4px 0; }
ul { margin: 4px 0 4px 18px; padding: 0; }
li { margin: 2px 0; }
table { border-collapse: collapse; width: 100%; font-size: 9.5pt; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 4px 6px; border-bottom: 1px solid #e6e1d5; vertical-align: top; }
th { font-weight: 600; }
em { color: #555b55; font-size: 9pt; }
.toolbar { margin-bottom: 16px; }
@media print { .toolbar { display: none; } body { padding: 0; } h2 { break-after: avoid; } tr { break-inside: avoid; } }
"""


# Briefs saved before the Chinese UI was added are still plain markdown in the vault.
# Map the structure and the usual ranges on the way to print, so an old brief does not
# come out with an English skeleton. Free-form notes the family wrote are left alone.
_LEGACY_LINE = {
    "## Reason for visit": "## 就诊原因",
    "## In short": "## 简要情况",
    "## Current medicines to confirm": "## 需确认的当前用药",
    "## Allergies": "## 过敏史",
    "## Conditions": "## 疾病与状况",
    "## Key results": "## 关键结果",
    "## Questions to ask": "## 想问医生的问题",
    "Not written yet.": "尚未填写。",
    "No changes recorded since the last visit.": "自上次就诊以来暂无记录变化。",
    "These appear in the chart. Confirm what is still being taken, including any changes.":
        "以下信息来自健康档案。请确认哪些还在服用，以及是否有调整。",
    "- None recorded.": "- 暂无记录。",
    "- What should we keep an eye on before the next visit?": "- 下次就诊前我们需要留意什么？",
    "| Test | Latest | Usual range | Trend |": "| 检查项目 | 最近结果 | 常用范围 | 趋势 |",
}
_LEGACY_PREFIX = (
    ("# Visit brief: ", "# 就诊简报："),
    ("Visit brief: ", "就诊简报："),
    ("**Patient:** ", "**患者：** "),
    ("**Visit:** ", "**就诊：** "),
    ("**Date:** ", "**日期：** "),
    ("**Doctor:** ", "**医生：** "),
)
_LEGACY_FOOTER = ("Prepared at home with MEDIKA from the family's records. Health information, not a "
                  "medical diagnosis. Please check anything that looks wrong.")
_MONTHS_EN = {name: i for i, name in enumerate(
    ("January", "February", "March", "April", "May", "June", "July", "August",
     "September", "October", "November", "December"), 1)}
_DATE_EN = re.compile(r"(?<![A-Za-z])(" + "|".join(_MONTHS_EN) + r") (\d{1,2}), (\d{4})(?!\d)")
_MONTH_EN = re.compile(r"(?<![A-Za-z])(" + "|".join(_MONTHS_EN) + r") (\d{4})(?!\d)")


def _legacy_zh(md: str) -> str:
    lines: list[str] = []
    for line in md.splitlines():
        if line in _LEGACY_LINE:
            lines.append(_LEGACY_LINE[line])
            continue
        new = re.sub(r"^## What has changed since (.+)$", r"## 近期变化（自\1以来）", line)
        for en, cn in _LEGACY_PREFIX:
            if new.startswith(en):
                new = cn + zh(new[len(en):])
                break
        if new.startswith("- "):
            new = "- " + zh(new[2:])
        if new.startswith("|"):
            cells = [zh(c.strip()) for c in new.strip("|").split("|")]
            new = "| " + " | ".join(cells) + " |"
        else:
            new = zh(new)
            new = re.sub(r"\bNew (.+?) result:", r"新增\1结果：", new)
            new = re.sub(r", recorded ", "，记录于", new)
            new = re.sub(r"\(recorded (.+?)\)", r"（记录于\1）", new)
            new = re.sub(r" on (\d{4}年\d{1,2}月\d{1,2}日)", r"，\1", new)
            new = re.sub(r"\((高于常用范围|低于常用范围|在常用范围内)\)", r"（\1）", new)
            new = re.sub(r", (\d+) years?, female", r"，\1岁，女", new, flags=re.I)
            new = re.sub(r", (\d+) years?, male", r"，\1岁，男", new, flags=re.I)
            new = re.sub(r"\(reaction: ([^)]+)\)", r"（反应：\1）", new, flags=re.I)
            new = re.sub(r" since (\d{4}年\d{1,2}月)$", r"（自\1起）", new)
        lines.append(new)
    out = "\n".join(lines).replace(_LEGACY_FOOTER, FOOTER)
    out = _DATE_EN.sub(lambda m: f"{m.group(3)}年{_MONTHS_EN[m.group(1)]}月{int(m.group(2))}日", out)
    out = _MONTH_EN.sub(lambda m: f"{m.group(2)}年{_MONTHS_EN[m.group(1)]}月", out)
    out = re.sub(r" on (\d{4}年\d{1,2}月\d{1,2}日)", r"，\1", out)
    out = re.sub(r"\bup to (\d)", r"不超过 \1", out)
    out = re.sub(r"\b(\d+(?:\.\d+)?) to (\d+(?:\.\d+)?)", r"\1 至 \2", out)
    out = re.sub(r"\bor more\b", "或以上", out)
    out = re.sub(r"\bunder (\d)", r"低于 \1", out)
    out = re.sub(r" since (\d{4}年\d{1,2}月)", r"（自\1起）", out)
    out = out.replace("(高压)", "（高压）")
    out = re.sub(r", (?=\d{4}年)", "，", out)
    out = re.sub(r"(?<=[A-Za-z0-9]) +(?=[（，。；：）])", "", out)
    return out


def _inline(text: str) -> str:
    t = html.escape(text)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"(?<![\w*])_(.+?)_(?![\w*])", r"<em>\1</em>", t)
    t = re.sub(r"\[\[(?:record|ref):[^\]]+\]\]", "", t)
    return t


def render_html(md: str, *, title: str, css_href: str) -> str:
    """A tiny, safe markdown renderer for the brief: headings, lists, tables, paragraphs.
    No inline styles or scripts (CSP: style-src 'self')."""
    md = _legacy_zh(md)
    title = _legacy_zh(title)
    out: list[str] = []
    in_list = False
    table: list[list[str]] = []

    def flush_table() -> None:
        if not table:
            return
        head, *rows = table
        out.append("<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr></thead><tbody>")
        for r in rows:
            out.append("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>")
        out.append("</tbody></table>")
        table.clear()

    for raw in md.splitlines():
        line = raw.rstrip()
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                table.append(cells)
            continue
        flush_table()
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{_inline(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if line.startswith("# "):
            out.append(f"<h1>{_inline(line[2:])}</h1>")
        elif line.startswith("## "):
            out.append(f"<h2>{_inline(line[3:])}</h2>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
    flush_table()
    if in_list:
        out.append("</ul>")
    if FOOTER not in md:
        out.append(f"<p><em>{html.escape(FOOTER)}</em></p>")
    return (
        "<!doctype html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title>"
        f"<link rel=\"stylesheet\" href=\"{html.escape(css_href)}\"></head><body>"
        + "\n".join(out) + "</body></html>"
    )
