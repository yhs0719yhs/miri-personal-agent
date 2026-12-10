"""Decision policy for the agent.

The policy is deliberately separated from the graph and from the tools:

* tools only report **facts** (what the notice says, whether the user qualifies,
  what was already handled),
* this module turns facts into a **verdict** (act / hold / stay silent),
* the Deep Agents graph decides **how** to carry the verdict out.

Because it is a pure function of facts + preferences, the same event produces a
different verdict when the user's preference file changes — that is the
personalisation the hackathon asks for (trace T05).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from . import critic, learning

ACT = "ACT"
SILENT = "SILENT"
HOLD = "HOLD"


@dataclass
class Verdict:
    action: str
    code: str
    reasons: list[str] = field(default_factory=list)
    priority: int = 0
    priority_breakdown: dict[str, int] = field(default_factory=dict)
    deferred_until: str | None = None
    draft_kind: str | None = None
    external: dict | None = None
    warnings: list[str] = field(default_factory=list)
    applied_rules: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "action": self.action,
            "code": self.code,
            "reasons": self.reasons,
            "priority": self.priority,
            "priority_breakdown": self.priority_breakdown,
            "deferred_until": self.deferred_until,
            "draft_kind": self.draft_kind,
            "external": self.external,
            "warnings": self.warnings,
            "applied_rules": self.applied_rules,
        }


def days_left(deadline: str, now: datetime) -> float:
    return (datetime.fromisoformat(deadline) - now).total_seconds() / 86400


def _parse_hhmm(value: str) -> time:
    hour, minute = value.split(":")
    return time(int(hour), int(minute))


def in_quiet_hours(now: datetime, prefs: dict) -> bool:
    window = (prefs.get("notify") or {}).get("quiet_hours")
    if not window or len(window) != 2:
        return False
    start, end = _parse_hhmm(window[0]), _parse_hhmm(window[1])
    current = now.time()
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def next_morning(now: datetime, prefs: dict) -> str:
    window = (prefs.get("notify") or {}).get("quiet_hours") or ["22:00", "07:00"]
    end = _parse_hhmm(window[1])
    target = now.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    if target <= now:
        target = target + timedelta(days=1)
    return target.isoformat(timespec="minutes")


def score_opportunity(program: dict, persona: dict, now: datetime) -> tuple[int, dict[str, int]]:
    """0-100 priority score: urgency, interest fit, prize size."""
    left = days_left(program["deadline"], now)
    urgency = 50 if left <= 3 else 40 if left <= 7 else 30 if left <= 10 else 20 if left <= 14 else 10

    interests = {i.lower() for i in persona.get("interests", [])}
    matches = len({t.lower() for t in program.get("tags", [])} & interests)
    fit = min(matches, 3) * 10

    prize = program.get("prize_krw") or 0
    money = 20 if prize >= 1_000_000 else 15 if prize >= 500_000 else 10 if prize >= 300_000 else 5 if prize else 0

    return urgency + fit + money, {"urgency": urgency, "interest_fit": fit, "prize": money, "interest_matches": matches}


def external_plan(program: dict, eligibility: dict, left: float, prefs: dict) -> dict | None:
    """What, if anything, has to leave the user's own space for this program."""
    if (prefs.get("drafting") or {}).get("external_send") == "never":
        return None
    submission = program.get("submission") or {}
    # 1) The submission itself is by e-mail and the deadline is close.
    if submission.get("method") == "email" and left <= 3 and submission.get("email"):
        return {
            "kind": "submission_email",
            "target": submission["email"],
            "why": f"접수 방식이 이메일이고 마감이 {left:.1f}일 남았습니다.",
        }
    # 2) A requirement is ambiguous, so the organiser has to be asked.
    if eligibility.get("unknown") and program.get("contact_email"):
        return {
            "kind": "organizer_email",
            "target": program["contact_email"],
            "why": "확인되지 않은 자격 항목: " + ", ".join(eligibility["unknown"]),
        }
    return None


