"""Budget & latency re-planner: the table must be arithmetic, not a guess."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from miri import policy, replan
from miri.store import clone_workspace, read_json
from miri.tools import ToolBox, Workspace

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "workspace"
NOW = datetime.fromisoformat("2026-12-11T01:30:00+09:00")
CAPACITY = read_json(DATA / "capacity" / "CAP-001.json")


@pytest.fixture()
def box(tmp_path) -> ToolBox:
    return ToolBox(Workspace(clone_workspace(DATA, tmp_path / "workspace"), NOW))


def test_current_plan_no_longer_finishes_and_a_new_one_does():
    result = replan.plan(CAPACITY, NOW)
    current = next(row for row in result["rows"] if row["name"] == CAPACITY["current_plan"])
    assert result["current_plan_ok"] is False
    assert current["jobs_done"] < result["jobs_required"]

    rec = result["recommendation"]
    assert rec["meets_deadline"] is True
    assert rec["cost_krw"] <= result["budget_remaining_krw"]
    assert rec["score"] == max(row["score"] for row in result["rows"] if row["feasible"])


def test_every_row_respects_the_hard_constraints():
    result = replan.plan(CAPACITY, NOW)
    for row in result["rows"]:
        assert row["jobs_done"] <= result["jobs_required"]
        assert row["cost_krw"] <= result["budget_remaining_krw"]
        assert row["finish"]
        assert 0.0 <= row["coverage"] <= 1.0


def test_remainder_is_handed_to_a_fallback():
    result = replan.plan(CAPACITY, NOW)
    remainder = result["jobs_required"] - result["recommendation"]["jobs_done"]
    assert result["fallback"]["jobs_left"] == remainder == 20
    assert result["fallback"]["use"]


def test_policy_is_silent_when_the_current_plan_still_fits():
    relaxed = json.loads(json.dumps(CAPACITY))
    relaxed["budget_remaining_krw"] = 100_000
    relaxed["deadline"] = "2026-12-11T12:00:00+09:00"
    relaxed["current_plan"] = "A100 40GB 단기"
    result = replan.plan(relaxed, NOW)
    assert result["current_plan_ok"] is True
    assert policy.judge_capacity(relaxed, result, {}, NOW).action == policy.SILENT


def test_policy_replans_when_constraints_break():
    result = replan.plan(CAPACITY, NOW)
    verdict = policy.judge_capacity(CAPACITY, result, {}, NOW)
    assert verdict.action == policy.ACT
    assert verdict.code == "REPLAN"
    assert verdict.draft_kind == "budget_replan"


def test_draft_renders_a_comparison_table_with_reason(box, tmp_path):
    draft = json.loads(box.prepare_draft(kind="budget_replan", capacity_id="CAP-001"))
    text = (box.ws.root / draft["draft"]).read_text(encoding="utf-8")
    assert "| 옵션 |" in text and "| 판정 |" in text
    assert "추천:" in text and "이유" in text
    assert text.count("\n| ") >= 5  # 헤더 2줄 + 옵션 4줄
    assert "근거: `capacity/CAP-001.json`" in text


def test_replan_tool_reports_the_same_numbers(box):
    data = json.loads(box.replan_budget("CAP-001"))
    assert data["recommendation"]["cost_krw"] <= data["budget_remaining_krw"]
    assert data["minutes_left"] == 270.0
    assert len(data["rows"]) == len(CAPACITY["options"])
