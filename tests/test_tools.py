from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from miri.store import clone_workspace, read_json, read_jsonl
from miri.tools import ToolBox, Workspace

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "workspace"
NOW = datetime.fromisoformat("2026-12-10T19:40:00+09:00")


@pytest.fixture()
def ws(tmp_path) -> Workspace:
    root = clone_workspace(DATA, tmp_path / "workspace")
    return Workspace(root, NOW)


@pytest.fixture()
def box(ws) -> ToolBox:
    return ToolBox(ws)


def test_get_program_reports_source_and_days_left(box):
    data = json.loads(box.get_program("PROG-2401"))
    assert data["source"] == "programs/PROG-2401.json"
    assert data["days_left"] == 2.93
    assert data["deadline"] == "2026-12-13T18:00:00+09:00"


def test_eligibility_lists_every_unmet_requirement(box):
    data = json.loads(box.check_eligibility("PROG-2402"))
    assert data["eligible"] is False
    assert len(data["unmet"]) == 4
    assert any("만 20세" in item for item in data["unmet"])


def test_eligibility_marks_ambiguous_requirement_as_unknown(box):
    data = json.loads(box.check_eligibility("PROG-2401"))
    assert data["eligible"] is True
    assert data["unknown"] == ["보호자 동의 필요 여부"]


def test_history_detects_unchanged_and_changed_programs(box):
    unchanged = json.loads(box.check_history("PROG-2404"))
    assert unchanged["duplicate"] is True

    changed = json.loads(box.check_history("PROG-2406"))
    assert changed["duplicate"] is False
    assert changed["changed_fields"] == [
        {
            "field": "deadline",
            "before": "2026-12-13T18:00:00+09:00",
            "after": "2026-12-20T18:00:00+09:00",
        }
    ]


def test_prepare_draft_writes_a_usable_file(box, ws):
    result = json.loads(box.prepare_draft(kind="application_checklist", program_id="PROG-2401"))
    path = ws.root / result["draft"]
    text = path.read_text(encoding="utf-8")
    assert "제출 준비표" in text
    assert "2026-12-13" in text
    assert "근거" in text
    assert result["draft"].startswith("drafts/")


def test_send_external_lands_in_the_outbox(box, ws):
    draft = json.loads(box.prepare_draft(kind="organizer_email", program_id="PROG-2401"))
    sent = json.loads(
        box.send_external(
            kind="organizer_email",
            target="contest@example.org",
            subject="문의",
            draft_path=draft["draft"],
        )
    )
    assert sent["sent"] is True
    assert (ws.root / sent["outbox"]).exists()
    assert "approved: true" in (ws.root / sent["outbox"]).read_text(encoding="utf-8")


def test_record_decision_updates_log_and_watch_state(box, ws):
    box.record_decision(
        event_id="EV-TEST",
        decision="SENT",
        reason_code="READY",
        reason="테스트",
        evidence="programs/PROG-2401.json",
        program_id="PROG-2401",
        state_key="PROG-2401",
    )
    rows = read_jsonl(ws.root / "memory" / "action_log.jsonl")
    assert rows[-1]["decision"] == "SENT"
    state = read_json(ws.root / "state" / "watch_state.json")
    assert "PROG-2401" in state
    assert state["PROG-2401"]["notified_at"] == "2026-12-10T19:40+09:00"


def test_preferences_file_is_valid_yaml(ws):
    data = yaml.safe_load((ws.root / "preferences.yaml").read_text(encoding="utf-8"))
    assert data["drafting"]["external_send"] == "approval"
    assert data["opportunity"]["min_priority_score"] == 40
