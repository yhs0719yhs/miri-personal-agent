"""End-to-end: every scenario runs through the real Deep Agents graph.

These are the tests that back the claim "it works". They run offline, without an
API key, and check both the decision and the side effects (outbox, drafts).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from miri.runner import run_scenario
from miri.trace import read_trace

ROOT = Path(__file__).resolve().parent.parent
sys_path_hack = None

from miri.cli import load_scenarios  # noqa: E402

SCENARIOS = load_scenarios(ROOT / "data" / "scenarios" / "scenarios.yaml")[1]
BY_ID = {s["id"]: s for s in SCENARIOS}


def _run_with_parent(scenario, runs_dir, traces_dir):
    """A chained scenario continues from its parent's workspace; build it first."""
    parent_id = scenario.get("chain_from")
    if parent_id and not (runs_dir / parent_id / "workspace").exists():
        run_scenario(BY_ID[parent_id], data_dir=ROOT / "data", runs_dir=runs_dir, traces_dir=traces_dir)
    return run_scenario(scenario, data_dir=ROOT / "data", runs_dir=runs_dir, traces_dir=traces_dir)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s["id"] for s in SCENARIOS])
def test_scenario(scenario, tmp_path):
    summary = _run_with_parent(scenario, tmp_path / "runs", tmp_path / "traces")
    assert summary["passed"], summary["checks"]
    assert summary["decision"] == scenario["expect"]["decision"]


def test_trace_keeps_evidence_and_approval(tmp_path):
    scenario = next(s for s in SCENARIOS if s["id"] == "T04")
    summary = run_scenario(
        scenario,
        data_dir=ROOT / "data",
        runs_dir=tmp_path / "runs",
        traces_dir=tmp_path / "traces",
    )
    rows = read_trace(tmp_path / summary["trace"])
    kinds = {row["type"] for row in rows}
    assert {"run_start", "model", "tool", "interrupt", "resume", "final", "run_end"} <= kinds

    interrupted = next(row for row in rows if row["type"] == "interrupt")
    assert interrupted["tool"] == "send_external"

    resume = next(row for row in rows if row["type"] == "resume")
    assert resume["decision"] == "reject"

    # rejected means: no outbox file, draft kept
    workspace = tmp_path / summary["workspace"]
    assert not list(workspace.glob("outbox/sent/*"))
    assert list(workspace.glob("drafts/*"))


def test_policy_change_produces_a_different_decision_on_the_same_event(tmp_path):
    by_id = {s["id"]: s for s in SCENARIOS}
    base = run_scenario(by_id["T05a"], ROOT / "data", tmp_path / "a", tmp_path / "a")
    strict = run_scenario(by_id["T05b"], ROOT / "data", tmp_path / "b", tmp_path / "b")
    assert base["decision"] == "DRAFTED"
    assert strict["decision"] == "SILENT"
    assert strict["reason_code"] == "BELOW_PRIZE_FLOOR"


def test_replaying_writes_nothing(tmp_path):
    """A run must not touch the sample workspace: each run gets its own copy."""
    before = sorted(p.name for p in (ROOT / "data" / "workspace" / "drafts").glob("*")) if (ROOT / "data" / "workspace" / "drafts").exists() else []
    run_scenario(SCENARIOS[0], ROOT / "data", tmp_path / "runs", tmp_path / "traces")
    after = sorted(p.name for p in (ROOT / "data" / "workspace" / "drafts").glob("*")) if (ROOT / "data" / "workspace" / "drafts").exists() else []
    assert before == after
    log = (ROOT / "data" / "workspace" / "memory" / "action_log.jsonl").read_text(encoding="utf-8")
    assert "EV-20261210-001" not in log
