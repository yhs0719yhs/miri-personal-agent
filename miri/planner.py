"""The model behind the agent.

Deep Agents needs a chat model. A hosted model needs an API key, and the
hackathon judges must be able to replay every judging moment without one, so the
default model here is a **deterministic planner**: it implements the same
`BaseChatModel` interface, reads the facts the tools returned, applies
`miri.policy`, and emits tool calls into the very same Deep Agents graph.

What stays identical between offline and live mode:

* the graph (``create_deep_agent``), its filesystem tools, the subagent, and the
  human-in-the-loop interrupt,
* the tools and every fact they report,
* the trace format.

Only the component that turns facts into the next tool call is swapped. Run
``--llm openai:gpt-5.1`` (or any ``init_chat_model`` provider) to use a real
model; see README "라이브 모드".
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import yaml
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from . import critic, learning, policy
from .store import extract_json

VERIFIER_MARK = "VERIFIER_SUBAGENT"
CRITIC_MARK = "CRITIC_SUBAGENT"


@dataclass
class ToolCallRecord:
    name: str
    args: dict
    content: str
    status: str
    id: str


def collect(messages: list[BaseMessage]) -> list[ToolCallRecord]:
    """Flatten the conversation into the ordered list of tool calls + results."""
    pending: dict[str, tuple[str, dict]] = {}
    out: list[ToolCallRecord] = []
    for message in messages:
        if isinstance(message, AIMessage):
            for call in message.tool_calls or []:
                pending[call["id"]] = (call["name"], dict(call.get("args") or {}))
        elif isinstance(message, ToolMessage):
            name, args = pending.get(message.tool_call_id, (message.name or "unknown", {}))
            content = message.content if isinstance(message.content, str) else json.dumps(message.content, ensure_ascii=False)
            out.append(
                ToolCallRecord(
                    name=name,
                    args=args,
                    content=content,
                    status=getattr(message, "status", None) or "success",
                    id=message.tool_call_id,
                )
            )
    return out


def _strip_header(text: str) -> str:
    lines = text.split("\n")
    if lines and lines[0].startswith("@@"):
        lines = lines[1:]
    return "\n".join(lines)


def _json_of(text: str) -> dict:
    return extract_json(_strip_header(text))


def _fmt_won(value: Any) -> str:
    try:
        return f"{int(value):,}원"
    except (TypeError, ValueError):
        return str(value)


class OfflinePlannerChatModel(BaseChatModel):
    """Rule-based planner with the same interface as a hosted chat model."""

    now: datetime = Field(default_factory=datetime.now)
    model_label: str = "miri-offline-planner-v1"

    @property
    def _llm_type(self) -> str:
        return "miri-offline-planner"

    # Deep Agents binds the tool schema before calling the model.
    def bind_tools(self, tools, *, tool_choice: str | None = None, **kwargs: Any):
        return self.bind(tools=tools, tool_choice=tool_choice, **kwargs)

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        system = "\n".join(
            m.content for m in messages if isinstance(m, SystemMessage) and isinstance(m.content, str)
        )
        if CRITIC_MARK in system:
            message = self._critic_step(messages)
        elif VERIFIER_MARK in system:
            message = self._verifier_step(messages)
        else:
            message = self._triage_step(messages)
        return ChatResult(generations=[ChatGeneration(message=message)])

    # ------------------------------------------------------------------
    # message helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _calls(calls: list[tuple[str, dict]]) -> AIMessage:
        return AIMessage(
            content="",
            tool_calls=[
                {"name": name, "args": args, "id": f"call_{uuid.uuid4().hex[:10]}", "type": "tool_call"}
                for name, args in calls
            ],
        )

    @staticmethod
    def _final(text: str) -> AIMessage:
        return AIMessage(content=text)

    @staticmethod
    def _last(hist: list[ToolCallRecord], name: str) -> ToolCallRecord | None:
        found = [c for c in hist if c.name == name]
        return found[-1] if found else None

    @staticmethod
    def _read_paths(hist: list[ToolCallRecord]) -> set[str]:
        return {str(c.args.get("file_path", "")) for c in hist if c.name == "read_file"}

    @staticmethod
    def _task_with(hist: list[ToolCallRecord], marker: str) -> ToolCallRecord | None:
        for record in hist:
            if record.name == "task" and marker in str(record.args.get("description", "")):
                return record
        return None

    def _read(self, hist: list[ToolCallRecord], needle: str) -> str:
        for record in reversed(hist):
            if record.name == "read_file" and needle in str(record.args.get("file_path", "")):
                return record.content
        raise KeyError(needle)

    # ------------------------------------------------------------------
    # triage (main agent)
    # ------------------------------------------------------------------
    def _triage_step(self, messages: list[BaseMessage]) -> AIMessage:
        hist = collect(messages)
        if len(hist) > 60:
            return self._final("처리 단계가 너무 많아 중단했습니다. 관리자에게 알려 주세요.")

        human = next(
            (m.content for m in messages if isinstance(m, HumanMessage) and isinstance(m.content, str)), ""
        )
        match = re.search(r"inbox/EV-[\w-]+\.json", human)
        if not match:
            return self._final("이벤트 파일 경로를 받지 못해 처리할 수 없습니다.")
        event_path = match.group(0)

        event_reads = [c for c in hist if c.name == "read_file" and "inbox/" in str(c.args.get("file_path", ""))]
        if not event_reads:
            return self._calls([("read_file", {"file_path": "/" + event_path})])

        event = _json_of(event_reads[-1].content)
        kind = str(event.get("kind", ""))
        if kind.startswith("infra"):
            return self._incident_step(event, hist)
        if kind.startswith("capacity"):
            return self._capacity_step(event, hist)
        return self._opportunity_step(event, hist)

    # -- opportunity ----------------------------------------------------
    def _opportunity_step(self, event: dict, hist: list[ToolCallRecord]) -> AIMessage:
        program_id = event["program_id"]
        event_id = event["event_id"]
        state_key = event.get("state_key") or program_id

        paths = self._read_paths(hist)
        missing: list[tuple[str, dict]] = []
        if not any("persona" in p for p in paths):
            missing.append(("read_file", {"file_path": "/profile/persona.json"}))
        if not any("preferences" in p for p in paths):
            missing.append(("read_file", {"file_path": "/preferences.yaml"}))
        if missing:
            return self._calls(missing)

        persona = _json_of(self._read(hist, "persona"))
        prefs = yaml.safe_load(_strip_header(self._read(hist, "preferences"))) or {}

        if not self._last(hist, "get_program"):
            return self._calls([("get_program", {"program_id": program_id})])
        program = _json_of(self._last(hist, "get_program").content)

        if not self._last(hist, "check_eligibility"):
            return self._calls([("check_eligibility", {"program_id": program_id})])
        eligibility = _json_of(self._last(hist, "check_eligibility").content)

        if not self._last(hist, "check_history"):
            return self._calls([("check_history", {"program_id": program_id})])
        history = _json_of(self._last(hist, "check_history").content)

        if not self._last(hist, "score_priority"):
            return self._calls([("score_priority", {"program_id": program_id})])
        scored = _json_of(self._last(hist, "score_priority").content)
        breakdown = scored.get("breakdown", {})
        history["priority_note"] = (
            f"{scored.get('score')}점 (긴급도 {breakdown.get('urgency')} + 관심일치 {breakdown.get('interest_fit')} "
            f"+ 상금 {breakdown.get('prize')})"
        )

        # What the user already taught the agent by rejecting earlier offers.
        if not self._last(hist, "get_learned_rules"):
            return self._calls([("get_learned_rules", {})])
        learned = _json_of(self._last(hist, "get_learned_rules").content)

        # Adversarial critic: hidden costs, deposits, authorisations, traps.
        if not self._last(hist, "critic_review"):
            return self._calls([("critic_review", {"program_id": program_id})])
        risk = _json_of(self._last(hist, "critic_review").content)

        verdict = policy.judge_opportunity(
            program, persona, prefs, eligibility, history, self.now, risk=risk, learned=learned
        )

        if verdict.action == policy.SILENT:
            alternatives = None
            if verdict.code == "FILTERED":
                alternative_record = self._last(hist, "suggest_alternatives")
                if not alternative_record:
                    return self._calls(
                        [
                            (
                                "suggest_alternatives",
                                {
                                    "exclude_program_id": program_id,
                                    "rule_id": (verdict.applied_rules or [""])[0],
                                },
                            )
                        ]
                    )
                alternatives = _json_of(alternative_record.content)
            if not self._last(hist, "record_decision"):
                evidence = f"programs/{program_id}.json, memory/action_log.jsonl"
                if verdict.code == "FILTERED":
                    evidence = f"memory/learned_rules.json, programs/{program_id}.json, memory/action_log.jsonl"
                return self._calls(
                    [
                        (
                            "record_decision",
                            {
                                "event_id": event_id,
                                "decision": "SILENT",
                                "reason_code": verdict.code,
                                "reason": " / ".join(verdict.reasons),
                                "evidence": evidence,
                                "program_id": program_id,
                                "state_key": state_key,
                                "rule_ids": ", ".join(verdict.applied_rules) if verdict.code == "FILTERED" else "",
                            },
                        )
                    ]
                )
            return self._final(self._silent_text(event, program, verdict, alternatives))

        if verdict.action == policy.HOLD:
            if not self._last(hist, "record_decision"):
                evidence = f"programs/{program_id}.json, profile/persona.json"
                if verdict.code == "BLOCKED_RISK":
                    blocking = (risk or {}).get("blocking") or []
                    evidence = ", ".join(sorted({f["evidence"] for f in blocking})) or f"programs/{program_id}.json"
                return self._calls(
                    [
                        (
                            "record_decision",
                            {
                                "event_id": event_id,
                                "decision": "HOLD",
                                "reason_code": verdict.code,
                                "reason": " / ".join(verdict.reasons),
                                "evidence": evidence,
                                "program_id": program_id,
                                "state_key": state_key,
                            },
                        )
                    ]
                )
            if verdict.code == "BLOCKED_RISK":
                return self._final(self._blocked_text(program, verdict))
            return self._final(self._hold_text(event, program, verdict))

        # ACT — build the artefact(s) first, then (if needed) ask for approval.
        base_kind = verdict.draft_kind or "application_checklist"
        prepared = {json.loads(c.content)["kind"]: json.loads(c.content) for c in hist if c.name == "prepare_draft"}
        if base_kind not in prepared:
            return self._calls([("prepare_draft", {"kind": base_kind, "program_id": program_id})])
        draft = prepared[base_kind]

        decision = "DRAFTED"
        send_record = None
        learned_note: str | None = None
        artifact = draft["draft"]
        ext_draft: dict | None = None

        if verdict.external:
            ext_kind = verdict.external["kind"]
            if ext_kind not in prepared:
                return self._calls([("prepare_draft", {"kind": ext_kind, "program_id": program_id})])
            ext_draft = prepared[ext_kind]
            artifact = ext_draft["draft"]

            if not self._task_with(hist, "초안 검증"):
                description = (
                    "초안 검증 작업입니다. 아래 두 파일을 읽고 사실관계가 맞는지 확인하세요.\n"
                    f"- draft: {ext_draft['draft']}\n"
                    f"- program: programs/{program_id}.json\n"
                    "확인 항목: (1) 초안의 마감 날짜가 원본과 같은지, (2) 근거 표기가 있는지, "
                    "(3) 실행 항목이 3개 이상인지. 마지막 줄에 'VERDICT: OK' 또는 'VERDICT: ISSUE: 사유'만 남기세요."
                )
                return self._calls([("task", {"description": description, "subagent_type": "verifier"})])

            verdict_text = self._task_with(hist, "초안 검증").content
            if "VERDICT: ISSUE" in verdict_text:
                if not self._last(hist, "record_decision"):
                    return self._calls(
                        [
                            (
                                "record_decision",
                                {
                                    "event_id": event_id,
                                    "decision": "HOLD",
                                    "reason_code": "VERIFY_FAILED",
                                    "reason": verdict_text.strip()[:300],
                                    "evidence": f"{ext_draft['draft']}, programs/{program_id}.json",
                                    "artifact": artifact,
                                    "program_id": program_id,
                                    "state_key": state_key,
                                },
                            )
                        ]
                    )
                return self._final(
                    f"[미리] 검증에서 문제가 발견되어 보류했습니다 · HOLD/VERIFY_FAILED\n· {verdict_text.strip()[:300]}"
                )

            # Adversarial critic gate — the last check before anything leaves.
            if not self._task_with(hist, "비평·리스크"):
                critic_description = (
                    "비평·리스크 검토 작업입니다. 나가려는 초안을 원문·약관·학습 규칙과 대조하세요.\n"
                    f"- draft: {ext_draft['draft']}\n"
                    f"- program: programs/{program_id}.json\n"
                    f"- event: {event.get('source', '')}\n"
                    "- learned_rules: memory/learned_rules.json\n"
                    "확인 항목: (1) 숨은 가승인·선결제·자동 결제, (2) 자격·지역·연령 함정, (3) 이미 처리한 중복, "
                    "(4) 근거 표기 없는 주장. 마지막 줄에 'CRITIC: OK' / 'CRITIC: WARN: 사유 / 근거: …' "
                    "/ 'CRITIC: BLOCK: 사유 / 근거: …' 중 하나만 남기세요."
                )
                return self._calls([("task", {"description": critic_description, "subagent_type": "critic"})])

            critic_text = self._task_with(hist, "비평·리스크").content
            if "CRITIC: BLOCK" in critic_text:
                if not self._last(hist, "record_decision"):
                    return self._calls(
                        [
                            (
                                "record_decision",
                                {
                                    "event_id": event_id,
                                    "decision": "HOLD",
                                    "reason_code": "BLOCKED_RISK",
                                    "reason": critic_text.strip()[:400],
                                    "evidence": f"{ext_draft['draft']}, programs/{program_id}.json, memory/learned_rules.json",
                                    "artifact": artifact,
                                    "program_id": program_id,
                                    "state_key": state_key,
                                },
                            )
                        ]
                    )
                return self._final(
                    "[미리] 비평 게이트가 외부 전송을 막았습니다 · HOLD/BLOCKED_RISK\n"
                    + "\n".join(f"· {line}" for line in critic_text.strip().splitlines()[:5])
                )

            sends = [c for c in hist if c.name == "send_external"]
            if not sends:
                return self._calls(
                    [
                        (
                            "send_external",
                            {
                                "kind": ext_kind,
                                "target": verdict.external["target"],
                                "subject": ext_draft["title"],
                                "draft_path": ext_draft["draft"],
                            },
                        )
                    ]
                )
            send_record = sends[-1]
            rejected = send_record.status == "error" or "reject" in send_record.content.lower()
            decision = "REJECTED" if rejected else "SENT"

            if rejected:
                match = re.search(r"with reason:\s*(.+)", send_record.content)
                rejection_reason = match.group(1).strip() if match else ""
                learned_record = self._last(hist, "update_learned_rules")
                if not learned_record:
                    return self._calls(
                        [
                            (
                                "update_learned_rules",
                                {
                                    "rejection_reason": rejection_reason,
                                    "event_id": event_id,
                                    "program_id": program_id,
                                },
                            )
                        ]
                    )
                learned_result = _json_of(learned_record.content)
                added = learned_result.get("added") or []
                if added:
                    learned_note = "거절 사유에서 규칙을 학습했습니다: " + ", ".join(
                        f"{rule['id']} {rule['text']}" for rule in added
                    )

        if not self._last(hist, "record_decision"):
            reason = " / ".join(verdict.reasons)
            if decision == "REJECTED":
                reason = "사용자가 외부 전송을 거절했습니다. 초안만 남기고 전송하지 않았습니다."
                if learned_note:
                    reason = f"{reason} {learned_note}"
            return self._calls(
                [
                    (
                        "record_decision",
                        {
                            "event_id": event_id,
                            "decision": decision,
                            "reason_code": "APPROVAL_REJECTED" if decision == "REJECTED" else verdict.code,
                            "reason": reason,
                            "evidence": f"programs/{program_id}.json, {draft['draft']}",
                            "artifact": draft["draft"],
                            "program_id": program_id,
                            "state_key": state_key,
                        },
                    )
                ]
            )

        return self._final(
            self._act_text(
                event,
                program,
                verdict,
                draft,
                decision,
                send_record,
                ext_draft if verdict.external else None,
                critic_text=critic_text if verdict.external else None,
                learned_note=learned_note,
            )
        )

    # -- incident -------------------------------------------------------
    def _incident_step(self, event: dict, hist: list[ToolCallRecord]) -> AIMessage:
        incident_id = event["incident_id"]
        event_id = event["event_id"]
        paths = self._read_paths(hist)
        if not any("preferences" in p for p in paths):
            return self._calls([("read_file", {"file_path": "/preferences.yaml"})])
        prefs = yaml.safe_load(_strip_header(self._read(hist, "preferences"))) or {}

        if not self._last(hist, "get_incident"):
            return self._calls([("get_incident", {"incident_id": incident_id})])
        incident = _json_of(self._last(hist, "get_incident").content)

        if not self._last(hist, "assess_incident"):
            return self._calls([("assess_incident", {"incident_id": incident_id})])
        assess = _json_of(self._last(hist, "assess_incident").content)

        verdict = policy.judge_incident(incident, prefs, self.now)

        if verdict.action == policy.SILENT:
            if not self._last(hist, "record_decision"):
                return self._calls(
                    [
                        (
                            "record_decision",
                            {
                                "event_id": event_id,
                                "decision": "SILENT",
                                "reason_code": verdict.code,
                                "reason": " / ".join(verdict.reasons),
                                "evidence": f"incidents/{incident_id}.json",
                                "state_key": incident_id,
                            },
                        )
                    ]
                )
            return self._final(
                "[미리] 조용히 넘어갑니다 · SILENT/"
                + verdict.code
                + "\n· "
                + event.get("subject", "")
                + "\n· "
                + " / ".join(verdict.reasons)
            )

        draft_record = self._last(hist, "prepare_draft")
        if not draft_record:
            return self._calls(
                [("prepare_draft", {"kind": verdict.draft_kind or "cost_plan", "incident_id": incident_id})]
            )
        draft = _json_of(draft_record.content)

        if not self._last(hist, "record_decision"):
            return self._calls(
                [
                    (
                        "record_decision",
                        {
                            "event_id": event_id,
                            "decision": "DRAFTED",
                            "reason_code": verdict.code,
                            "reason": " / ".join(verdict.reasons),
                            "evidence": f"incidents/{incident_id}.json, {draft['draft']}",
                            "artifact": draft["draft"],
                            "state_key": incident_id,
                        },
                    )
                ]
            )

        return self._final(
            "\n".join(
                [
                    f"[미리] 대응 계획 준비 완료 · DRAFTED/{verdict.code}",
                    f"· {incident.get('service')} · 영향까지 약 {assess['hours_to_impact']:.0f}시간",
                    f"· 예상 청구 {_fmt_won(assess['estimated_charge_krw'])} (알림 기준 {_fmt_won(assess['budget_alert_krw'])})",
                    f"· 초안: {draft['draft']}",
                    "· 외부로 나가는 행동은 없습니다. 서비스 중지는 직접 실행해 주세요.",
                ]
            )
        )

    # ------------------------------------------------------------------
    # capacity re-planner
    # ------------------------------------------------------------------
    def _capacity_step(self, event: dict, hist: list[ToolCallRecord]) -> AIMessage:
        capacity_id = event["capacity_id"]
        event_id = event["event_id"]
        paths = self._read_paths(hist)
        if not any("preferences" in p for p in paths):
            return self._calls([("read_file", {"file_path": "/preferences.yaml"})])
        prefs = yaml.safe_load(_strip_header(self._read(hist, "preferences"))) or {}

        if not self._last(hist, "get_capacity"):
            return self._calls([("get_capacity", {"capacity_id": capacity_id})])
        capacity = _json_of(self._last(hist, "get_capacity").content)

        if not self._last(hist, "replan_budget"):
            return self._calls([("replan_budget", {"capacity_id": capacity_id})])
        plan_result = _json_of(self._last(hist, "replan_budget").content)

        verdict = policy.judge_capacity(capacity, plan_result, prefs, self.now)

        if verdict.action != policy.ACT:
            if not self._last(hist, "record_decision"):
                return self._calls(
                    [
                        (
                            "record_decision",
                            {
                                "event_id": event_id,
                                "decision": "SILENT" if verdict.action == policy.SILENT else "HOLD",
                                "reason_code": verdict.code,
                                "reason": " / ".join(verdict.reasons),
                                "evidence": f"capacity/{capacity_id}.json",
                                "state_key": capacity_id,
                            },
                        )
                    ]
                )
            return self._final(
                "\n".join(
                    [
                        f"[미리] 조용히 넘어갑니다 · {verdict.code}",
                        f"· {event.get('subject', '')}",
                        *[f"· {reason}" for reason in verdict.reasons[:3]],
                    ]
                )
            )

        draft_record = self._last(hist, "prepare_draft")
        if not draft_record:
            return self._calls(
                [("prepare_draft", {"kind": verdict.draft_kind or "budget_replan", "capacity_id": capacity_id})]
            )
        draft = _json_of(draft_record.content)

        if not self._last(hist, "record_decision"):
            return self._calls(
                [
                    (
                        "record_decision",
                        {
                            "event_id": event_id,
                            "decision": "DRAFTED",
                            "reason_code": verdict.code,
                            "reason": " / ".join(verdict.reasons),
                            "evidence": f"capacity/{capacity_id}.json, {draft['draft']}",
                            "artifact": draft["draft"],
                            "state_key": capacity_id,
                        },
                    )
                ]
            )

        recommendation = plan_result.get("recommendation") or {}
        return self._final(
            "\n".join(
                [
                    f"[미리] 비용·대안 재계산 완료 · DRAFTED/{verdict.code}",
                    f"· {capacity.get('service')} · 기존 계획({plan_result.get('current_plan')})이 제약을 넘었습니다",
                    f"· 추천: {recommendation.get('name')} — {recommendation.get('jobs_done')}/{recommendation.get('jobs_required')}건, "
                    f"{recommendation.get('cost_krw', 0):,}원, {recommendation.get('finish')} 완료, 품질 {recommendation.get('quality')}",
                    f"· 비교표: {draft['draft']}",
                    "· 외부로 나가는 행동은 없습니다. 전환은 직접 실행해 주세요.",
                ]
            )
        )

    # ------------------------------------------------------------------
    # verifier subagent
    # ------------------------------------------------------------------
    def _verifier_step(self, messages: list[BaseMessage]) -> AIMessage:
        hist = collect(messages)
        human = next(
            (m.content for m in messages if isinstance(m, HumanMessage) and isinstance(m.content, str)), ""
        )
        draft_match = re.search(r"drafts/[^\s]+\.md", human)
        program_match = re.search(r"programs/(PROG-\d+)\.json", human)
        if not draft_match or not program_match:
            return self._final("VERDICT: ISSUE: 검증할 파일 경로를 찾지 못했습니다.")
        draft_path, program_id = draft_match.group(0), program_match.group(1)

        paths = self._read_paths(hist)
        if f"/{draft_path}" not in paths:
            return self._calls([("read_file", {"file_path": "/" + draft_path})])
        if f"/programs/{program_id}.json" not in paths:
            return self._calls([("read_file", {"file_path": f"/programs/{program_id}.json"})])

        draft = _strip_header(self._read(hist, draft_path))
        program = _json_of(self._read(hist, "programs/"))
        deadline_date = str(program.get("deadline", ""))[:10]

        issues = []
        if deadline_date and deadline_date not in draft:
            issues.append(f"마감 날짜 {deadline_date} 누락")
        if "근거" not in draft:
            issues.append("근거 표기 없음")

        if "- [ ]" in draft or re.search(r"^\d+\. ", draft, re.M):
            actions = len(re.findall(r"- \[ \]|^\d+\. ", draft, re.M))
            if actions < 3:
                issues.append(f"실행 항목 {actions}개(3개 이상 필요)")
        elif "제목:" in draft[:80]:
            lines = [line for line in draft.splitlines() if line.strip()]
            if len(lines) < 6:
                issues.append("메일 본문이 너무 짧음")
        else:
            issues.append("초안 형식을 알아볼 수 없음")

        if issues:
            return self._final("VERDICT: ISSUE: " + ", ".join(issues))
        return self._final(
            f"VERDICT: OK — 마감 {deadline_date} 일치, 근거 표기 확인, 형식 확인."
        )

    # ------------------------------------------------------------------
    # critic subagent (adversarial gate before anything leaves)
    # ------------------------------------------------------------------
    def _critic_step(self, messages: list[BaseMessage]) -> AIMessage:
        hist = collect(messages)
        human = next(
            (m.content for m in messages if isinstance(m, HumanMessage) and isinstance(m.content, str)), ""
        )
        draft_match = re.search(r"drafts/[^\s]+\.md", human)
        program_match = re.search(r"programs/(PROG-\d+)\.json", human)
        if not draft_match or not program_match:
            return self._final("CRITIC: BLOCK: 검토할 파일 경로가 없어 외부 행동을 막습니다.")
        draft_path, program_id = draft_match.group(0), program_match.group(1)

        paths = self._read_paths(hist)
        needed = [
            (f"/{draft_path}", f"/{draft_path}"),
            (f"/programs/{program_id}.json", f"/programs/{program_id}.json"),
            ("/memory/learned_rules.json", "/memory/learned_rules.json"),
            ("/state/watch_state.json", "/state/watch_state.json"),
        ]
        missing = [{"file_path": path} for raw, path in needed if raw not in paths]
        if missing:
            return self._calls([("read_file", item) for item in missing])

        draft = _strip_header(self._read(hist, draft_path))
        program = _json_of(self._read(hist, "programs/"))
        learned = _json_of(self._read(hist, "learned_rules"))
        state = _json_of(self._read(hist, "watch_state"))
        report = critic.review(program)

        blocks: list[str] = []
        warns: list[str] = []

        if "근거" not in draft:
            blocks.append("초안에 근거 표기가 없다 — 증거 없는 외부 행동은 막는다")
        deadline = str(program.get("deadline", ""))[:10]
        if deadline and deadline not in draft:
            blocks.append(f"마감 {deadline}이 초안과 다르다({program['program_id']})")

        for finding in report["blocking"]:
            blocks.append(f"{finding['label']} — {finding['snippet']} [{finding['evidence']}]")
        for finding in report["warnings"]:
            line = f"{finding['label']} — {finding['snippet']} [{finding['evidence']}]"
            if "위험 경고" in draft:
                warns.append(line)
            else:
                blocks.append(f"위험 경고 누락: {line}")

        for hit in learning.match(learned, program, report["findings"]):
            blocks.append(f"학습된 규칙 {hit['rule']['id']} 위반 — {hit['why']}")

        duplicate = critic.duplicate_of(program, state.get(program_id))
        if duplicate:
            blocks.append(f"{duplicate['label']} — {duplicate['snippet']} [{duplicate['evidence']}]")

        if re.search(r"(가승인|선결제|결제)\s*에?\s*동의", draft):
            blocks.append("초안이 결제·가승인에 동의하는 문장을 포함한다")

        evidence = f"근거: {draft_path}, programs/{program_id}.json, memory/learned_rules.json, state/watch_state.json"
        if blocks:
            return self._final("CRITIC: BLOCK: " + " | ".join(blocks[:4]) + "\n" + evidence)
        if warns:
            return self._final("CRITIC: WARN: " + " | ".join(warns[:3]) + "\n" + evidence)
        return self._final(
            f"CRITIC: OK — 숨은 비용·자격 함정 없음(근거 {len(report['checked'])}개 확인), 학습 규칙 위반 없음. "
            f"" + evidence
        )

    # ------------------------------------------------------------------
    # user-facing text
    # ------------------------------------------------------------------
    def _silent_text(
        self,
        event: dict,
        program: dict,
        verdict: policy.Verdict,
        alternatives: dict | None = None,
    ) -> str:
        lines = [
            f"[미리] 조용히 넘어갑니다 · SILENT/{verdict.code}",
            f"· 이벤트: {event.get('subject', program.get('title', ''))}",
        ]
        lines += [f"· {reason}" for reason in verdict.reasons[:4]]
        if alternatives and alternatives.get("alternatives"):
            lines.append("· 대신 지금 조건에 맞는 것:")
            for item in alternatives["alternatives"]:
                lines.append(
                    f"   - {item['title']} (마감 {str(item['deadline'])[:10]}, {item['days_left']}일 남음, {item['score']}점)"
                )
        lines.append("· 기록: memory/action_log.jsonl")
        return "\n".join(lines)

    def _blocked_text(self, program: dict, verdict: policy.Verdict) -> str:
        lines = [
            f"[미리] 위험 게이트에서 막았습니다 · HOLD/{verdict.code}",
            f"· 공고: {program.get('title')} (상금 {_fmt_won(program.get('prize_krw'))})",
        ]
        lines += [f"· {reason}" for reason in verdict.reasons[:4]]
        lines.append("· 초안도 만들지 않았고, 외부로 나가는 행동도 없습니다.")
        return "\n".join(lines)

    def _hold_text(self, event: dict, program: dict, verdict: policy.Verdict) -> str:
        lines = [
            f"[미리] 보류했습니다 · HOLD/{verdict.code}",
            f"· 공고: {program.get('title')} (상금 {_fmt_won(program.get('prize_krw'))})",
        ]
        lines += [f"· {reason}" for reason in verdict.reasons[:3]]
        lines.append("· 초안은 만들지 않았습니다. 자격이 바뀌면 다시 판단합니다.")
        return "\n".join(lines)

    def _act_text(
        self,
        event: dict,
        program: dict,
        verdict: policy.Verdict,
        draft: dict,
        decision: str,
        send_record: ToolCallRecord | None,
        ext_draft: dict | None = None,
        critic_text: str | None = None,
        learned_note: str | None = None,
    ) -> str:
        lines = [
            f"[미리] 준비 완료 · {decision}/{verdict.code}",
            f"· 공고: {program.get('title')} (마감 {str(program.get('deadline'))[:16].replace('T', ' ')})",
            f"· 초안: {draft['draft']}",
        ]
        if ext_draft and ext_draft["draft"] != draft["draft"]:
            lines.append(f"· 보낼 메일 초안: {ext_draft['draft']}")
        if decision == "SENT" and send_record is not None:
            outbox = json.loads(send_record.content).get("outbox", "outbox/sent/")
            lines.append(f"· 승인 후 전송: {outbox} → {verdict.external['target']}")
        elif decision == "REJECTED":
            line = "· 전송은 승인되지 않아 실행하지 않았습니다. 초안은 그대로 두었습니다."
            if learned_note:
                line = f"· 승인되지 않아 전송하지 않았고, {learned_note}"
                learned_note = None
            lines.append(line)
        else:
            lines.append("· 외부 전송 없이 초안만 준비했습니다.")
        lines += [f"· 근거: {reason}" for reason in verdict.reasons[:1]]
        lines += [f"· {warning}" for warning in verdict.warnings[:2]]
        if critic_text and "CRITIC: WARN" in critic_text:
            lines.append("· 비평 게이트: 경고 있음(초안에 근거와 함께 표시)")
        elif critic_text and "CRITIC: OK" in critic_text:
            lines.append("· 비평 게이트: 통과(숨은 비용·자격 함정 없음)")
        if learned_note:
            lines.append(f"· {learned_note}")
        if verdict.deferred_until:
            lines.append(f"· 알림은 {verdict.deferred_until}에 보냅니다.")
        return "\n".join(lines)


def build_live_model(spec: str):
    """Build a hosted model for live mode; requires that provider's API key."""
    from langchain.chat_models import init_chat_model

    return init_chat_model(spec)
