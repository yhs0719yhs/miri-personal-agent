"""The critic gate: hidden money conditions must be found, cited, and stopped."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from miri import critic
from miri.store import clone_workspace, read_json
from miri.tools import ToolBox, Workspace

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "workspace"
NOW = datetime.fromisoformat("2026-12-10T19:40:00+09:00")


def program(pid):
    return read_json(DATA / "programs" / f"{pid}.json")


@pytest.fixture()
def box(tmp_path) -> ToolBox:
    return ToolBox(Workspace(clone_workspace(DATA, tmp_path / "workspace"), NOW))


def test_hidden_preauthorisation_in_small_print_blocks():
    report = critic.review(program("PROG-2409"))
    assert report["verdict"] == critic.BLOCK
    assert report["blocking"], "숨은 가승인은 막아야 한다"
    finding = report["blocking"][0]
    assert finding["field"] == "fine_print"
    assert finding["evidence"] == "programs/PROG-2409.json#fine_print"
    assert "가승인" in finding["snippet"]
    assert "$100" in finding["snippet"]


def test_stated_fee_is_a_warning_not_a_block():
    report = critic.review(program("PROG-2407"))
    assert report["verdict"] == critic.WARN
    assert report["warnings"]
    assert not report["blocking"]
    assert report["warnings"][0]["field"] == "fees"


def test_no_finding_without_evidence():
    report = critic.review(program("PROG-2401"))
    assert report["verdict"] == critic.OK
    assert report["findings"] == []
    assert report["checked"], "무엇을 확인했는지는 남아야 한다"


def test_every_finding_points_at_an_existing_program_field():
    for pid in ("PROG-2407", "PROG-2409"):
        data = program(pid)
        for finding in critic.scan(data):
            file_name, _, field = finding["evidence"].partition("#")
            assert (DATA / file_name).exists()
            assert field in data, f"{pid}에 {field} 필드가 없다"


def test_eligibility_traps_are_named_but_do_not_override_ineligible(box):
    eligibility = json.loads(box.check_eligibility("PROG-2402"))
    report = critic.review(program("PROG-2402"), eligibility)
    assert report["verdict"] == critic.OK  # 비용 함정은 없다
    assert report["eligibility_traps"], "자격 함정은 별도로 보고한다"
    assert any("만 20세" in trap for trap in report["eligibility_traps"])


def test_critic_tool_returns_block_with_evidence(box):
    data = json.loads(box.critic_review("PROG-2409"))
    assert data["verdict"] == "BLOCK"
    assert data["source"] == "programs/PROG-2409.json"
    assert all("#" in finding["evidence"] for finding in data["blocking"])
    assert data["rule"]


def test_already_announced_program_is_named_as_a_duplicate():
    program = read_json(DATA / "programs" / "PROG-2404.json")
    entry = read_json(DATA / "state" / "watch_state.json")["PROG-2404"]
    duplicate = critic.duplicate_of(program, entry)
    assert duplicate and duplicate["rule"] == "DUPLICATE_HANDLED"
    assert entry["notified_at"] in duplicate["snippet"]


def test_a_changed_deadline_is_news_not_a_duplicate():
    changed = read_json(DATA / "programs" / "PROG-2406.json")  # 마감 12/20으로 변경됨
    entry = read_json(DATA / "state" / "watch_state.json")["PROG-2406"]
    assert critic.duplicate_of(changed, entry) is None


def test_review_reports_duplicates_with_the_last_notification_time(box):
    program = read_json(DATA / "programs" / "PROG-2404.json")
    history = json.loads(box.check_history("PROG-2404"))
    report = critic.review(program, None, history)
    assert any(f["rule"] == "DUPLICATE_HANDLED" for f in report["warnings"])
    assert "2026-12-08" in report["warnings"][0]["snippet"]
