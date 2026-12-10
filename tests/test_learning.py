"""Rejection → rule → different behaviour on the next event."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from miri import critic, learning
from miri.runner import run_scenario
from miri.store import clone_workspace, read_json
from miri.tools import ToolBox, Workspace
from miri.cli import load_scenarios

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "workspace"
NOW = datetime.fromisoformat("2026-12-10T20:20:00+09:00")
SCENARIOS = {s["id"]: s for s in load_scenarios(ROOT / "data" / "scenarios" / "scenarios.yaml")[1]}


@pytest.fixture()
def box(tmp_path) -> ToolBox:
    return ToolBox(Workspace(clone_workspace(DATA, tmp_path / "workspace"), NOW))


def program(pid):
    return read_json(DATA / "programs" / f"{pid}.json")


def test_fee_rejection_becomes_a_rule():
    rules = learning.from_rejection("가승인이나 카드 등록 있는 건 싫어. 다음에도 이런 건 제안하지 마.", NOW)
    assert [rule["kind"] for rule in rules] == ["forbid_fee_trap"]
    assert "가승인" in rules[0]["text"]


def test_rejection_without_a_rule_learns_nothing():
    assert learning.from_rejection("지금 보내지 말고 내가 퇴근해서 직접 볼게.", NOW) == []


def test_offline_and_prize_rejections_become_rules():
    offline = learning.from_rejection("오프라인 행사는 가지 못해", NOW)
    assert offline[0]["kind"] == "forbid_offline"
    prize = learning.from_rejection("상금 50만원 이하는 보내지 마", NOW)
    assert prize[0]["kind"] == "min_prize"
    assert prize[0]["value"] == 500_000


def test_merge_assigns_ids_and_ignores_duplicates():
    data = learning.empty()
    first = learning.merge(data, learning.from_rejection("카드 등록은 싫어", NOW))
    again = learning.merge(data, learning.from_rejection("보증금 있는 건 싫어", NOW))
    assert [rule["id"] for rule in first] == ["LR-001"]
    assert again == []
    assert len(data["rules"]) == 1


def test_rule_matches_the_same_kind_of_program_only():
    data = learning.empty()
    learning.merge(data, learning.from_rejection("가승인 있는 건 싫어", NOW))
    findings = critic.scan(program("PROG-2408"))
    assert learning.match(data, program("PROG-2408"), findings)
    assert learning.match(data, program("PROG-2403"), critic.scan(program("PROG-2403"))) == []


def test_tools_write_then_read_the_same_rule(box):
    written = json.loads(
        box.update_learned_rules(
            rejection_reason="가승인이나 카드 등록은 싫어",
            event_id="EV-TEST",
            program_id="PROG-2407",
        )
    )
    assert written["updated"] is True
    assert written["added"][0]["kind"] == "forbid_fee_trap"

    read_back = json.loads(box.get_learned_rules())
    assert read_back["count"] == 1
    assert read_back["rules"][0]["source"]["rejection"] == "가승인이나 카드 등록은 싫어"


def test_learning_changes_the_next_run(tmp_path):
    """T08 rejects → rule written; T09 on the same workspace is filtered."""
    learn_run = run_scenario(SCENARIOS["T08"], ROOT / "data", tmp_path / "runs", tmp_path / "traces")
    assert learn_run["decision"] == "REJECTED"
    assert "LR-001" in learn_run["learned_rules"]

    next_run = run_scenario(SCENARIOS["T09"], ROOT / "data", tmp_path / "runs", tmp_path / "traces")
    assert next_run["decision"] == "SILENT"
    assert next_run["reason_code"] == "FILTERED"
    assert next_run["interrupts"] == 0
    assert next_run["artifacts"] == []