def judge_opportunity(
    program: dict,
    persona: dict,
    prefs: dict,
    eligibility: dict,
    history: dict,
    now: datetime,
    risk: dict | None = None,
    learned: dict | None = None,
) -> Verdict:
    score, breakdown = score_opportunity(program, persona, now)
    left = days_left(program["deadline"], now)
    notify = prefs.get("notify") or {}
    opp = prefs.get("opportunity") or {}

    if history.get("duplicate"):
        return Verdict(
            SILENT,
            "NO_CHANGE",
            [
                f"이전에 알린 내용과 동일합니다(마지막 알림 {history.get('last_notified_at')}).",
                "새로 판단할 사실이 없어 알림을 만들지 않았습니다.",
            ],
            score,
            breakdown,
        )

    # 0) What the user already told us, in their own rejection words.
    rule_hits = learning.match(learned or {}, program, (risk or {}).get("findings") or [])
    if rule_hits:
        rule = rule_hits[0]["rule"]
        source = rule.get("source") or {}
        reasons = [
            f"학습된 규칙 {rule['id']}: {rule['text']}",
            f"걸린 이유: {rule_hits[0]['why']}",
        ]
        if source.get("rejection"):
            reasons.append(f"규칙을 만든 거절 사유: \"{source['rejection']}\"")
        reasons.append("같은 조건의 공고는 초안을 만들지 않고 조용히 넘어갑니다(대안만 제안).")
        verdict = Verdict(SILENT, "FILTERED", reasons, score, breakdown)
        verdict.applied_rules = [hit["rule"]["id"] for hit in rule_hits]
        return verdict

    # 0-1) Hidden money conditions: the critic's BLOCK stops the flow cold.
    if risk and risk.get("verdict") == critic.BLOCK:
        reasons = [
            f"[위험 경고] {f['label']}: {f['snippet']} ({f['evidence']})"
            for f in (risk.get("blocking") or [])[:3]
        ]
        reasons.append("증거가 있는 숨은 비용 조건이 확인되어 초안·외부 행동으로 넘어가지 않았습니다.")
        reasons.append("조건이 바뀌거나 사용자가 직접 확인하면 다시 판단합니다.")
        return Verdict(HOLD, "BLOCKED_RISK", reasons, score, breakdown)

    if not eligibility.get("eligible"):
        return Verdict(
            HOLD,
            "INELIGIBLE",
            ["자격 요건 불일치: " + ", ".join(eligibility.get("unmet", []))]
            + [f"확인 필요: {u}" for u in eligibility.get("unknown", [])],
            score,
            breakdown,
        )

    score_floor = int(opp.get("min_priority_score", 0))
    if left > int(notify.get("min_days_before_deadline", 365)):
        return Verdict(
            SILENT,
            "TOO_EARLY",
            [f"마감이 {left:.1f}일 남아 알림 기준({notify.get('min_days_before_deadline')}일)보다 이릅니다."],
            score,
            breakdown,
        )
    if (program.get("prize_krw") or 0) < int(opp.get("min_prize_krw", 0)):
        return Verdict(
            SILENT,
            "BELOW_PRIZE_FLOOR",
            [
                f"상금 {program.get('prize_krw', 0):,}원이 사용자가 정한 하한 "
                f"{int(opp['min_prize_krw']):,}원보다 낮습니다."
            ],
            score,
            breakdown,
        )
    if score < score_floor:
        return Verdict(
            SILENT,
            "LOW_PRIORITY",
            [f"우선순위 {score}점이 하한 {score_floor}점보다 낮습니다."],
            score,
            breakdown,
        )

    reasons = [
        f"마감까지 {left:.1f}일, 우선순위 {score}점(긴급도 {breakdown['urgency']} + 관심일치 {breakdown['interest_fit']} + 상금 {breakdown['prize']}).",
        "자격 요건 충족: " + ", ".join(eligibility.get("matched", [])),
    ]
    if risk:
        if risk.get("verdict") == critic.OK:
            reasons.append(f"비평 게이트: 위험 신호 없음 — {len(risk.get('checked') or [])}개 근거를 확인했습니다.")
        else:
            reasons.append(
                f"비평 게이트: 위험 경고 {len(risk.get('warnings') or [])}건 — 초안과 승인 카드에 근거와 함께 표시합니다."
            )
    if history.get("changed_fields"):
        diff = ", ".join(f"{d['field']} {d['before']} → {d['after']}" for d in history["changed_fields"])
        reasons.insert(0, f"이전 알림 이후 바뀐 내용: {diff}")

    verdict = Verdict(ACT, "CHANGED" if history.get("changed_fields") else "READY", reasons, score, breakdown)
    verdict.draft_kind = "application_checklist"
    verdict.external = external_plan(program, eligibility, left, prefs)
    verdict.warnings = critic.render_warning((risk or {}).get("warnings") or [])

    if in_quiet_hours(now, prefs):
        verdict.deferred_until = next_morning(now, prefs)
        verdict.reasons.append(
            f"조용한 시간({notify.get('quiet_hours')})이라 알림은 {verdict.deferred_until}로 미루고 초안만 준비합니다."
        )
    return verdict


