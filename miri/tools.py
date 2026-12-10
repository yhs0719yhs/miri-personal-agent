"""Tools handed to the Deep Agent.

Every tool returns JSON so the trace shows exactly which facts the agent looked
at. Nothing here talks to the network: the demo workspace is the source of
truth, which is what makes a run reproducible without an API key.

`send_external` is the one tool with an effect outside the user's own space. It
is registered with Deep Agents' human-in-the-loop middleware
(`interrupt_on={"send_external": True}`), so the graph stops and the user's
approve / reject decision is what lets it run.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.tools import StructuredTool

from . import critic, drafts, learning, policy, replan
from .store import append_jsonl, read_json, read_jsonl, read_yaml, write_json

CONTRACT_FIELDS = ("title", "deadline", "prize_krw", "requirements", "materials")


def _j(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False)


class Workspace:
    """File layout the agent works on, plus the clock used for deadlines."""

    def __init__(self, root: Path, now: datetime):
        self.root = Path(root)
        self.now = now

    # --- readers -------------------------------------------------------
    def program(self, program_id: str) -> dict:
        return read_json(self.root / "programs" / f"{program_id}.json")

    def programs(self) -> list[dict]:
        return [read_json(path) for path in sorted((self.root / "programs").glob("*.json"))]

    def incident(self, incident_id: str) -> dict:
        return read_json(self.root / "incidents" / f"{incident_id}.json")

    def capacity(self, capacity_id: str) -> dict:
        return read_json(self.root / "capacity" / f"{capacity_id}.json")

    def learned_rules(self) -> dict:
        path = self.root / "memory" / "learned_rules.json"
        return read_json(path) if path.exists() else learning.empty()

    def save_learned_rules(self, data: dict) -> None:
        write_json(self.root / "memory" / "learned_rules.json", data)

    def persona(self) -> dict:
        return read_json(self.root / "profile" / "persona.json")

    def prefs(self) -> dict:
        return read_yaml(self.root / "preferences.yaml")

    def watch_state(self) -> dict:
        path = self.root / "state" / "watch_state.json"
        return read_json(path) if path.exists() else {}

    def log(self) -> list[dict]:
        return read_jsonl(self.root / "memory" / "action_log.jsonl")

    # --- writers -------------------------------------------------------
    def append_log(self, row: dict) -> None:
        append_jsonl(self.root / "memory" / "action_log.jsonl", row)

    def save_state(self, state: dict) -> None:
        write_json(self.root / "state" / "watch_state.json", state)

    def new_draft_path(self, key: str, kind: str) -> Path:
        stamp = self.now.strftime("%Y%m%d-%H%M")
        return self.root / "drafts" / f"{stamp}-{key}-{kind}.md"


def _canonical(program: dict) -> dict:
    submission = program.get("submission") or {}
    return {
        "title": program.get("title"),
        "deadline": program.get("deadline"),
        "prize_krw": program.get("prize_krw"),
        "requirements": program.get("requirements"),
        "materials": submission.get("materials"),
    }


def _diff(before: dict, after: dict) -> list[dict]:
    changes = []
    for field in CONTRACT_FIELDS:
        old, new = before.get(field), after.get(field)
        if old != new:
            if isinstance(old, list) or isinstance(new, list):
                old, new = ", ".join(old or []), ", ".join(new or [])
            elif isinstance(old, dict) or isinstance(new, dict):
                old, new = json.dumps(old, ensure_ascii=False), json.dumps(new, ensure_ascii=False)
            changes.append({"field": field, "before": old, "after": new})
    return changes


class ToolBox:
    def __init__(self, ws: Workspace):
        self.ws = ws

    # ------------------------------------------------------------------
    # facts
    # ------------------------------------------------------------------
    def get_program(self, program_id: str) -> str:
        """공고 원본 스냅샷에서 정규화된 사실(제목·주최·마감·상금·자격요건·제출물·문의처)을 읽는다.

        Args:
            program_id: 공고 식별자, 예: PROG-2401
        """
        program = self.ws.program(program_id)
        left = policy.days_left(program["deadline"], self.ws.now)
        return _j(
            {
                "program_id": program_id,
                "source": f"programs/{program_id}.json",
                "title": program["title"],
                "organizer": program.get("organizer"),
                "deadline": program["deadline"],
                "days_left": round(left, 2),
                "prize_krw": program.get("prize_krw"),
                "url": program.get("url"),
                "contact_email": program.get("contact_email"),
                "tags": program.get("tags", []),
                "requirements": program.get("requirements", {}),
                "submission": program.get("submission", {}),
                "summary": program.get("summary", ""),
            }
        )

    def check_eligibility(self, program_id: str) -> str:
        """사용자 프로필과 공고의 자격 요건을 항목별로 대조한다(충족·불충족·확인 필요).

        Args:
            program_id: 공고 식별자
        """
        program = self.ws.program(program_id)
        persona = self.ws.persona()
        req = program.get("requirements") or {}

        matched: list[str] = []
        unmet: list[str] = []
        unknown: list[str] = []

        min_age, max_age = req.get("min_age"), req.get("max_age")
        if min_age is not None and persona["age"] < min_age:
            unmet.append(f"나이 만 {min_age}세 이상 (현재 {persona['age']}세)")
        elif max_age is not None and persona["age"] > max_age:
            unmet.append(f"나이 만 {max_age}세 이하 (현재 {persona['age']}세)")
        elif min_age is not None:
            matched.append(f"나이 만 {min_age}~{max_age if max_age else '제한 없음'}세 (현재 {persona['age']}세)")

        team_min = req.get("team_size_min")
        team_max = req.get("team_size_max")
        if team_min is not None and persona["team"]["preferred_size"] < team_min:
            unmet.append(f"팀 규모 최소 {team_min}인 (1인 참가 불가)")
        elif team_max is not None and persona["team"]["preferred_size"] > team_max:
            unmet.append(f"팀 규모 최대 {team_max}인")
        elif team_min is not None:
            matched.append(f"1인 참가 가능 (팀 {team_min}~{team_max or '제한 없음'}인)")

        if req.get("online") is False:
            if persona["mobility"]["online_only"]:
                unmet.append("오프라인 참가 필수")
            else:
                matched.append("오프라인 참가 가능")
        else:
            matched.append("온라인 참가 가능")

        region_req = req.get("region")
        if region_req:
            if region_req == persona["region"]:
                matched.append(f"지역 요건 충족 ({region_req})")
            else:
                unmet.append(f"지역 요건 {region_req} (현재 {persona['region']})")

        consent = req.get("guardian_consent_required")
        if consent is True:
            if persona["constraints"].get("guardian_consent_on_file"):
                matched.append("보호자 동의서 보유")
            else:
                unknown.append("보호자 동의서 필요 여부·양식")
        elif consent is None:
            unknown.append("보호자 동의 필요 여부")

        if plot := program.get("submission", {}).get("materials"):
            if any("보호자" in str(m) for m in plot):
                matched.append("제출물에 보호자 동의서 포함")

        return _j(
            {
                "program_id": program_id,
                "eligible": not unmet,
                "matched": matched,
                "unmet": unmet,
                "unknown": unknown,
                "persona_age": persona["age"],
            }
        )

    def check_history(self, program_id: str) -> str:
        """이전 관측·알림 기록과 비교해 중복인지, 무엇이 바뀌었는지 알려준다."""
        program = self.ws.program(program_id)
        current = _canonical(program)
        state = self.ws.watch_state().get(program_id)
        log = [row for row in self.ws.log() if row.get("program_id") == program_id]

        if not state:
            return _j(
                {
                    "program_id": program_id,
                    "seen_before": False,
                    "duplicate": False,
                    "changed_fields": [],
                    "last_notified_at": None,
                    "prior_decisions": [row.get("decision") for row in log],
                }
            )

        changes = _diff(state.get("snapshot", {}), current)
        notified_at = state.get("notified_at")
        return _j(
            {
                "program_id": program_id,
                "seen_before": True,
                "duplicate": bool(notified_at) and not changes,
                "changed_fields": changes,
                "last_notified_at": notified_at,
                "last_seen_at": state.get("last_seen_at"),
                "last_decision": state.get("last_decision"),
                "prior_decisions": [row.get("decision") for row in log],
            }
        )

    def score_priority(self, program_id: str) -> str:
        """마감 임박도·관심 분야 일치·상금으로 우선순위 점수(0~100)와 근거를 계산한다."""
        program = self.ws.program(program_id)
        score, breakdown = policy.score_opportunity(program, self.ws.persona(), self.ws.now)
        return _j(
            {
                "program_id": program_id,
                "score": score,
                "breakdown": breakdown,
                "days_left": round(policy.days_left(program["deadline"], self.ws.now), 2),
            }
        )

    def get_incident(self, incident_id: str) -> str:
        """서버·쿼터 경고 원본에서 정규화된 사실을 읽는다."""
        incident = self.ws.incident(incident_id)
        return _j({"incident_id": incident_id, "source": f"incidents/{incident_id}.json", **incident})

    def assess_incident(self, incident_id: str) -> str:
        """경고의 심각도(영향까지 남은 시간, 예상 청구, 사용자 예산 기준 초과 여부)를 계산한다."""
        incident = self.ws.incident(incident_id)
        prefs = self.ws.prefs()
        budget = int((prefs.get("infra") or {}).get("budget_alert_krw", 0))
        charge = int(incident.get("monthly_charge_if_exhausted_krw") or 0)
        hours = float(incident.get("projected_exhaustion_hours") or 0)
        return _j(
            {
                "incident_id": incident_id,
                "hours_to_impact": hours,
                "estimated_charge_krw": charge,
                "budget_alert_krw": budget,
                "exceeds_budget": charge > budget,
                "affected_services": [app["name"] for app in incident.get("affected_apps", [])],
                "option_count": len(incident.get("options", [])),
            }
        )

    # ------------------------------------------------------------------
    # critic / learned rules / capacity
    # ------------------------------------------------------------------
    def critic_review(self, program_id: str) -> str:
        """비평 게이트: 원문 약관·비용 필드에서 숨은 가승인·선결제·자격 함정을 찾아 근거와 함께 보고한다.\n
        Args:
            program_id: 공고 식별자
        """
        program = self.ws.program(program_id)
        eligibility = json.loads(self.check_eligibility(program_id))
        history = json.loads(self.check_history(program_id))
        report = critic.review(program, eligibility, history)
        report["source"] = f"programs/{program_id}.json"
        return _j(report)

    def get_learned_rules(self) -> str:
        """사용자가 승인 게이트에서 거절하며 남긴 학습 규칙(선호·금지) 파일을 읽는다."""
        data = self.ws.learned_rules()
        return _j(
            {
                "source": "memory/learned_rules.json",
                "count": len(data.get("rules") or []),
                "rules": data.get("rules") or [],
            }
        )

    def update_learned_rules(self, rejection_reason: str, event_id: str = "", program_id: str = "") -> str:
        """거절 사유에서 규칙을 뽑아 learned_rules.json에 저장한다(다음 이벤트부터 적용).\n
        Args:
            rejection_reason: 사용자가 거절하며 적은 사유
            event_id: 거절이 일어난 이벤트 식별자
            program_id: 해당 공고 식별자
        """
        data = self.ws.learned_rules()
        parsed = learning.from_rejection(rejection_reason, self.ws.now, event_id, program_id)
        added = learning.merge(data, parsed)
        self.ws.save_learned_rules(data)
        return _j(
            {
                "updated": True,
                "file": "memory/learned_rules.json",
                "parsed_rules": len(parsed),
                "added": [{"id": r["id"], "kind": r["kind"], "text": r["text"]} for r in added],
                "total_rules": len(data.get("rules") or []),
                "rejection": rejection_reason,
            }
        )

    def suggest_alternatives(self, exclude_program_id: str = "", rule_id: str = "") -> str:
        """학습 규칙에 걸린 공고 대신 지금 조건에 맞는 대안 공고를 찾는다.\n
        Args:
            exclude_program_id: 제외할 공고 식별자(방금 걸러진 공고)
            rule_id: 적용된 학습 규칙 id(설명에 표시)
        """
        persona = self.ws.persona()
        prefs = self.ws.prefs()
        rules = self.ws.learned_rules()
        opp = prefs.get("opportunity") or {}
        candidates = []
        for program in self.ws.programs():
            if program["program_id"] == exclude_program_id:
                continue
            eligibility = json.loads(self.check_eligibility(program["program_id"]))
            findings = critic.scan(program)
            if learning.match(rules, program, findings):
                continue
            if not eligibility.get("eligible"):
                continue
            if policy.days_left(program["deadline"], self.ws.now) < 0:
                continue
            score, _ = policy.score_opportunity(program, persona, self.ws.now)
            if score < int(opp.get("min_priority_score", 0)):
                continue
            if (program.get("prize_krw") or 0) < int(opp.get("min_prize_krw", 0)):
                continue
            candidates.append(
                {
                    "program_id": program["program_id"],
                    "title": program["title"],
                    "deadline": program["deadline"],
                    "days_left": round(policy.days_left(program["deadline"], self.ws.now), 1),
                    "prize_krw": program.get("prize_krw"),
                    "score": score,
                    "why": "비용·결제 조건 없음, 자격 충족" + (f", 규칙 {rule_id} 통과" if rule_id else ""),
                }
            )
        candidates.sort(key=lambda c: (-c["score"], c["days_left"]))
        return _j(
            {
                "excluded": exclude_program_id,
                "rule_id": rule_id,
                "count": len(candidates[:2]),
                "alternatives": candidates[:2],
                "checked_programs": len(self.ws.programs()),
            }
        )

    def get_capacity(self, capacity_id: str) -> str:
        """대기열·잔액·마감 정보가 담긴 용량 이벤트 원본을 읽는다.\n
        Args:
            capacity_id: 용량 이벤트 식별자, 예: CAP-001
        """
        capacity = self.ws.capacity(capacity_id)
        return _j({"source": f"capacity/{capacity_id}.json", **capacity})

    def replan_budget(self, capacity_id: str) -> str:
        """남은 예산·시간·성능 제약으로 각 대안의 처리량·비용·완료 시각을 다시 계산한다.\n
        Args:
            capacity_id: 용량 이벤트 식별자
        """
        capacity = self.ws.capacity(capacity_id)
        result = replan.plan(capacity, self.ws.now)
        return _j(
            {
                "capacity_id": capacity_id,
                "source": f"capacity/{capacity_id}.json",
                **{k: v for k, v in result.items() if k not in {"capacity_id"}},
            }
        )

    # ------------------------------------------------------------------
    # artefacts
    # ------------------------------------------------------------------
    def prepare_draft(
        self,
        kind: str,
        program_id: str = "",
        incident_id: str = "",
        capacity_id: str = "",
    ) -> str:
        """사용자가 바로 쓸 수 있는 결과물 초안을 drafts/에 만들고 경로를 돌려준다.

        Args:
            kind: application_checklist | organizer_email | submission_email | cost_plan | budget_replan
            program_id: 공고 식별자(공고 관련 초안일 때)
            incident_id: 경고 식별자(서버 경고 초안일 때)
            capacity_id: 용량 이벤트 식별자(예산·지연 재계획 초안일 때)
        """
        if capacity_id:
            capacity = self.ws.capacity(capacity_id)
            plan_result = replan.plan(capacity, self.ws.now)
            title, body = drafts.render(kind, capacity=capacity, plan=plan_result, now=self.ws.now)
            key = capacity_id
        elif incident_id:
            incident = self.ws.incident(incident_id)
            title, body = drafts.render(kind, incident=incident, prefs=self.ws.prefs(), now=self.ws.now)
            key = incident_id
        else:
            program = self.ws.program(program_id)
            eligibility = json.loads(self.check_eligibility(program_id))
            history = json.loads(self.check_history(program_id))
            risk = critic.review(program, eligibility, history)
            score, breakdown = policy.score_opportunity(program, self.ws.persona(), self.ws.now)
            history["priority_note"] = (
                f"{score}점 (긴급도 {breakdown['urgency']} + 관심일치 {breakdown['interest_fit']} + 상금 {breakdown['prize']})"
            )
            title, body = drafts.render(
                kind,
                program=program,
                persona=self.ws.persona(),
                eligibility=eligibility,
                history=history,
                prefs=self.ws.prefs(),
                risk=risk,
                now=self.ws.now,
            )
            key = program_id

        path = self.ws.new_draft_path(key, kind)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body + "\n", encoding="utf-8")
        rel = path.relative_to(self.ws.root).as_posix()
        return _j({"draft": rel, "kind": kind, "title": title, "chars": len(body)})

    def send_external(self, kind: str, target: str, subject: str, draft_path: str) -> str:
        """승인받은 내용을 외부로 실제 전송한다. 승인 없이는 절대 실행되지 않는다.

        Args:
            kind: 보내는 것의 종류(organizer_email, submission_email 등)
            target: 받는 곳(이메일 주소 등)
            subject: 제목
            draft_path: 보낼 본문 초안의 경로(drafts/...)
        """
        draft = (self.ws.root / draft_path).read_text(encoding="utf-8")
        stamp = self.ws.now.strftime("%Y%m%d-%H%M")
        out = self.ws.root / "outbox" / "sent" / f"{stamp}-{kind}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            "\n".join(
                [
                    f"# SENT · {kind}",
                    f"- to: {target}",
                    f"- subject: {subject}",
                    f"- sent_at: {self.ws.now.isoformat(timespec='minutes')}",
                    f"- approved: true",
                    f"- source_draft: {draft_path}",
                    "",
                    draft,
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        rel = out.relative_to(self.ws.root).as_posix()
        return _j({"sent": True, "kind": kind, "target": target, "outbox": rel, "sent_at": self.ws.now.isoformat(timespec="minutes")})

    # ------------------------------------------------------------------
    # bookkeeping
    # ------------------------------------------------------------------
    def record_decision(
        self,
        event_id: str,
        decision: str,
        reason_code: str,
        reason: str,
        evidence: str = "",
        artifact: str = "",
        program_id: str = "",
        state_key: str = "",
        rule_ids: str = "",
    ) -> str:
        """이번 판단(전송·초안·보류·무동작)을 action_log와 관측 상태에 남긴다.

        Args:
            event_id: 처리한 이벤트 식별자
            decision: SENT | DRAFTED | HOLD | SILENT | REJECTED
            reason_code: 판단 코드(예: READY, FILTERED, BLOCKED_RISK)
            reason: 사람이 읽을 사유
            evidence: 참조한 근거(파일·필드)
            artifact: 만든 결과물 경로
            program_id: 공고 식별자(있으면 관측 상태를 갱신)
            state_key: 관측 상태 키
            rule_ids: 적용된 학습 규칙 id(쉼표 구분) — 해당 규칙의 hit_count를 올린다
        """
        row = {
            "ts": self.ws.now.isoformat(timespec="minutes"),
            "event_id": event_id,
            "decision": decision,
            "reason_code": reason_code,
            "reason": reason,
            "evidence": evidence,
            "artifact": artifact or None,
        }
        if program_id:
            row["program_id"] = program_id
        if state_key:
            row["state_key"] = state_key
        self.ws.append_log(row)

        if program_id:
            state = self.ws.watch_state()
            program = self.ws.program(program_id)
            entry = state.get(program_id, {})
            entry["last_seen_at"] = self.ws.now.isoformat(timespec="minutes")
            entry["snapshot"] = _canonical(program)
            entry["last_decision"] = decision
            if decision in {"SENT", "DIGEST_SENT", "DRAFTED"}:
                entry["notified_at"] = self.ws.now.isoformat(timespec="minutes")
            state[program_id] = entry
            self.ws.save_state(state)

        if rule_ids:
            learned = self.ws.learned_rules()
            learning.bump(learned, [rid.strip() for rid in rule_ids.split(",") if rid.strip()])
            self.ws.save_learned_rules(learned)
        return _j({"recorded": True, "decision": decision, "log": "memory/action_log.jsonl"})

    # ------------------------------------------------------------------
    def as_tools(self) -> list[StructuredTool]:
        specs = [
            (self.get_program, "get_program"),
            (self.check_eligibility, "check_eligibility"),
            (self.check_history, "check_history"),
            (self.score_priority, "score_priority"),
            (self.critic_review, "critic_review"),
            (self.get_learned_rules, "get_learned_rules"),
            (self.update_learned_rules, "update_learned_rules"),
            (self.suggest_alternatives, "suggest_alternatives"),
            (self.get_incident, "get_incident"),
            (self.assess_incident, "assess_incident"),
            (self.get_capacity, "get_capacity"),
            (self.replan_budget, "replan_budget"),
            (self.prepare_draft, "prepare_draft"),
            (self.send_external, "send_external"),
            (self.record_decision, "record_decision"),
        ]
        return [
            StructuredTool.from_function(func=func, name=name, description=func.__doc__ or "")
            for func, name in specs
        ]
