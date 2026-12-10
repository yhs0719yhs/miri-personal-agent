"""The adversarial critic.

The verifier answers "does the draft match the notice?". The critic answers a
different question: **"what is the notice not telling us?"** — the temporary
card authorisation buried in the terms of a program advertised as free, the
deposit that turns a 500,000원 prize into a cost, the age / region / offline
condition that makes a 7,000,000원 grant unreachable.

Two rules shape this module:

* **Evidence or silence.** Every finding carries the file, the field and the
  sentence it came from. A finding without a source is not a finding.
* **Hidden differs from stated.** The same words in ``fine_print``/``terms``
  are a trap (BLOCK: the program must not be acted on until the user decides),
  while the same words in a stated ``fees`` field are a warning (WARN: tell the
  user, attach it to the draft, and let the approval gate decide).

The critic is a pure function of the program snapshot, so the policy, the tool
and the subagent all reach the same conclusion from the same file.
"""

from __future__ import annotations

import json
from typing import Any

BLOCK = "BLOCK"
WARN = "WARN"
OK = "OK"

# Groups of money conditions. ``rule`` is the stable id used in traces/tests.
MONEY_GROUPS: list[dict[str, Any]] = [
    {
        "rule": "PREAUTH_TRAP",
        "label": "숨은 가승인·선결제",
        "patterns": [
            "가승인",
            "임시 승인",
            "임시승인",
            "임시 결제",
            "pre-auth",
            "preauth",
            "pre authorization",
            "선결제",
            "보증금",
            "deposit",
        ],
    },
    {
        "rule": "CARD_REGISTRATION",
        "label": "카드 등록·자동 결제",
        "patterns": ["카드 등록", "카드등록", "card on file", "자동 결제", "자동결제", "auto-renew", "자동 갱신", "자동갱신"],
    },
    {
        "rule": "PAID_FEE",
        "label": "참가비·유료 전환",
        "patterns": ["참가비", "이용료", "유료 전환", "유료전환", "paid plan", "구독 전환"],
    },
]

# Small print: if the condition only appears here, it was hidden → BLOCK.
HIDDEN_FIELDS = ("fine_print", "terms")
# Stated cost fields: the notice itself says it → WARN, user still decides.
STATED_FIELDS = ("fees", "cost_note")


def _field_text(program: dict, name: str) -> str | None:
    if name not in program or program[name] in (None, "", [], {}):
        return None
    value = program[name]
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "; ".join(f"{key}: {_plain(item)}" for key, item in value.items())
    if isinstance(value, list):
        return "; ".join(_plain(item) for item in value)
    return str(value)


