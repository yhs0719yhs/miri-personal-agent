"""Rendering of the artefacts the agent hands to the user.

A draft is the "바로 쓸 수 있는 결과" the hackathon asks for: something the user
can copy, send or read without rewriting it. Each renderer takes verified facts
only, so every number in a draft can be traced back to a source file.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any


def _left_label(deadline: str, now: datetime) -> str:
    delta = datetime.fromisoformat(deadline) - now
    hours = delta.total_seconds() / 3600
    if hours < 0:
        return "마감 지남"
    if hours < 48:
        return f"{hours:.0f}시간 남음"
    return f"{hours / 24:.1f}일 남음"


def _footer(program: dict, now: datetime) -> str:
    return (
        "\n---\n"
        f"근거: `programs/{program['program_id']}.json` · 확인 시각 {now.isoformat(timespec='minutes')}\n"
        f"출처: {program.get('url', '')}\n"
        f"문의: {program.get('contact_email', '')}\n"
    )


def application_checklist(
    program: dict,
    persona: dict,
    eligibility: dict,
    history: dict,
    now: datetime,
    risk: dict | None = None,
) -> tuple[str, str]:
    deadline = program["deadline"]
    materials = (program.get("submission") or {}).get("materials") or []
    unmet = eligibility.get("unmet") or []
    unknown = eligibility.get("unknown") or []

    lines = [
        f"# {program['title']} — 제출 준비표",
        "",
        f"- 주최: {program.get('organizer', '')}",
        f"- 마감: {deadline.replace('T', ' ')[:16]} ({_left_label(deadline, now)})",
        f"- 상금: {(program.get('prize_krw') or 0):,}원",
        f"- 접수 방법: {(program.get('submission') or {}).get('method', '')}",
    ]
    if history.get("priority_note"):
        lines.append(f"- 우선순위: {history['priority_note']}")
    lines += [
        "",
        "## 1. 지금 바로 할 일",
        "",
    ]
    todo = [
        f"제출물 초안 작성: {m}" for m in materials[:2]
    ] or ["제출물 목록을 주최측에 확인"]
    todo.append("접수 링크를 열어 계정·양식 확인" if (program.get("submission") or {}).get("method") == "form" else "접수 메일 주소 확인")
    if unknown:
        todo.append(f"주최측 문의: {', '.join(unknown)}")
    if any("보호자" in m for m in materials) or "guardian_consent_required" in unknown:
        todo.append("보호자 동의서 서명 받기")
    for idx, item in enumerate(todo, 1):
        lines.append(f"{idx}. [ ] {item}")

    lines += ["", "## 2. 제출물 체크리스트", ""]
    for material in materials:
        lines.append(f"- [ ] {material}")

    lines += ["", "## 3. 자격 확인", ""]
    for item in eligibility.get("matched", []):
        lines.append(f"- ✅ {item}")
    for item in unmet:
        lines.append(f"- ❌ {item}")
    for item in unknown:
        lines.append(f"- ❓ {item} (확인 필요)")

    if history.get("changed_fields"):
        lines += ["", "## 4. 지난 알림 이후 바뀐 점", ""]
        for change in history["changed_fields"]:
            lines.append(f"- {change['field']}: {change['before']} → {change['after']}")

    findings = (risk or {}).get("findings") or []
    if findings:
        lines += ["", "## 위험 경고 (비평 게이트)", ""]
        for finding in findings:
            lines.append(f"- **[{finding['severity']}] {finding['label']}** — {finding['snippet']}")
            lines.append(f"  - 근거: `{finding['evidence']}`")
        lines.append("- 결제·가승인 조건은 제출 전에 주최측에 직접 확인하세요. 확인 없이는 결제하지 않습니다.")

    lines.append(_footer(program, now))
    summary = f"{program['title']} 제출 준비표 ({_left_label(deadline, now)})"
    return summary, "\n".join(lines)


def organizer_email(
    program: dict,
    persona: dict,
    eligibility: dict,
    now: datetime,
    risk: dict | None = None,
) -> tuple[str, str]:
    unknown = eligibility.get("unknown") or ["자격 요건"]
    subject = f"[문의] {program['title']} 참가 자격 확인"
    findings = (risk or {}).get("findings") or []
    extra = [f"- 비용 조건: {f['label']} ({f['field']})" for f in findings]
    body = [
        f"제목: {subject}",
        "",
        f"안녕하세요, {program['title']}에 관심 있는 참가자입니다.",
        "",
        f"공고의 참가 자격 중 아래 항목이 명확하지 않아 확인드립니다.",
        *[f"- {item}" for item in unknown],
        *(["", "[위험 경고] 공고에 적힌 비용·결제 조건도 함께 확인 부탁드립니다.", *extra] if extra else []),
        "",
        f"제 상황은 만 {persona['age']}세, 1인 참가, 온라인 참가 가능입니다.",
        "위 조건으로 참가가 가능한지, 추가로 준비해야 할 서류가 있는지 알려주시면 감사하겠습니다.",
        "",
        f"마감({program['deadline'][:10]}) 전에 회신 주시면 바로 준비하겠습니다.",
        "",
        "감사합니다.",
        "",
        "---",
        f"근거: programs/{program['program_id']}.json · 확인 시각 {now.isoformat(timespec='minutes')}",
    ]
    return subject, "\n".join(body)


def submission_email(program: dict, persona: dict, now: datetime) -> tuple[str, str]:
    materials = (program.get("submission") or {}).get("materials") or []
    subject = f"[제출] {program['title']} — 참가 신청"
    body = [
        f"제목: {subject}",
        "",
        "안녕하세요, 아래와 같이 참가 신청서를 제출합니다.",
        "",
        f"- 작품명: {program['title']} 참가작",
        f"- 참가자: {persona['display_name']} (1인 참가)",
        f"- 제출물: {', '.join(materials)}",
        f"- 공고상 마감: {program['deadline'][:10]} {program['deadline'][11:16]}",
        "",
        "첨부/링크로 제출물을 함께 보냈습니다. 확인 부탁드립니다.",
        "",
        "감사합니다.",
        "",
        "---",
        f"근거: programs/{program['program_id']}.json · 확인 시각 {now.isoformat(timespec='minutes')}",
    ]
    return subject, "\n".join(body)


def cost_plan(incident: dict, prefs: dict, now: datetime) -> tuple[str, str]:
    apps = incident.get("affected_apps", [])
    lines = [
        f"# {incident['service']} 크레딧 소진 대응 계획",
        "",
        f"- 현재 사용량: {incident['credit_used_pct']}% ({incident['credit_total_krw']:,}원 한도)",
        f"- 소진 예상: 약 {incident['projected_exhaustion_hours']}시간 후",
        f"- 소진 시 예상 청구: {incident['monthly_charge_if_exhausted_krw']:,}원",
        f"- 사용자 기준: 이번 달 인프라 지출 {(prefs.get('infra') or {}).get('budget_alert_krw', 0):,}원 초과 시 알림",
        "",
        "## 영향 서비스",
        "",
        "| 서비스 | 종류 | 마지막 사용 | 메모 |",
        "| --- | --- | --- | --- |",
    ]
    for app in apps:
        lines.append(f"| {app['name']} | {app['kind']} | {app['last_traffic']} | {app['note']} |")
    lines += ["", "## 지금 할 수 있는 조치 (절감 예상 순)", ""]
    for idx, option in enumerate(incident.get("options", []), 1):
        lines.append(f"{idx}. [ ] {option}")
    lines += [
        "",
        "## 되돌리기",
        "",
        "- 중지한 서비스는 대시보드에서 다시 시작할 수 있습니다(데이터는 유지).",
        "- 크론 주기는 원래 값으로 되돌리는 명령을 함께 기록해 두세요.",
        "",
        "---",
        f"근거: `incidents/{incident['incident_id']}.json` · 확인 시각 {now.isoformat(timespec='minutes')}",
    ]
    return f"{incident['service']} 크레딧 대응 계획", "\n".join(lines)


def budget_replan(capacity: dict, plan: dict, now: datetime) -> tuple[str, str]:
    """비용·시간·성능 대안 비교표 + 추천 이유."""
    rec = plan.get("recommendation") or {}
    rows = plan.get("rows") or []
    lines = [
        f"# {capacity.get('service', '배치 작업')} 재계획 — 대기열 지연·잔액 변화 반영",
        "",
        f"- 작업: {plan.get('context', '')}",
        f"- 필요 작업량: {plan.get('jobs_required')}건",
        f"- 마감: {plan['deadline'].replace('T', ' ')[:16]} (남은 {plan.get('minutes_left', 0) / 60:.1f}시간)",
        f"- 남은 예산(선불 크레딧): {plan.get('budget_remaining_krw', 0):,}원",
        f"- 기존 계획: {plan.get('current_plan', '')}",
        "",
        "## 대안 비교 (자동 재계산)",
        "",
        "| 옵션 | 처리 | 총비용 | 완료 예정 | 시간 내 | 예산 내 | 품질 | 판정 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        if rec and row["name"] == rec["name"]:
            verdict = "✅ 추천"
        elif row["coverage"] >= 1.0 and row["feasible"]:
            verdict = "가능"
        elif row["feasible"]:
            verdict = "부분"
        else:
            verdict = "불가"
        lines.append(
            "| {name} | {done}/{req}건 ({cov:.0%}) | {cost:,}원 | {finish} | {time} | {budget} | {quality} | {verdict} |".format(
                name=row["name"],
                done=row["jobs_done"],
                req=row["jobs_required"],
                cov=row["coverage"],
                cost=row["cost_krw"],
                finish=row["finish"],
                time="✅" if row["meets_deadline"] else "❌",
                budget="✅" if row["within_budget"] else "❌",
                quality=f"{row['quality']:.2f}",
                verdict=verdict,
            )
        )

    if rec:
        lines += [
            "",
            f"## 추천: {rec['name']}",
            "",
            f"- **이유**: 마감 전에 끝나고 예산 안에 들어오는 조합 중 품질×처리량 점수가 가장 높습니다 "
            f"({rec['score']:.3f} = 품질 {rec['quality']:.2f} × 처리 {rec['coverage']:.0%}).",
            f"- **숫자**: {rec['jobs_done']}건 · {rec['cost_krw']:,}원 · {rec['finish']} 완료 예정 "
            f"(잔여 {plan.get('budget_remaining_krw', 0) - rec['cost_krw']:,}원).",
        ]
        if rec.get("blocked_by"):
            lines.append(f"- **막힌 제약**: {rec['blocked_by']} — 이 조건 때문에 전량 처리는 불가합니다.")
        if rec["coverage"] < 1.0:
            lines.append(f"- **포기하는 것**: {rec['jobs_required'] - rec['jobs_done']}건 미처리.")
        if rec["quality"] <= min(row["quality"] for row in rows):
            lines.append("- **포기하는 것**: 품질이 가장 낮은 옵션입니다.")
        fallback = plan.get("fallback")
        if fallback:
            lines.append(f"- **남은 건**: {fallback['jobs_left']}건은 {fallback['use']}로 이월합니다.")
        better_full = [row for row in rows if row["coverage"] >= 1.0 and row["feasible"] and row["name"] != rec["name"]]
        if better_full:
            alt = max(better_full, key=lambda r: r["quality"])
            lines.append(
                f"- **대안(전량 처리 우선)**: {alt['name']} — {alt['cost_krw']:,}원, 품질 {alt['quality']:.2f}."
            )

    lines += [
        "",
        "## 지금 할 일",
        "",
        f"1. [ ] 추천 옵션({rec['name'] if rec else '가능한 옵션'})으로 전환하고 처리량을 {rec.get('jobs_done', 0)}건으로 조정",
        "2. [ ] 완료 시각을 마감 30분 전으로 다시 확인(여유분 확보)",
        "3. [ ] 남은 건수를 다음 야간 창에 예약",
        "4. [ ] 전환 후 잔여 크레딧을 다시 기록(다음 재계산의 입력)",
        "",
        "---",
        f"근거: `capacity/{capacity['capacity_id']}.json` · 재계산 시각 {now.isoformat(timespec='minutes')}",
    ]
    return f"{capacity.get('service', '배치')} 재계획 ({rec.get('name', '대안 없음')})", "\n".join(lines)


def render(kind: str, **kwargs: Any) -> tuple[str, str]:
    if kind == "application_checklist":
        return application_checklist(
            kwargs["program"],
            kwargs["persona"],
            kwargs["eligibility"],
            kwargs["history"],
            kwargs["now"],
            risk=kwargs.get("risk"),
        )
    if kind == "organizer_email":
        return organizer_email(
            kwargs["program"],
            kwargs["persona"],
            kwargs["eligibility"],
            kwargs["now"],
            risk=kwargs.get("risk"),
        )
    if kind == "submission_email":
        return submission_email(kwargs["program"], kwargs["persona"], kwargs["now"])
    if kind == "cost_plan":
        return cost_plan(kwargs["incident"], kwargs["prefs"], kwargs["now"])
    if kind == "budget_replan":
        return budget_replan(kwargs["capacity"], kwargs["plan"], kwargs["now"])
    raise ValueError(f"unknown draft kind: {kind}")
