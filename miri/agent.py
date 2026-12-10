"""The Deep Agents graph.

One agent, one job: look at an event that arrived, read the sources and the
user's own history, decide whether anything should happen, and — only if it
should — prepare the next step.

Graph shape (all from ``deepagents``):

    deep agent (planner)
      ├─ built-in filesystem tools   ls / read_file / glob / grep …
      │    the agent reads the raw event, the profile, the preferences and the
      │    rules it learned from earlier rejections (memory/learned_rules.json)
      ├─ domain tools                get_program, check_eligibility, critic_review,
      │                              get_learned_rules, replan_budget, prepare_draft …
      ├─ verifier subagent           re-reads a draft against the source notice
      ├─ critic subagent             finds hidden pre-authorisations / fees and blocks
      │                              anything that would leave without evidence
      └─ human-in-the-loop           send_external is gated: the graph stops and
                                     waits for the user's approve / reject
"""

from __future__ import annotations

from datetime import datetime

from deepagents import create_deep_agent
from deepagents.backends import FilesystemBackend
from langgraph.checkpoint.memory import InMemorySaver

from .planner import CRITIC_MARK, VERIFIER_MARK, OfflinePlannerChatModel
from .tools import ToolBox, Workspace

SYSTEM_PROMPT = """당신은 '미리(Miri)'입니다. 한 사람의 기회·일정·서버 상태를 대신 지켜보는 개인 비서입니다.

원칙:
1. 새로 판단할 사실이 없으면 아무것도 하지 않습니다. 같은 내용을 다시 알리지 않습니다.
2. 판단 전에 반드시 원문과 사용자의 이전 상태를 읽습니다(이벤트 파일, profile/, preferences.yaml, memory/action_log.jsonl, memory/learned_rules.json).
3. 사용자가 거절하며 남긴 사유는 learned_rules에 쌓이고, 다음 이벤트부터 같은 조건의 공고는 조용히 걸러냅니다(SILENT/FILTERED).
4. 자격이나 조건이 맞지 않으면 초안을 만들지 않고 보류 사유만 남깁니다.
5. 숨은 비용·가승인·선결제·자동 결제를 찾으면 critic 게이트가 막습니다(BLOCKED_RISK). 증거 없는 외부 행동은 하지 않습니다.
6. 실행할 가치가 있으면 사용자가 바로 쓸 수 있는 결과물(제출 준비표, 문의 메일, 비용 대응 계획, 비용·대안 비교표)을 drafts/에 만듭니다.
7. 외부로 나가는 행동(메일·제출)은 send_external 하나뿐이며, verifier와 critic을 통과하고 사용자 승인을 받은 뒤에만 실행합니다.
8. 모든 판단은 record_decision으로 남깁니다. 사유·근거 파일·결과물 경로가 추적 가능해야 합니다.
9. 최종 답변은 사용자가 읽을 8줄 이내의 요약이며, 첫 줄에 결정 코드(SENT / DRAFTED / HOLD / SILENT / REJECTED)를 적습니다.

도구 결과에 없는 사실을 지어내지 마세요. 모르면 '확인 필요'로 남깁니다."""

VERIFIER_PROMPT = f"""{VERIFIER_MARK}
당신은 검증 담당 서브에이전트입니다. 초안과 원본 공고를 직접 읽고 사실관계만 확인합니다.
새로운 내용을 쓰지 말고, 마지막 줄에 'VERDICT: OK' 또는 'VERDICT: ISSUE: 사유'만 남기세요."""

CRITIC_PROMPT = f"""{CRITIC_MARK}
당신은 비평·리스크 담당 서브에이전트입니다. 나가려는 초안을 의심하는 것이 일입니다.

1. 원문 공고의 fine_print·terms·fees에 숨은 가승인·선결제·자동 결제·보증금이 있는지 찾습니다.
2. 자격·지역·연령·오프라인 조건이 이 사용자에게 실제로 성립하는지 다시 봅니다.
3. 이미 처리한 중복인지(또는 학습된 금지 규칙을 위반하는지) 확인합니다.
4. 초안의 주장에 근거 표기(파일·확인 시각)가 있는지 확인합니다.

지적에는 반드시 근거(파일·필드·인용문)를 붙입니다. 근거가 없으면 지적하지 않습니다.
새 문장을 쓰지 말고, 마지막 줄에만 다음 중 하나를 적으세요:
'CRITIC: OK' / 'CRITIC: WARN: 사유 / 근거: …' / 'CRITIC: BLOCK: 사유 / 근거: …'"""


def build_agent(workspace: Workspace, model=None, now: datetime | None = None, checkpointer=None):
    """Assemble the deep agent for one workspace."""
    now = now or workspace.now
    planner = model or OfflinePlannerChatModel(now=now)
    tools = ToolBox(workspace).as_tools()

    subagents = [
        {
            "name": "verifier",
            "description": "초안이 원본 공고와 맞는지 다시 읽고 검증합니다. 초안 경로와 공고 ID를 넘기세요.",
            "system_prompt": VERIFIER_PROMPT,
        },
        {
            "name": "critic",
            "description": (
                "비평·리스크 게이트. 나가려는 초안에서 숨은 가승인·선결제·자동 결제, 자격·지역 함정, "
                "중복·학습 규칙 위반, 근거 없는 주장을 찾아 BLOCK/WARN/OK와 근거를 돌려줍니다."
            ),
            "system_prompt": CRITIC_PROMPT,
        },
    ]

    return create_deep_agent(
        model=planner,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        subagents=subagents,
        interrupt_on={"send_external": True},
        checkpointer=checkpointer or InMemorySaver(),
        backend=FilesystemBackend(root_dir=str(workspace.root), virtual_mode=True),
        name="miri",
    )