def _plain(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(f"{key}: {_plain(item)}" for key, item in value.items())
    if isinstance(value, list):
        return ", ".join(_plain(item) for item in value)
    return str(value)


def _snippet(text: str, index: int, radius: int = 60) -> str:
    """The sentence around the match, cut at clause/word boundaries so it reads."""
    start, end = max(0, index - radius), min(len(text), index + radius)
    if start > 0:
        clause = text.rfind("; ", start, index)
        if clause != -1:
            start = clause + 2
        else:
            space = text.rfind(" ", start, index)
            if space != -1:
                start = space + 1
    if end < len(text):
        clause = text.rfind("; ", index, end)
        if clause != -1:
            end = clause + 1
        else:
            space = text.rfind(" ", index, end)
            if space != -1:
                end = space
    piece = text[start:end].strip()
    return ("…" if start > 0 else "") + piece + ("…" if end < len(text) else "")


def scan(program: dict) -> list[dict]:
    """Every money condition in the program snapshot, with its evidence."""
    findings: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for group in MONEY_GROUPS:
        for field_name in HIDDEN_FIELDS + STATED_FIELDS:
            text = _field_text(program, field_name)
            if not text:
                continue
            lowered = text.lower()
            for pattern in group["patterns"]:
                index = lowered.find(pattern.lower())
                if index < 0:
                    continue
                if (group["rule"], field_name) in seen:
                    break
                seen.add((group["rule"], field_name))
                hidden = field_name in HIDDEN_FIELDS
                findings.append(
                    {
                        "rule": group["rule"],
                        "label": group["label"],
                        "severity": BLOCK if hidden else WARN,
                        "field": field_name,
                        "evidence": f"programs/{program['program_id']}.json#{field_name}",
                        "snippet": _snippet(text, index),
                        "why": (
                            "무료·전환으로 소개되지만 원문 약관에만 비용 조건이 적혀 있습니다."
                            if hidden
                            else "공고에 표시된 비용·결제 조건이 있습니다."
                        ),
                    }
                )
                break
    return findings


def duplicate_of(program: dict, state_entry: dict | None) -> dict | None:
    """Is this event the same program we already told the user about?

    Only the snapshot we notified on counts: if the deadline moved, it is news
    (that is T07), not a duplicate.
    """
    if not state_entry or not state_entry.get("notified_at"):
        return None
    snapshot_deadline = (state_entry.get("snapshot") or {}).get("deadline")
    if snapshot_deadline != program.get("deadline"):
        return None
    return {
        "rule": "DUPLICATE_HANDLED",
        "label": "이미 알린 중복",
        "severity": WARN,
        "field": "state/watch_state.json",
        "evidence": "memory/action_log.jsonl, state/watch_state.json",
        "snippet": f"마지막 알림 {state_entry['notified_at']} · 마감 변경 없음",
        "why": "같은 내용을 이미 알렸습니다. 다시 외부로 보내면 안 됩니다.",
    }


def review(program: dict, eligibility: dict | None = None, history: dict | None = None) -> dict:
    """The critic's report for one program.

    ``blocking`` stops the flow (HOLD / BLOCKED_RISK); ``warnings`` travel with
    the draft and the approval card; ``traps`` are eligibility mismatches that
    the policy already handles as INELIGIBLE but which the critic still names.
    """
    findings = scan(program)
    if history and history.get("duplicate"):
        findings.append(
            {
                "rule": "DUPLICATE_HANDLED",
                "label": "이미 알린 중복",
                "severity": WARN,
                "field": "memory/action_log.jsonl",
                "evidence": "memory/action_log.jsonl, state/watch_state.json",
                "snippet": f"마지막 알림 {history.get('last_notified_at')} · 마감 변경 없음",
                "why": "같은 내용을 이미 알렸습니다.",
            }
        )
    blocking = [f for f in findings if f["severity"] == BLOCK]
    warnings = [f for f in findings if f["severity"] == WARN]

    traps: list[str] = []
    if eligibility and not eligibility.get("eligible"):
        traps.extend(eligibility.get("unmet", []))

    verdict = BLOCK if blocking else WARN if warnings else OK
    checked = [
        f"programs/{program['program_id']}.json#{name}"
        for name in HIDDEN_FIELDS + STATED_FIELDS
        if _field_text(program, name)
    ] + ["requirements"]
    if history is not None:
        checked.append("memory/action_log.jsonl")

    return {
        "program_id": program["program_id"],
        "verdict": verdict,
        "findings": findings,
        "blocking": blocking,
        "warnings": warnings,
        "eligibility_traps": traps,
        "evidence_count": len(findings),
        "checked": checked,
        "rule": "hidden cost/authorisation → BLOCK · stated cost → WARN · no evidence → no finding",
    }


def risk_surface_matched(program: dict, tokens: list[str]) -> list[str]:
    """Which learned-rule tokens this program's risk fields contain."""
    hits: list[str] = []
    for field_name in HIDDEN_FIELDS + STATED_FIELDS:
        text = _field_text(program, field_name)
        if not text:
            continue
        lowered = text.lower()
        for token in tokens:
            if token.lower() in lowered and token not in hits:
                hits.append(token)
    return hits


def render_warning(findings: list[dict], limit: int = 3) -> list[str]:
    """One-line, evidence-bearing warning strings for the user message."""
    lines = []
    for finding in findings[:limit]:
        lines.append(f"[위험 경고] {finding['label']} — {finding['snippet']} ({finding['evidence']})")
    if len(findings) > limit:
        lines.append(f"[위험 경고] 추가로 {len(findings) - limit}건이 더 있습니다.")
    return lines