def judge_incident(incident: dict, prefs: dict, now: datetime) -> Verdict:
    infra = prefs.get("infra") or {}
    hours = float(incident.get("projected_exhaustion_hours") or 10**6)
    charge = int(incident.get("monthly_charge_if_exhausted_krw") or 0)
    limit = int(infra.get("budget_alert_krw", 0))

    if hours > float(infra.get("alert_within_hours", 72)):
        return Verdict(
            SILENT,
            "NOT_URGENT",
            [f"영향까지 {hours:.0f}시간 남아 알림 기준({infra.get('alert_within_hours')}시간)보다 여유가 있습니다."],
        )
    if charge < limit:
        return Verdict(
            SILENT,
            "BELOW_BUDGET_RISK",
            [f"예상 청구 {charge:,}원이 알림 기준 {limit:,}원보다 작습니다."],
        )
    return Verdict(
        ACT,
        "COST_RISK",
        [
            f"{hours:.0f}시간 안에 크레딧이 소진될 것으로 예상됩니다.",
            f"소진 시 예상 청구 {charge:,}원 (이번 달 목표 0원).",
            f"영향 서비스 {len(incident.get('affected_apps', []))}개, 회피 옵션 {len(incident.get('options', []))}개 확인.",
        ],
        draft_kind="cost_plan",
    )


def judge_capacity(capacity: dict, plan: dict, prefs: dict, now: datetime) -> Verdict:
    """Did the queue delay / balance drop / deadline move break the current plan?

    If the plan the user is already running still finishes everything inside the
    deadline and the remaining budget, nothing is worth saying (SILENT). If it
    does not, the re-planner has a comparison table ready (REPLAN).
    """
    recommendation = plan.get("recommendation")
    if not recommendation:
        return Verdict(
            HOLD,
            "NO_FEASIBLE_OPTION",
            [
                "남은 예산과 마감 안에 끝낼 수 있는 옵션이 없습니다.",
                f"필요 {plan.get('jobs_required')}건 · 잔여 예산 {plan.get('budget_remaining_krw', 0):,}원 · "
                f"마감까지 {plan.get('minutes_left', 0) / 60:.1f}시간.",
            ],
        )

    current_ok = bool(plan.get("current_plan_ok")) and recommendation["name"] == plan.get("current_plan")
    if current_ok and recommendation["coverage"] >= 1.0:
        return Verdict(
            SILENT,
            "NO_CHANGE",
            [
                f"지금 계획({plan.get('current_plan')})이 마감과 잔여 예산 안에서 전량 처리 가능합니다.",
                "바꿀 이유가 없어 아무것도 만들지 않았습니다.",
            ],
        )

    current = next((row for row in plan["rows"] if row["name"] == plan.get("current_plan")), None)
    blockers = []
    if current:
        if not current["meets_deadline"]:
            blockers.append(f"마감 초과({current['finish']} 완료 예정)")
        if current["coverage"] < 1.0:
            blockers.append(f"{current['jobs_done']}/{current['jobs_required']}건만 처리 가능")
    reasons = [
        f"기존 계획({plan.get('current_plan')}) 붕괴: " + (", ".join(blockers) if blockers else "제약 위반")
        + f" · 잔여 예산 {plan.get('budget_remaining_krw', 0):,}원 · 마감까지 {plan.get('minutes_left', 0) / 60:.1f}시간.",
        f"재계산 추천: {recommendation['name']} — {recommendation['jobs_done']}/{recommendation['jobs_required']}건, "
        f"{recommendation['cost_krw']:,}원, {recommendation['finish']} 완료, 품질 {recommendation['quality']}.",
    ]
    fallback = plan.get("fallback")
    if fallback:
        reasons.append(f"남은 {fallback['jobs_left']}건은 {fallback['use']}로 넘깁니다.")
    verdict = Verdict(ACT, "REPLAN", reasons, draft_kind="budget_replan")
    return verdict
