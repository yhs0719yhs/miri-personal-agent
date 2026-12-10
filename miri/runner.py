"""Driving one scenario end to end.

The runner owns the boring but judging-critical parts: copy the workspace,
record every step, answer the approval interrupt the way the scenario says the
user answered, and check that what happened is what the scenario claims.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from .agent import build_agent
from .store import clone_workspace, deep_merge, read_jsonl, read_yaml, write_json, write_yaml
from .tools import Workspace
from .trace import TraceRecorder, read_trace

REQUEST_TEMPLATE = """EVENT_FILE={event}
새 이벤트 1건이 도착했습니다. 원문과 내 기록을 확인하고, 지금 내가 할 일이 있으면 바로 쓸 수 있는 다음 단계까지 준비해 주세요.
내가 개입할 이유가 없으면 아무것도 하지 말고 조용히 넘어가세요."""


def _apply_overrides(ws_root: Path, scenario: dict) -> None:
    prefs_path = ws_root / "preferences.yaml"
    if scenario.get("preferences"):
        write_yaml(prefs_path, deep_merge(read_yaml(prefs_path), scenario["preferences"]))
    if scenario.get("persona"):
        persona_path = ws_root / "profile" / "persona.json"
        persona = json.loads(persona_path.read_text(encoding="utf-8"))
        persona.update(scenario["persona"])
        write_json(persona_path, persona)


def _new_files(ws_root: Path, sub: str) -> list[str]:
    base = ws_root / sub
    if not base.exists():
        return []
    return sorted(p.relative_to(ws_root).as_posix() for p in base.rglob("*") if p.is_file())


def run_scenario(
    scenario: dict,
    data_dir: Path,
    runs_dir: Path,
    traces_dir: Path,
    model=None,
) -> dict[str, Any]:
    trace_id = scenario["id"]
    now = datetime.fromisoformat(scenario["now"])
    event_path = scenario["event"]

    ws_root = runs_dir / trace_id / "workspace"
    template = data_dir / "workspace"
    chain = scenario.get("chain_from")
    if chain:
        # Continue from the workspace a previous scenario left behind, so what the
        # agent learned there (learned_rules) is present for this event too.
        template = runs_dir / chain / "workspace"
        if not template.exists():
            raise FileNotFoundError(f"chain_from={chain} 실행 결과가 없습니다. {chain}을(를) 먼저 실행하세요.")
    clone_workspace(template, ws_root)
    _apply_overrides(ws_root, scenario)
    ws = Workspace(ws_root, now)

    files_before = set(_new_files(ws_root, "drafts")) | set(_new_files(ws_root, "outbox"))

    log_before = len(read_jsonl(ws_root / "memory" / "action_log.jsonl"))
    trace_path = traces_dir / f"{trace_id}.jsonl"
    recorder = TraceRecorder(
        trace_path,
        {
            "trace_id": trace_id,
            "title": scenario["title"],
            "category": scenario.get("category"),
            "model": (getattr(model, "model_label", None) or getattr(model, "model_name", None) or "offline-planner"),
            "now": scenario["now"],
            "event": event_path,
            "approval_planned": scenario.get("approval", "none"),
            "preferences_override": scenario.get("preferences", {}),
        },
    )

    agent = build_agent(ws, model=model, now=now)
    config = {"configurable": {"thread_id": f"miri-{trace_id}-{uuid.uuid4().hex[:6]}"}, "recursion_limit": 80}

    seen: set[str] = set()
    call_args: dict[str, dict] = {}
    payload: Any = {"messages": [HumanMessage(content=REQUEST_TEMPLATE.format(event=event_path))]}
    approval = scenario.get("approval", "none")
    approval_note = scenario.get("approval_message", "지금은 보내지 마세요.")
    external_sent = False
    interrupts = 0

    while True:
        interrupted: dict | None = None
        step_started = time.perf_counter()
        for chunk in agent.stream(payload, config, stream_mode="updates"):
            for node, update in chunk.items():
                if node == "__interrupt__":
                    values = update if isinstance(update, (list, tuple)) else [update]
                    for value in values:
                        request = getattr(value, "value", value)
                        actions = (request or {}).get("action_requests", []) if isinstance(request, dict) else []
                        for action in actions:
                            recorder.interrupt(action)
                        interrupted = {"actions": actions, "raw": request}
                    continue
                if not isinstance(update, dict):
                    continue
                for message in update.get("messages", []):
                    if getattr(message, "id", None) in seen:
                        continue
                    if getattr(message, "id", None):
                        seen.add(message.id)
                    elapsed = int((time.perf_counter() - step_started) * 1000)
                    if isinstance(message, AIMessage):
                        for call in message.tool_calls or []:
                            call_args[call["id"]] = dict(call.get("args") or {})
                        recorder.model_call(
                            [dict(c) for c in (message.tool_calls or [])],
                            text=message.content if isinstance(message.content, str) else "",
                        )
                        step_started = time.perf_counter()
                    elif isinstance(message, ToolMessage):
                        content = message.content if isinstance(message.content, str) else json.dumps(message.content, ensure_ascii=False)
                        recorder.tool_result(
                            message.name or "unknown",
                            call_args.get(message.tool_call_id, {}),
                            content,
                            getattr(message, "status", None) or "success",
                            ms=elapsed,
                        )
                        step_started = time.perf_counter()

        if not interrupted:
            break

        interrupts += 1
        if approval == "approve":
            recorder.resume("approve", "이번 건은 보내도 됩니다.")
            payload = Command(resume={"decisions": [{"type": "approve"}]})
        elif approval == "reject":
            recorder.resume("reject", approval_note)
            payload = Command(resume={"decisions": [{"type": "reject", "message": approval_note}]})
        else:
            recorder.resume("pending", "승인 답변이 없어 실행하지 않았습니다.")
            break

    # --- what actually happened ---------------------------------------
    log_after = read_jsonl(ws_root / "memory" / "action_log.jsonl")
    new_rows = log_after[log_before:]
    decision = new_rows[-1]["decision"] if new_rows else "NONE"
    artifacts = sorted((set(_new_files(ws_root, "drafts")) | set(_new_files(ws_root, "outbox"))) - files_before)
    external_sent = bool(_new_files(ws_root, "outbox/sent")) and any(
        a.startswith("outbox/sent/") and a not in files_before for a in artifacts
    )

    final_state = agent.get_state(config)
    final_text = ""
    for message in reversed(final_state.values.get("messages", [])):
        if isinstance(message, AIMessage) and not message.tool_calls:
            final_text = message.content if isinstance(message.content, str) else str(message.content)
            break

    for row in new_rows:
        recorder.write(
            "decision",
            decision=row["decision"],
            reason_code=row.get("reason_code"),
            reason=row.get("reason"),
            artifact=row.get("artifact"),
        )
    recorder.final(final_text)

    expect = scenario.get("expect", {})
    rows = read_trace(trace_path)
    risk_report = None
    for row in rows:
        if row.get("type") == "tool" and row.get("name") == "critic_review" and isinstance(row.get("result"), dict):
            risk_report = row["result"]
    critic_verdict = None
    for row in rows:
        if row.get("type") == "tool" and row.get("name") == "task" and isinstance(row.get("result"), str):
            match = re.search(r"CRITIC: (OK|WARN|BLOCK)", row["result"])
            if match:
                critic_verdict = match.group(1)

    learned = {}
    learned_path = ws_root / "memory" / "learned_rules.json"
    if learned_path.exists():
        learned = json.loads(learned_path.read_text(encoding="utf-8"))
    rule_texts = " ".join(
        f"{rule.get('id')} {rule.get('kind')} {rule.get('text')}" for rule in (learned.get("rules") or [])
    )

    draft_text = ""
    for artifact in artifacts:
        path = ws_root / artifact
        if path.suffix == ".md" and path.exists():
            draft_text += path.read_text(encoding="utf-8")

    checks = {
        "decision": decision == expect.get("decision", decision),
        "external_sent": external_sent == bool(expect.get("external_sent", external_sent)),
        "artifact_present": (not expect.get("artifact")) or any(expect["artifact"] in a for a in artifacts),
        "no_external_send": (not expect.get("no_external_send")) or not external_sent,
        "reason_code": (not expect.get("reason_code"))
        or bool(new_rows) and new_rows[-1].get("reason_code") == expect["reason_code"],
        "no_interrupt": (not expect.get("no_interrupt")) or interrupts == 0,
        "risk_verdict": (not expect.get("risk_verdict"))
        or bool(risk_report and risk_report.get("verdict") == expect["risk_verdict"]),
        "critic_verdict": (not expect.get("critic_verdict")) or critic_verdict == expect["critic_verdict"],
        "learned_rule": (not expect.get("learned_rule")) or (expect["learned_rule"] in rule_texts),
        "draft_contains": all(
            needle in draft_text
            for needle in ([expect["draft_contains"]] if isinstance(expect.get("draft_contains"), str) else expect.get("draft_contains") or [])
        ),
    }
    passed = all(checks.values())
    recorder.close(
        decision=decision,
        external_sent=external_sent,
        artifacts=artifacts,
        interrupts=interrupts,
        checks=checks,
        passed=passed,
        workspace=ws_root.relative_to(runs_dir.parent).as_posix(),
    )

    summary = {
        "trace_id": trace_id,
        "title": scenario["title"],
        "category": scenario.get("category"),
        "decision": decision,
        "reason_code": new_rows[-1].get("reason_code") if new_rows else None,
        "reason": new_rows[-1].get("reason") if new_rows else None,
        "artifacts": artifacts,
        "external_sent": external_sent,
        "interrupts": interrupts,
        "checks": checks,
        "passed": passed,
        "trace": trace_path.relative_to(traces_dir.parent).as_posix(),
        "workspace": ws_root.relative_to(runs_dir.parent).as_posix(),
        "final_text": final_text,
        "risk_verdict": (risk_report or {}).get("verdict"),
        "risk_evidence": [f.get("evidence") for f in (risk_report or {}).get("blocking") or []],
        "critic_verdict": critic_verdict,
        "learned_rules": [rule.get("id") for rule in (learned.get("rules") or [])],
    }
    write_json(runs_dir / trace_id / "summary.json", summary)
    return summary
