"""Budget & latency re-planner.

A queue gets longer, a credit balance drops, a deadline moves. The question is
never "which option is cheapest?" but **"which option still finishes the job
before the deadline without going over the money that is left, and what do I
give up for it?"**

``plan()`` answers that from numbers only:

* for every option, how many of the required jobs it can actually finish
  (budget cap × time cap, whichever binds first),
* what that costs, when it finishes, whether it meets the deadline,
* a score = quality × coverage, so "finish everything at low quality" and
  "finish three quarters at high quality" compare on one line,
* a recommendation plus the trade-off it accepts and the fallback for the
  remainder.

The comparison table the user sees is rendered from the same dict, so every
cell in it can be traced back to the capacity file.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any


def _finish(now: datetime, minutes: float) -> str:
    return (now + timedelta(minutes=max(minutes, 0))).strftime("%m-%d %H:%M")


def _evaluate(option: dict, jobs_required: int, budget: int, minutes_left: float) -> dict:
    unit = max(int(option.get("cost_per_job_krw") or 0), 0)
    latency = float(option.get("latency_s_per_job") or 1)
    parallel = max(int(option.get("parallel") or 1), 1)
    delay = float(option.get("queue_delay_min") or 0)
    quality = float(option.get("quality") or 0)
    cap_jobs = int(option.get("jobs_override") or jobs_required)

    affordable = budget // unit if unit else cap_jobs
    time_window = minutes_left - delay
    time_cap = int(time_window * parallel * 60 // latency) if time_window > 0 else 0

    done = max(0, min(cap_jobs, affordable, time_cap))
    minutes = delay + (done * latency / 60 / parallel if done else 0)
    cost = done * unit
    coverage = done / jobs_required if jobs_required else 0.0

    return {
        "name": option["name"],
        "note": option.get("note", ""),
        "jobs_done": done,
        "jobs_required": jobs_required,
        "coverage": round(coverage, 3),
        "cost_krw": cost,
        "minutes": round(minutes, 1),
        "finish": "",  # filled by plan(), which knows the clock
        "meets_deadline": minutes <= minutes_left and done > 0,
        "within_budget": cost <= budget,
        "quality": round(quality, 2),
        "score": round(quality * coverage, 3),
        "feasible": done > 0 and minutes <= minutes_left,
        "blocked_by": (
            "예산" if affordable < min(cap_jobs, time_cap) else "마감" if time_cap < cap_jobs else None
        ),
    }


def plan(capacity: dict, now: datetime) -> dict:
    deadline = datetime.fromisoformat(capacity["deadline"])
    minutes_left = max((deadline - now).total_seconds() / 60, 0)
    jobs_required = int(capacity.get("jobs_required") or 1)
    budget = int(capacity.get("budget_remaining_krw") or 0)

    rows = []
    for option in capacity.get("options", []):
        row = _evaluate(option, jobs_required, budget, minutes_left)
        row["finish"] = _finish(now, row["minutes"])
        rows.append(row)

    feasible = [row for row in rows if row["feasible"]]
    ranked = sorted(feasible, key=lambda r: (-r["score"], r["cost_krw"]))
    recommendation = ranked[0] if ranked else None

    current_name = capacity.get("current_plan")
    current = next((row for row in rows if row["name"] == current_name), None)
    current_ok = bool(current and current["feasible"] and current["coverage"] >= 1.0)

    remainder = (recommendation["jobs_required"] - recommendation["jobs_done"]) if recommendation else jobs_required
    fallback = None
    if remainder > 0:
        others = [row for row in ranked[1:] if row["jobs_done"] > 0]
        fallback = {
            "jobs_left": remainder,
            "use": others[0]["name"] if others else "다음 야간 배치",
            "why": "이번 마감 안에는 다 끝나지 않으므로 남은 건은 다음 창으로 넘깁니다.",
        }

    return {
        "capacity_id": capacity["capacity_id"],
        "service": capacity.get("service"),
        "context": capacity.get("context"),
        "now": now.isoformat(timespec="minutes"),
        "deadline": capacity["deadline"],
        "minutes_left": round(minutes_left, 1),
        "jobs_required": jobs_required,
        "budget_remaining_krw": budget,
        "rows": rows,
        "recommendation": recommendation,
        "current_plan": current_name,
        "current_plan_ok": current_ok,
        "fallback": fallback,
        "constraints": {
            "deadline_met_by": [row["name"] for row in rows if row["meets_deadline"]],
            "budget_kept_by": [row["name"] for row in rows if row["within_budget"]],
        },
    }
