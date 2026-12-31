"""Regression tests for the Chinese visit brief and its print-only HTML page.

The browser translation layer never sees brief.html; everything visible there has to be
Chinese on the server side, including briefs saved before the Chinese UI was added.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from medika.brain import prompts
from medika.brain.brief import BRIEF_CSS, compose_brief, render_html
from medika.brain.context import build_context
from medika.contracts import VisitCreate
from medika.db.demo import seed
from medika.db.testing import temp_vault

_EN_RUN = re.compile(r"\b[A-Za-z][A-Za-z'’-]{3,}\b")


@pytest.fixture
def family(tmp_path: Path):
    v = temp_vault(tmp_path)
    seed(v)
    return v, {m.name.split()[0]: m for m in v.list_members()}


def test_compose_brief_writes_chinese(family) -> None:
    v, people = family
    visit = v.create_visit(VisitCreate(member_id=people["Lucy"].id, title="Asthma review",
                                       reason="Night cough", visit_date="2027-01-20"))
    ctx = build_context(v, people["Lucy"].id, visit.title)
    overview = v.overview(people["Lucy"].id)
    md = compose_brief(people["Lucy"], visit, ctx, overview, ["新增血压结果：正常。"],
                       "2026-12-01", {"summary": "近期咳嗽，用药后观察。", "questions": ["需要复查吗？"]})
    for heading in ("就诊简报：", "患者：", "就诊原因", "近期变化", "需确认的当前用药",
                    "过敏史", "关键结果", "想问医生的问题"):
        assert heading in md
    assert "2027年1月20日" in md
    assert "## What has changed" not in md and "## Key results" not in md
    # Medical abbreviations and units stay as printed on the report; prose is Chinese.
    assert set(_EN_RUN.findall(md)) <= {"eGFR", "BUN", "UACR", "mmHg", "mg", "IU", "mcg"}


def test_print_page_is_chinese_and_a4() -> None:
    page = render_html("# 就诊简报：张悦\n\n## 关键结果\n\n| 检查项目 | 最近结果 |\n|---|---|\n| 血压 | 正常 |\n",
                       title="就诊简报：张悦", css_href="/api/visits/brief.css")
    assert '<html lang="zh-CN">' in page
    assert "size: A4" in BRIEF_CSS and "PingFang SC" in BRIEF_CSS
    assert "就诊简报：张悦" in page and "检查项目" in page
    assert "本页由 MEDIKA 根据家庭健康档案在家生成" in page
    assert "Prepared at home" not in page


def test_legacy_english_brief_prints_chinese() -> None:
    old = """# Visit brief: Lucy Rivera

**Patient:** Lucy Rivera, 9 years, female
**Visit:** Asthma review
**Date:** January 15, 2027

## Reason for visit
Night cough

## Key results

| Test | Latest | Usual range | Trend |
|---|---|---|---|
| Blood pressure | 132/85 mmHg, January 14, 2027 | under 120/80 mmHg (top number) | 128 → 132 since January 2027 |

## Questions to ask
- Is my dose right?
"""
    page = render_html(old, title="Visit brief: Lucy Rivera", css_href="/api/visits/brief.css")
    assert "就诊简报：张悦" in page and "张悦，9岁，女" in page
    assert "2027年1月15日" in page and "夜间咳嗽" in page
    assert "| 血压 |" not in page  # rendered as table cells, not markdown
    assert "<th>检查项目</th>" in page and "<td>血压</td>" in page
    assert "低于 120/80 mmHg（高压）" in page
    assert "我的用药剂量合适吗？" in page
    assert "Reason for visit" not in page and "Questions to ask" not in page


def test_brief_prompt_asks_for_simplified_chinese() -> None:
    assert "Simplified Chinese" in prompts.BRIEF_SYSTEM
    assert "简体中文" in prompts.BRIEF_SCHEMA["properties"]["summary"]["description"]
