from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from miri import policy  # noqa: E402
from miri.store import read_json, read_yaml, read_jsonl  # noqa: E402

DATA = ROOT / "data" / "workspace"
NOW = datetime.fromisoformat("2026-12-10T19:40:00+09:00")


def prefs():
    return read_yaml(DATA / "preferences.yaml")


def persona():
    return read_json(DATA / "profile" / "persona.json")


def program(pid):
    return read_json(DATA / "programs" / f"{pid}.json")


def history_for(pid):
    state = read_json(DATA / "state" / "watch_state.json").get(pid, {})
    return {
        "seen_before": bool(state),
        "duplicate": bool(state.get("notified_at")),
        "changed_fields": [],
        "last_notified_at": state.get("notified_at"),
    }


def test_score_is_urgency_plus_fit_plus_prize():
    score, breakdown = policy.score_opportunity(program("PROG-2401"), persona(), NOW)
    assert score == 90
    assert breakdown == {"urgency": 50, "interest_fit": 20, "prize": 20, "interest_matches": 2}


def test_ineligible_program_is_held_not_drafted():
    verdict = policy.judge_opportunity(
        program("PROG-2402"),
        persona(),
        prefs(),
        {"eligible": False, "matched": [], "unmet": ["나이 만 20세 이상 (현재 16세)"], "unknown": []},
        history_for("PROG-2402"),
        NOW,
    )
    assert verdict.action == policy.HOLD
    assert verdict.code == "INELIGIBLE"
    assert verdict.draft_kind is None


def test_unchanged_program_stays_silent():
    verdict = policy.judge_opportunity(
        program("PROG-2404"),
        persona(),
        prefs(),
        {"eligible": True, "matched": ["나이"], "unmet": [], "unknown": []},
        history_for("PROG-2404"),
        NOW,
    )
    assert verdict.action == policy.SILENT
    assert verdict.code == "NO_CHANGE"


def test_prize_floor_from_preferences_changes_the_verdict():
    args = (
        program("PROG-2403"),
        persona(),
        {"eligible": True, "matched": ["나이"], "unmet": [], "unknown": []},
        {"seen_before": False, "duplicate": False, "changed_fields": [], "last_notified_at": None},
        NOW,
    )
    base = policy.judge_opportunity(*args[:2], prefs(), *args[2:])
    strict_prefs = prefs()
    strict_prefs["opportunity"]["min_prize_krw"] = 500_000
    stricter = policy.judge_opportunity(*args[:2], strict_prefs, *args[2:])

    assert base.action == policy.ACT
    assert stricter.action == policy.SILENT
    assert stricter.code == "BELOW_PRIZE_FLOOR"


def test_quiet_hours_defer_the_notification_but_not_the_draft():
    night = datetime.fromisoformat("2026-12-10T23:30:00+09:00")
    verdict = policy.judge_opportunity(
        program("PROG-2401"),
        persona(),
        prefs(),
        {"eligible": True, "matched": ["나이"], "unmet": [], "unknown": []},
        {"seen_before": False, "duplicate": False, "changed_fields": [], "last_notified_at": None},
        night,
    )
    assert verdict.action == policy.ACT
    assert verdict.draft_kind == "application_checklist"
    assert verdict.deferred_until == "2026-12-11T07:00+09:00"


def test_external_action_is_chosen_from_the_submission_channel():
    verification = policy.external_plan(
        program("PROG-2405"),
        {"unknown": ["보호자 동의 필요 여부"]},
        left=2.2,
        prefs=prefs(),
    )
    assert verification == {
        "kind": "submission_email",
        "target": "submit@example.org",
        "why": "접수 방식이 이메일이고 마감이 2.2일 남았습니다.",
    }


def test_incident_below_budget_limit_is_silent():
    incident = read_json(DATA / "incidents" / "INC-001.json")
    quiet = prefs()
    quiet["infra"]["budget_alert_krw"] = 20_000
    assert policy.judge_incident(incident, quiet, NOW).action == policy.SILENT

    loud = prefs()
    assert policy.judge_incident(incident, loud, NOW).action == policy.ACT


def test_seeded_history_is_realistic():
    rows = read_jsonl(DATA / "memory" / "action_log.jsonl")
    assert {row["decision"] for row in rows} >= {"DIGEST_SENT", "HOLD"}
