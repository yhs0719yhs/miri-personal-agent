"""Learning from a rejection.

A rejection is not just "no". When the user writes *why*, that reason is a
durable preference about a whole class of offers, and the agent should stop
proposing that class — not just this one program.

Flow:

    승인 게이트에서 거절 + 사유
        → from_rejection(): 사유 → 규칙(learned rule)
        → merge(): memory/learned_rules.json 에 저장 (id 부여, 중복 제거)
        → 다음 이벤트: get_learned_rules 도구로 읽고
        → match(): 이 공고가 걸리는지 판정
        → FILTERED (침묵) 또는 대안 제안

The rules live in their own file, separate from the user's hand-written
``preferences.yaml``: the user's file is what they said, this file is what the
agent learned from them, and keeping them apart makes both auditable.
"""

from __future__ import annotations

import re
from datetime import datetime

FEE_TRIGGERS = [
    "가승인",
    "임시 승인",
    "임시승인",
    "선결제",
    "보증금",
    "카드 등록",
    "카드등록",
    "자동 결제",
    "자동결제",
    "pre-auth",
    "preauth",
    "deposit",
]
OFFLINE_TRIGGERS = ["오프라인", "현장", "출석", "방문", "대면", "부산"]
PRIZE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(백만|만)\s*원")

FEE_MATCH_TOKENS = ["가승인", "임시 승인", "선결제", "보증금", "deposit", "카드 등록", "자동 결제", "auto-renew", "참가비", "이용료"]


def won_from_text(text: str) -> int | None:
    match = PRIZE_RE.search(text)
    if not match:
        return None
    value = float(match.group(1))
    return int(value * (1_000_000 if match.group(2) == "백만" else 10_000))


def from_rejection(reason: str, now: datetime, event_id: str = "", program_id: str = "") -> list[dict]:
    """Turn one rejection sentence into zero or more durable rules."""
    rules: list[dict] = []
    if any(trigger in reason for trigger in FEE_TRIGGERS):
        rules.append(
            {
                "kind": "forbid_fee_trap",
                "match": FEE_MATCH_TOKENS,
                "text": "가승인·선결제·카드 등록이 필요한 공고는 제안하지 않기",
            }
        )
    if any(trigger in reason for trigger in OFFLINE_TRIGGERS):
        rules.append(
            {
                "kind": "forbid_offline",
                "match": ["offline"],
                "text": "오프라인 참석이 필요한 공고는 제안하지 않기",
            }
        )
    floor = won_from_text(reason)
    if floor:
        rules.append(
            {
                "kind": "min_prize",
                "value": floor,
                "match": [],
                "text": f"상금 {floor:,}원 미만 공고는 제안하지 않기",
            }
        )

    source = {"event_id": event_id, "program_id": program_id, "rejection": reason}
    for rule in rules:
        rule["learned_at"] = now.isoformat(timespec="minutes")
        rule["source"] = dict(source)
    return rules


def empty() -> dict:
    return {"version": 1, "rules": []}


def merge(data: dict, new_rules: list[dict]) -> list[dict]:
    """Append rules that are not already known; give each a stable id."""
    rules = data.setdefault("rules", [])
    added: list[dict] = []
    for rule in new_rules:
        key = (rule["kind"], rule.get("value"))
        if any((known["kind"], known.get("value")) == key for known in rules):
            continue
        rule = dict(rule)
        rule["id"] = f"LR-{len(rules) + 1:03d}"
        rule["hit_count"] = 0
        rules.append(rule)
        added.append(rule)
    return added


def match(rules: dict, program: dict, findings: list[dict] | None = None) -> list[dict]:
    """Which learned rules this program violates, and why."""
    hits: list[dict] = []
    for rule in rules.get("rules") or []:
        kind = rule.get("kind")
        if kind == "forbid_fee_trap" and findings:
            labels = "; ".join(f"{f['label']} ({f['field']})" for f in findings)
            hits.append({"rule": rule, "why": f"이 공고에 비용·결제 조건이 있습니다 — {labels}"})
        elif kind == "forbid_offline" and (program.get("requirements") or {}).get("online") is False:
            hits.append({"rule": rule, "why": "이 공고는 오프라인 참석이 필수입니다."})
        elif kind == "min_prize" and (program.get("prize_krw") or 0) < int(rule.get("value") or 0):
            hits.append(
                {
                    "rule": rule,
                    "why": f"상금 {(program.get('prize_krw') or 0):,}원 < 학습된 하한 {int(rule['value']):,}원",
                }
            )
    return hits


def bump(rules: dict, rule_ids: list[str]) -> None:
    for rule in rules.get("rules") or []:
        if rule.get("id") in rule_ids:
            rule["hit_count"] = int(rule.get("hit_count") or 0) + 1
