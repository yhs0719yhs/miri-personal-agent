#!/usr/bin/env python3
"""10쪽 설명서 생성기 — Markdown과 PDF를 같은 내용으로 만든다.

    python docs/build_pdf.py

PDF는 A4 10쪽으로 고정한다. 각 페이지는 아래 PAGES 목록의 한 항목이고,
내용이 넘치면 스크립트가 경고를 출력하므로 문장을 줄이면 된다.
"""

from __future__ import annotations

from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    CondPageBreak,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

HERE = Path(__file__).resolve().parent
FONT_DIR = HERE / "fonts"
OUT_PDF = HERE / "미리(Miri)-설명서.pdf"
OUT_MD = HERE / "미리(Miri)-설명서.md"

pdfmetrics.registerFont(TTFont("Nanum", str(FONT_DIR / "NanumGothic-Regular.ttf")))
pdfmetrics.registerFont(TTFont("NanumB", str(FONT_DIR / "NanumGothic-Bold.ttf")))
pdfmetrics.registerFontFamily("Nanum", normal="Nanum", bold="NanumB")

NAVY = colors.HexColor("#1b2a4a")
ACCENT = colors.HexColor("#2f6f4f")
GREY = colors.HexColor("#5b6472")
LIGHT = colors.HexColor("#eef1f5")

BODY = ParagraphStyle("body", fontName="Nanum", fontSize=10.6, leading=17, textColor=colors.HexColor("#1d2330"))
SMALL = ParagraphStyle("small", parent=BODY, fontSize=9.4, leading=14)
HEADER = ParagraphStyle("header", fontName="NanumB", fontSize=9.4, leading=14, textColor=colors.white)
H1 = ParagraphStyle("h1", fontName="NanumB", fontSize=18, leading=23, textColor=NAVY, spaceAfter=4)
H2 = ParagraphStyle("h2", fontName="NanumB", fontSize=12.8, leading=18, textColor=NAVY, spaceBefore=12, spaceAfter=5)
BULLET = ParagraphStyle("bullet", parent=BODY, leftIndent=11, bulletIndent=2, spaceAfter=2)
CODE = ParagraphStyle("code", fontName="Nanum", fontSize=8.3, leading=12.4, textColor=colors.HexColor("#22303f"),
                      backColor=LIGHT, borderPadding=4, leftIndent=2)
CAPTION = ParagraphStyle("caption", fontName="Nanum", fontSize=7.8, leading=11, textColor=GREY)
TITLE = ParagraphStyle("title", fontName="NanumB", fontSize=30, leading=36, textColor=NAVY, alignment=TA_CENTER)
SUBTITLE = ParagraphStyle("subtitle", fontName="Nanum", fontSize=12, leading=18, textColor=ACCENT, alignment=TA_CENTER)

PAGES: list[list[tuple]] = []


def page(*blocks):
    PAGES.append(list(blocks))


def bullets(*items):
    return ("ul", list(items))


def table(header, rows, widths=None, caption=None):
    return ("table", header, rows, widths, caption)


def code(text):
    return ("code", text)


def quote(text):
    return ("quote", text)


def kv(pairs):
    return ("kv", pairs)


# ---------------------------------------------------------------- 1. 표지
page(
    ("spacer", 42),
    ("title", "미리 (Miri)"),
    ("subtitle", "막아야 할 위험은 막고, 거절은 배우고, 예산이 바뀌면 다시 계산하는 개인 비서"),
    ("spacer", 14),
    kv(
        [
            ("작품명", "미리 (Miri) — Personal Agent"),
            ("팀명", "yhs0719yhs (1인 참가)"),
            ("대회", "2026 LangChain Personal Agent Hackathon"),
            ("주최 / 주관", "LangChain KR / AIFactory"),
            ("제출일", "2026년 12월"),
            ("기술 스택", "LangChain · LangGraph · Deep Agents · Python 3.12"),
        ]
    ),
    ("spacer", 10),
    ("h2", "한 문장으로"),
    ("p", "공고·서버·마감을 대신 지켜보다가, 새로 판단할 사실이 있을 때만 조용히 말을 걸고, 사용자가 바로 쓸 수 있는 "
          "결과물까지 만들어 두는 에이전트입니다. <b>숨은 가승인·선결제는 근거와 함께 막고(BLOCKED_RISK), "
          "거절당한 이유는 규칙으로 배워 다음 공고를 거르고(FILTERED), 예산·대기열이 바뀌면 대안 표를 다시 계산합니다.</b> "
          "외부로 나가는 행동은 두 게이트(verifier·critic)와 사용자 승인을 모두 통과해야 합니다."),
    ("spacer", 8),
    ("box", [
        ("실행 시나리오", "12건 (행동·침묵·보류·거절·선호 변경·변경 감지·거절 학습·비평 게이트·비용 재계산)"),
        ("자동 테스트", "54개 통과 — 오프라인, API 키 없이 재현"),
        ("핵심 기록", "traces/T01~T11.jsonl (12회 실행, JSONL 트레이스 + 재생 명령)"),
        ("게이트", "verifier(사실 대조) + critic(숨은 위험) + send_external 승인 게이트"),
    ]),
    ("spacer", 8),
    ("h2", "이 제출물이 증명하는 것"),
    bullets(
        "<b>T08 → T09</b> — 같은 사유로 거절당한 뒤, 같은 조건의 새 공고는 초안도 승인 요청도 없이 FILTERED.",
        "<b>T10</b> — '무료 전환' 공고의 약관 속 $100 임시 가승인을 근거와 함께 찾아 BLOCKED_RISK.",
        "<b>T11</b> — 대기열 210분·잔액 19,000원 조건에서 대안 4개를 다시 계산해 추천과 포기할 것을 함께 제시.",
    ),
)

# ---------------------------------------------------------------- 2. 문제
page(
    ("h1", "1. 누구의 어떤 수고를 줄이는가"),
    ("p", "대상은 <b>혼자 프로젝트를 굴리는 학생·1인 개발자</b>입니다. 학교와 개발 사이에서, 좋은 기회와 비용 위험은 "
          "대개 '알림을 놓쳐서'가 아니라 '알림이 너무 많고, 조건이 숨어 있어서' 사라집니다."),
    ("h2", "지금 실제로 겪는 네 가지 손실"),
    bullets(
        "<b>마감을 놓친다</b> — 공모전 공지는 여러 사이트에 흩어져 있고, 마감 3일 전에 알았으면 충분했던 일을 하루 전에 안다.",
        "<b>자격을 확인하느라 시간을 쓴다</b> — 상금이 큰 공고일수록 나이·팀 규모·오프라인 참석 조건이 걸려 있다. 읽고 나서야 '내가 안 된다'를 안다.",
        "<b>'무료'의 뒷면을 못 본다</b> — 무료 체험·무료 전환으로 소개된 공고의 약관에 카드 등록·자동 결제·$100 임시 가승인이 숨어 있다. 청구서를 보고 나서야 안다.",
        "<b>싫다고 말해도 다시 온다</b> — '가승인 있는 건 싫어'라고 거절해도, 같은 유형의 공고가 다음 주에 또 온다.",
    ),
    ("h2", "기존 도구가 해결하지 못하는 것"),
    table(
        ["기존 도구", "하는 일", "비어 있는 부분"],
        [
            ["RSS·메일 알림", "새 글을 전부 전달", "판단이 없다. 자격·중복·숨은 비용을 보지 않는다."],
            ["캘린더 리마인더", "정해진 시각에 알림", "공고가 바뀌거나 새로 생긴 일을 알아채지 못한다."],
            ["모니터링 대시보드", "수치를 보여줌", "예산·시간이 바뀌었을 때 무엇으로 바꿔야 하는지까지 가지 않는다."],
        ],
        widths=[24, 30, 46],
    ),
    ("h2", "미리의 원칙"),
    quote("새 정보가 없으면 조용히 있는다. 새 정보가 있으면, 판단 근거와 함께 바로 쓸 수 있는 결과를 남긴다. "
          "내 공간을 벗어나는 행동은 근거를 갖춘 두 게이트와 사용자 승인을 모두 통과한 뒤에만 한다."),
    ("p", "이 원칙은 대회가 소개한 타이리(Tyri) 설계와 같은 방향이며, 미리는 이를 <b>기회·서버 감시</b>라는 "
          "한 사람의 구체적인 문제에 끝까지 적용합니다."),
)

# ---------------------------------------------------------------- 3. 사용 전후
page(
    ("h1", "2. 사용 전과 사용 후"),
    table(
        ["장면", "사용 전", "사용 후 (미리)"],
        [
            [
                "새 공모전 공지",
                "메일·사이트를 직접 확인하고, 자격을 읽고, 마감을 계산한다. (20~40분)",
                "준비표·체크리스트·문의 항목까지 만들어 두고, 문의 메일은 승인만 받으면 나간다.",
            ],
            [
                "무료 전환·체험 공고",
                "제목만 보고 신청했다가 카드 청구를 나중에 안다.",
                "약관의 $100 임시 가승인을 근거와 함께 찾아 <b>HOLD/BLOCKED_RISK</b>로 멈춘다.",
            ],
            [
                "거절한 뒤 또 오는 공고",
                "같은 유형을 다시 읽고 다시 고민한다.",
                "거절 사유를 규칙으로 저장하고, 다음 공고는 <b>SILENT/FILTERED</b>로 거르고 대안을 제시한다.",
            ],
            [
                "대기열 지연·잔액 감소",
                "지금 쓰는 옵션을 그대로 두거나 감으로 바꾼다.",
                "남은 예산·시간·품질로 대안 비교표를 다시 계산해 추천과 포기할 것을 함께 보여준다.",
            ],
            [
                "이미 본 공고 재게시",
                "같은 글을 다시 읽고 같은 판단을 반복한다.",
                "'이전 알림과 동일'을 근거로 아무것도 하지 않는다. 기록만 남는다.",
            ],
        ],
        widths=[17, 34, 49],
    ),
    ("h2", "실제로 사용자가 받는 메시지 (T01)"),
    code(
        "[미리] 준비 완료 · SENT/READY\n"
        "· 공고: 2026 전국 청소년 AI 서비스 공모전 (마감 2026-12-13 18:00)\n"
        "· 초안: drafts/20261210-1940-PROG-2401-application_checklist.md\n"
        "· 보낼 메일 초안: drafts/…-PROG-2401-organizer_email.md\n"
        "· 승인 후 전송: outbox/sent/…-organizer_email.md → contest@example.org\n"
        "· 근거: 마감까지 2.9일, 우선순위 90점(긴급도 50 + 관심일치 20 + 상금 20).\n"
        "· 비평 게이트: 통과(숨은 비용·자격 함정 없음)"
    ),
    ("h2", "학습한 규칙이 다음 공고를 거를 때 (T09, 요약)"),
    code(
        "[미리] 조용히 넘어갑니다 · SILENT/FILTERED\n"
        "· 학습된 규칙 LR-001: 가승인·선결제·카드 등록이 필요한 공고는 제안하지 않기\n"
        "· 규칙을 만든 거절 사유: \"가승인이나 카드 등록 있는 건 싫어. 다음에도 이런 건 제안하지 마.\"\n"
        "· 대신 지금 조건에 맞는 것: AI 에이전트 챌린지 (2.1일 남음, 100점)"
    ),
    ("p", "메시지의 차이는 모델의 말투가 아니라 <b>판단 코드</b>에서 나옵니다. 모든 판단은 "
          "SENT / DRAFTED / HOLD / SILENT / REJECTED 중 하나로, 사유 코드는 READY / FILTERED / BLOCKED_RISK / "
          "INELIGIBLE / NO_CHANGE … 로 기록됩니다."),
)

# ---------------------------------------------------------------- 4. 구조
page(
    ("h1", "3. Deep Agents가 수행하는 단계"),
    ("p", "핵심 작업은 전부 <b>LangChain Deep Agents</b> 그래프 안에서 일어납니다. 별도 오케스트레이션 코드 없이, "
          "에이전트가 스스로 읽고-판단하고-만들고-두 게이트를 통과시킵니다."),
    code(
        "입력(이벤트) → read_file : 원문 확인 (inbox/EV-*.json)\n"
        "            → read_file : profile/persona.json, preferences.yaml\n"
        "            → get_learned_rules : 거절에서 배운 규칙 (memory/learned_rules.json)\n"
        "            → get_program / check_eligibility / check_history / score_priority\n"
        "            → critic_review : 숨은 가승인·선결제·자격 함정 + 근거\n"
        "            → 판단 ACT / HOLD / SILENT (FILTERED, BLOCKED_RISK 포함)\n"
        "            → prepare_draft : 준비표·문의 메일·비용 계획·대안 비교표\n"
        "            → task(verifier) 사실 대조 → task(critic) 위험 검토\n"
        "            → send_external : human-in-the-loop 승인 → 실행/거절\n"
        "            → record_decision (+ 거절이면 update_learned_rules)"
    ),
    ("h2", "Graph 구성 요소"),
    table(
        ["구성", "역할", "Deep Agents 기능"],
        [
            ["메인 에이전트", "이벤트 1건을 읽고 판단·작성", "create_deep_agent(model, tools, system_prompt)"],
            ["파일 시스템 도구", "원문·프로필·선호·학습 규칙·이전 기록 읽기", "내장 read_file / ls / grep (FilesystemBackend)"],
            ["도메인 도구 15개", "사실·위험·대안 계산과 산출물 생성", "tools=[...] (LangChain StructuredTool)"],
            ["검증 서브에이전트", "초안의 마감·근거·실행 항목을 원본과 대조", "subagents=[{name: verifier}] + task"],
            ["비평 서브에이전트", "숨은 비용·자격 함정·중복·근거 없는 주장을 BLOCK/WARN", "subagents=[{name: critic}] + task"],
            ["승인 게이트", "외부 전송 전 그래프 정지·재개", "interrupt_on={send_external: True} + Command(resume=…)"],
        ],
        widths=[17, 40, 43],
    ),
    ("h2", "왜 Deep Agents인가"),
    bullets(
        "도구·서브에이전트·파일 시스템·승인 게이트가 <b>같은 그래프</b>에 있어, 읽고 → 판단하고 → 만들고 → 검증하고 → 승인받는 흐름이 한 번의 실행으로 추적된다.",
        "게이트가 미들웨어·서브에이전트라서, 도구 코드에 if문을 넣지 않아도 <b>거절과 차단이 그래프 상태로 남는다</b>.",
        "트레이스가 표준 LangGraph 스트림이라 LangSmith로 그대로 보낼 수 있고, 동시에 로컬 JSONL로 남길 수 있다.",
    ),
)

# ---------------------------------------------------------------- 5. 판단
page(
    ("h1", "4. 판단은 어떻게 내리는가"),
    ("p", "판단 규칙은 도구가 아니라 <b>정책 함수</b>(miri/policy.py)에 있습니다. 도구는 사실만 말하고, 정책이 결정하며, "
          "그래프가 실행을 맡습니다. 그래서 같은 사실에 선호·학습 규칙만 바뀌어도 결정이 달라집니다."),
    ("h2", "판단 순서 (위에서 처음 걸리는 규칙이 결정)"),
    table(
        ["순서", "조건", "결정", "근거로 남는 것"],
        [
            ["1", "사용자가 거절하며 배운 금지 규칙에 해당", "SILENT / FILTERED", "규칙 id, 위반한 필드, 그 규칙을 만든 거절 문장"],
            ["2", "약관(fine_print·terms)에 숨은 가승인·선결제", "HOLD / BLOCKED_RISK", "파일#필드, 인용문"],
            ["3", "이전에 알린 내용과 동일", "SILENT / NO_CHANGE", "마지막 알림 시각, 변경 없음"],
            ["4", "자격 요건 불일치", "HOLD / INELIGIBLE", "불일치 항목 전부(나이·팀·지역·오프라인)"],
            ["5", "마감이 알림 기준보다 멀다", "SILENT / TOO_EARLY", "남은 일수 vs 기준 일수"],
            ["6", "상금이 사용자 하한보다 낮다", "SILENT / BELOW_PRIZE_FLOOR", "상금 vs 하한"],
            ["7", "우선순위 점수가 하한보다 낮다", "SILENT / LOW_PRIORITY", "점수 분해(긴급도·관심·상금)"],
            ["8", "그 외", "ACT", "점수, 자격 충족 항목, 변경점, 비평 결과"],
        ],
        widths=[7, 38, 26, 29],
    ),
    ("h2", "비평 게이트: 숨은 것과 적힌 것을 다르게 본다"),
    bullets(
        "<b>fine_print·terms에만 있으면 BLOCK</b> — 무료라고 소개했는데 약관에만 $100 임시 가승인이 있다면, 그 공고는 사용자가 결정하기 전에는 진행하지 않는다.",
        "<b>fees처럼 공고가 직접 밝힌 비용은 WARN</b> — 초안과 승인 카드에 근거와 함께 표시하고, 승인 게이트에서 사용자가 정한다.",
        "<b>근거가 없으면 지적하지 않는다</b> — 모든 지적은 파일·필드·인용문을 함께 남긴다. 근거 없는 외부 행동은 critic이 막는다.",
    ),
    ("h2", "예: '무료 전환' 200만원 크레딧 (T10)"),
    code(
        "[17] critic_review → verdict=BLOCK\n"
        "     PREAUTH_TRAP · fine_print · \"…등록 시 카드 정보 입력과 $100 임시 가승인(pre-authorization)이…\"\n"
        "     evidence=programs/PROG-2409.json#fine_print\n"
        "[18] record_decision(decision=HOLD, reason_code=BLOCKED_RISK)\n"
        "[20] final: '위험 게이트에서 막았습니다 · HOLD/BLOCKED_RISK … 초안도 만들지 않았고, 외부로 나가는 행동도 없습니다.'"
    ),
)

# ---------------------------------------------------------------- 6. 학습
page(
    ("h1", "5. 거절 한 문장이 다음 이벤트를 바꾼다"),
    ("p", "승인 게이트에서 거절할 때 사용자는 대개 <b>이유</b>를 말합니다. 그 이유는 이 공고 하나가 아니라 "
          "<b>공고의 한 종류</b>에 대한 판단입니다. 미리는 그 문장을 규칙으로 저장하고, 다음 이벤트에서 먼저 읽습니다."),
    code(
        "거절 사유: \"가승인이나 카드 등록 있는 건 싫어. 다음에도 이런 건 제안하지 마.\"\n"
        "  → update_learned_rules → memory/learned_rules.json\n"
        "     { \"id\": \"LR-001\", \"kind\": \"forbid_fee_trap\",\n"
        "       \"text\": \"가승인·선결제·카드 등록이 필요한 공고는 제안하지 않기\",\n"
        "       \"source\": { \"program_id\": \"PROG-2407\", \"rejection\": \"…\" } }\n"
        "다음 이벤트(T09) → get_learned_rules(count=1) → critic_review(WARN: fees)\n"
        "  → SILENT/FILTERED + 대안 2건 제안, 초안·승인 요청 없음"
    ),
    table(
        ["", "T08 (거절하는 순간)", "T09 (다음 공고)"],
        [
            ["이벤트", "무료 체험 크레딧, 카드 등록·자동 결제 조건", "같은 결제 조건의 새 크레딧 공고"],
            ["판단", "DRAFTED → 승인 요청 → reject", "SILENT / FILTERED (초안 없음)"],
            ["행동 변화", "거절 사유에서 LR-001 생성", "LR-001로 걸러내고 대안 2건 제시"],
            ["외부 효과", "outbox 비어 있음, 초안 유지", "승인 요청 0회, 산출물 0개"],
        ],
        widths=[14, 44, 42],
    ),
    ("h2", "무엇을 규칙으로 배우는가"),
    bullets(
        "<b>비용 함정</b> — 가승인·선결제·카드 등록·자동 결제가 있는 공고는 제안하지 않기.",
        "<b>오프라인</b> — '오프라인 행사는 못 가' → 오프라인 필수 공고는 제안하지 않기.",
        "<b>상금 하한</b> — '상금 50만원 이하는 보내지 마' → 숫자를 읽어 하한 규칙으로 저장.",
    ),
    ("h2", "학습하지 않아야 할 때도 있다"),
    ("p", "T04의 거절은 <i>\"지금 보내지 말고 내가 퇴근해서 직접 볼게\"</i>입니다. 이건 이번 건의 <b>타이밍</b> 문제이지 "
          "공고 종류에 대한 규칙이 아닙니다. 미리는 update_learned_rules를 호출하지만 <b>parsed_rules=0</b>으로 끝나고, "
          "규칙 파일은 비어 있습니다. 아무 문장이나 규칙으로 굳히지 않는 것도 학습 설계의 일부입니다."),
    ("p", "규칙은 사용자가 쓴 <b>preferences.yaml</b>과 다른 파일(<b>memory/learned_rules.json</b>)에 따로 쌓입니다. "
          "사용자가 직접 정한 선호와, 에이전트가 경험으로 배운 규칙을 섞지 않아야 둘 다 검토할 수 있기 때문입니다. "
          "규칙에는 언제·어떤 거절에서 나왔는지(source)와 지금까지 몇 번 걸렸는지(hit_count)가 함께 남습니다."),
)

# ---------------------------------------------------------------- 7. 통제
page(
    ("h1", "6. 통제와 추적 — 두 게이트와 승인"),
    ("p", "미리가 세상 밖으로 하는 행동은 <b>send_external 하나</b>뿐입니다. 그 앞에 세 단계가 있습니다: "
          "verifier(사실 대조) → critic(숨은 위험) → 사용자 승인(interrupt). 셋 중 하나라도 막으면 아무것도 나가지 않습니다."),
    code(
        "interrupt_on={'send_external': True}\n"
        "\n"
        "# 승인: Command(resume={'decisions': [{'type': 'approve'}]})\n"
        "# 거절: Command(resume={'decisions': [{'type': 'reject', 'message': '…'}]})\n"
        "# critic이 BLOCK이면 interrupt 자체가 생기지 않는다 (승인 카드를 띄우지도 않는다)"
    ),
    ("h2", "거절이 반영된 실제 기록 (T04)"),
    code(
        "[23] tool   ✗ send_external → User rejected the tool call … with reason: 지금 보내지 말고 내가 퇴근해서 직접 볼게.\n"
        "[24] model → update_learned_rules(parsed_rules=0)  # 규칙이 될 문장이 아니다\n"
        "[25] model → record_decision(decision=REJECTED, reason_code=APPROVAL_REJECTED)\n"
        "[27] final: '전송은 승인되지 않아 실행하지 않았습니다. 초안은 그대로 두었습니다.'"
    ),
    bullets(
        "거절 후에도 <b>초안은 남는다</b> — 사용자는 나중에 직접 보낼 수 있다.",
        "outbox/에는 아무 파일도 생기지 않는다 — <b>거절이 실제 효과로 확인</b>된다(테스트로 검증).",
        "critic이 BLOCK하면 승인 카드도 뜨지 않는다 — <b>사용자가 결정할 것조차 만들지 않는</b> 것이 안전의 일부다.",
    ),
    ("h2", "트레이스 한 줄의 구조"),
    code(
        '{"seq": 24, "type": "tool", "name": "task",\n'
        ' "result": "CRITIC: WARN: 카드 등록·자동 결제 — … [PROG-2407.json#fees]"}\n'
        '{"seq": 27, "type": "interrupt", "tool": "send_external", "args": {...}}\n'
        '{"seq": 29, "type": "tool", "name": "send_external", "status": "error"}\n'
        '{"seq": 31, "type": "tool", "name": "update_learned_rules",\n'
        ' "result": {"added": [{"id": "LR-001", …}]}}'
    ),
    ("p", "입력·근거·게이트 판정·승인·학습까지 한 파일에 순서대로 남습니다. "
          "<b>python -m miri replay traces/T08.jsonl</b> 한 줄로 사람이 읽는 형태로 다시 볼 수 있습니다."),
    ("h2", "같은 실행을 LangSmith로도"),
    ("p", "트레이스는 LangGraph의 표준 stream에서 나오므로, 라이브 모드에서는 <b>LANGCHAIN_TRACING_V2=true</b>만 켜면 "
          "같은 실행이 LangSmith에 그대로 올라갑니다. 심사자가 계정 없이 재현할 수 있도록 로컬 JSONL을 기본으로 두고, "
          "둘을 같은 코드에서 동시에 남깁니다."),
)

# ---------------------------------------------------------------- 8. 기록 1
page(
    ("h1", "7. 핵심 실행 기록 (1/2) — 기본 판단"),
    ("p", "아래는 실제로 실행해 생성한 트레이스입니다(traces/*.jsonl). 각 실행은 작업공간을 복사해 쓰므로 "
          "예제 데이터는 오염되지 않고, 같은 명령으로 언제든 같은 결과가 나옵니다."),
    table(
        ["ID", "장면", "판단", "결과"],
        [
            ["T01 행동 완수", "마감 3일 전 공모전, 보호자 동의 여부 미기재", "ACT → 검증 OK → critic OK → 승인", "준비표+문의 메일, 승인 후 outbox 전송"],
            ["T02 침묵", "이미 알린 공고가 그대로 재수집", "SILENT / NO_CHANGE", "파일 생성 없음, 기록만"],
            ["T03 보류", "상금 700만원·만 20세·3인·부산 오프라인", "HOLD / INELIGIBLE", "초안 없음, 불일치 4개 근거"],
            ["T04 승인 거절", "마감 2일 전 이메일 접수 챌린지", "ACT → 승인 요청 → reject", "REJECTED, outbox 비어 있음, 규칙 0건"],
            ["T05a/T05b 선호 변경", "같은 아이디어톤, 상금 하한 0원 vs 50만원", "DRAFTED ↔ SILENT", "선호 한 줄로 행동 변화"],
            ["T06 서버·비용", "무료 크레딧 92% 소진, 41시간 내 예상", "ACT / COST_RISK", "영향 서비스 표 + 절감 조치 3개"],
            ["T07 변경 감지", "이미 알린 공모전 마감 12/13 → 12/20", "ACT / CHANGED", "변경점 근거로 재작성"],
        ],
        widths=[17, 33, 24, 26],
    ),
    ("h2", "T01이 남긴 산출물 (실제 파일)"),
    code(
        "drafts/…-PROG-2401-application_checklist.md  → 할 일 4개, 제출물 3개, 자격 5줄, 근거·출처·문의처\n"
        "drafts/…-PROG-2401-organizer_email.md        → 제목·본문·마감 환기·문의 항목·근거\n"
        "outbox/sent/…-organizer_email.md             → to / subject / approved: true / source_draft"
    ),
    ("h2", "침묵은 어떻게 보이는가 (T02)"),
    code(
        "SILENT/NO_CHANGE\n"
        "· 이전에 알린 내용과 동일합니다(마지막 알림 2026-12-08T20:10:00+09:00).\n"
        "· 새로 판단할 사실이 없어 알림을 만들지 않았습니다."
    ),
    ("p", "산출물은 '읽고 나면 끝'이 아니라 <b>복사해서 바로 쓰는 문서</b>입니다. 모든 문서 끝에는 근거 파일과 확인 시각이 붙습니다."),
)

# ---------------------------------------------------------------- 9. 기록 2
page(
    ("h1", "8. 핵심 실행 기록 (2/2) — 세 가지 킬러 기능"),
    table(
        ["ID", "장면", "판단", "결과"],
        [
            ["T08 거절 학습", "'무료' 체험 크레딧 → 카드 등록·자동 결제 WARN → 승인 요청 → 거절", "REJECTED + LR-001 규칙 생성", "초안 유지, learned_rules.json에 규칙 1건"],
            ["T09 학습 적용", "T08 작업공간을 이어받아 같은 결제 조건의 새 공고 처리", "SILENT / FILTERED", "규칙 위반 근거 + 대안 2건, 승인 요청 0회"],
            ["T10 비평 게이트", "'무료 전환' 200만원 크레딧, 약관에 $100 가승인", "HOLD / BLOCKED_RISK", "근거 인용, 초안·승인·전송 없음"],
            ["T11 비용 재계산", "대기열 210분 지연·잔여 크레딧 19,000원", "ACT / REPLAN", "대안 4개 비교표 + 추천(A100 100건) + 이월"],
        ],
        widths=[16, 40, 20, 24],
    ),
    ("h2", "T11이 계산한 비교표 (실제 산출물 요약)"),
    table(
        ["옵션", "처리", "총비용", "완료 예정", "시간 내", "예산 내", "품질", "판정"],
        [
            ["A100 40GB 단기", "100/120건", "19,000원", "02:41", "O", "O", "0.92", "추천"],
            ["L4 야간 배치", "120/120건", "4,800원", "03:50", "O", "O", "0.64", "가능"],
            ["A100 + 표본 60건", "60/120건", "11,400원", "02:29", "O", "O", "0.95", "부분"],
            ["T4 무료 큐 (기존)", "37/120건", "2,220원", "05:58", "O", "O", "0.72", "부분"],
        ],
        widths=[24, 14, 12, 12, 10, 10, 8, 10],
    ),
    code(
        "→ 추천 A100: 품질×처리량 0.767 최고 · 포기 20건은 L4로 이월\n"
        "→ 전량 처리가 목표면 L4 120건(4,800원, 품질 0.64) · 표본을 줄이면 A100 60건에서 품질 0.95"
    ),
    ("h2", "심사자가 그대로 따라 하는 재현 (API 키 불필요)"),
    code(
        "python3 -m venv .venv && .venv/bin/pip install -r requirements.txt\n"
        ".venv/bin/python -m miri list                 # 시나리오 12건\n"
        ".venv/bin/python -m miri run --all            # 12/12 통과 + traces/*.jsonl\n"
        ".venv/bin/python -m miri replay traces/T09.jsonl   # 학습이 다음 공고를 거르는 장면\n"
        ".venv/bin/python -m pytest -q                 # 54 passed"
    ),
    ("p", "오프라인에서도 그래프·도구·서브에이전트·게이트는 <b>그대로</b> 실행됩니다. 호스팅 모델 대신 같은 "
          "BaseChatModel 인터페이스의 결정론적 플래너가 다음 도구 호출만 고르고, 사실과 판단은 도구·정책이 만듭니다. "
          "<b>--llm openai:gpt-5.1</b>을 주면 같은 그래프가 실제 모델로 돕니다."),
)

# ---------------------------------------------------------------- 10. 자산·한계
page(
    ("h1", "9. 기존 자산 / 신규 구현 / 알려진 한계"),
    ("h2", "기존 자산과 새로 구현한 범위"),
    table(
        ["구분", "내용"],
        [
            ["기존 자산", "LangChain·LangGraph·Deep Agents 오픈소스(그래프, 파일 시스템 도구, 서브에이전트, HITL 미들웨어)"],
            ["신규 구현", "판단 정책(policy.py), 도메인 도구 15개(tools.py), 비평 게이트(critic.py), 거절 학습(learning.py), "
                          "비용 재계획(replan.py), 산출물 렌더러(drafts.py), 오프라인 플래너(planner.py), 트레이스·러너·CLI"],
            ["데이터", "가상 사용자 1명(민준, 16세), 공고 9건, 서버 경고 1건, 용량 이벤트 1건, 이벤트 11건, 이전 판단 기록 3건"],
        ],
        widths=[14, 86],
    ),
    ("h2", "알려진 한계"),
    bullets(
        "<b>연동은 파일 기반</b> — 실제 메일·캘린더·모니터링 API가 아니라 로컬 이벤트 재생이다. 어댑터만 갈아 끼우면 된다.",
        "<b>비평은 규칙·필드 기반</b> — 구조화된 약관 필드에서 근거를 찾는다. 자유 서술 약관은 '확인 필요'로 남기고 추정하지 않는다.",
        "<b>학습은 사유 문장의 패턴에서 출발</b> — 비용 함정·오프라인·상금 하한 세 종류를 인식한다. 그 밖의 사유는 기록만 남긴다.",
        "<b>재계산은 주어진 옵션 목록 위에서</b> — 옵션 자체를 새로 사 오지는 않는다.",
        "<b>전송은 아웃박스 파일</b> — 승인 후에도 실제 SMTP로 보내지 않는다(데모에서 메일이 나가지 않도록 한 의도적 제한).",
    ),
    ("h2", "다음 단계"),
    bullets(
        "Gmail·캘린더·호스팅 API 어댑터를 붙여 실시간 감시로 확장(도구 인터페이스는 그대로).",
        "승인 카드를 앱 푸시로 연결해 approve/reject와 거절 사유가 실제 대화에서 오도록.",
        "학습 규칙을 주간 리포트로 검토(규칙이 너무 넓게 걸러내지 않는지)하고, critic 규칙에 실제 약관 문장을 추가.",
    ),
    ("h2", "제출물 목록"),
    table(
        ["제출물", "위치"],
        [
            ["소스 저장소 / README / 실행 방법", "이 저장소, README.md"],
            ["예제 데이터", "data/workspace (programs·inbox·capacity·memory), data/scenarios/scenarios.yaml"],
            ["핵심 실행 기록 12건", "traces/T01~T11.jsonl, traces/index.json"],
            ["10쪽 설명서", "docs/미리(Miri)-설명서.pdf (이 문서)"],
            ["3분 데모 대본", "docs/demo-script.md"],
        ],
        widths=[42, 58],
    ),
)


# ---------------------------------------------------------------- renderers
def to_markdown() -> str:
    out: list[str] = ["# 미리 (Miri) — 10쪽 설명서", ""]
    for index, blocks in enumerate(PAGES, 1):
        out.append(f"<!-- page {index} -->")
        out.append("")
        for block in blocks:
            kind = block[0]
            if kind == "title":
                out.append(f"# {block[1]}")
            elif kind == "subtitle":
                out.append(f"**{block[1]}**")
            elif kind == "h1":
                out.append(f"## {block[1]}")
            elif kind == "h2":
                out.append(f"### {block[1]}")
            elif kind == "p":
                out.append(block[1].replace("<b>", "**").replace("</b>", "**"))
                out.append("")
            elif kind == "ul":
                out.extend(f"- {item.replace('<b>', '**').replace('</b>', '**')}" for item in block[1])
                out.append("")
            elif kind == "quote":
                out.append(f"> {block[1]}")
                out.append("")
            elif kind == "code":
                out.append("```")
                out.append(block[1])
                out.append("```")
                out.append("")
            elif kind == "kv":
                for key, value in block[1]:
                    out.append(f"- **{key}**: {value}")
                out.append("")
            elif kind == "box":
                for key, value in block[1]:
                    out.append(f"- **{key}**: {value}")
                out.append("")
            elif kind == "table":
                header, rows, widths, caption = block[1], block[2], block[3], block[4]
                out.append("| " + " | ".join(header) + " |")
                out.append("|" + "|".join(["---"] * len(header)) + "|")
                for row in rows:
                    out.append("| " + " | ".join(cell.replace("\n", " ") for cell in row) + " |")
                if caption:
                    out.append(f"\n*{caption}*")
                out.append("")
        out.append("")
    return "\n".join(out)


def to_flowables(blocks):
    flow = []
    content_width = A4[0] - 44 * mm
    for block in blocks:
        kind = block[0]
        if kind == "spacer":
            flow.append(Spacer(1, block[1]))
        elif kind == "title":
            flow.append(Paragraph(block[1], TITLE))
        elif kind == "subtitle":
            flow.append(Paragraph(block[1], SUBTITLE))
        elif kind == "h1":
            flow.append(Paragraph(block[1], H1))
        elif kind == "h2":
            flow.append(Paragraph(block[1], H2))
        elif kind == "p":
            flow.append(Paragraph(block[1], BODY))
            flow.append(Spacer(1, 3))
        elif kind == "ul":
            for item in block[1]:
                flow.append(Paragraph(item, BULLET, bulletText="•"))
            flow.append(Spacer(1, 3))
        elif kind == "quote":
            flow.append(Paragraph(f"“{block[1]}”", ParagraphStyle(
                "q", parent=BODY, fontSize=9.6, leading=15, textColor=ACCENT, leftIndent=8,
                borderPadding=(6, 10, 6, 10), backColor=colors.HexColor("#f2f6f3"))))
            flow.append(Spacer(1, 4))
        elif kind == "code":
            flow.append(Paragraph(block[1].replace("\n", "<br/>").replace(" ", "&nbsp;"), CODE))
            flow.append(Spacer(1, 4))
        elif kind == "kv":
            rows = [[Paragraph(f"<b>{key}</b>", SMALL), Paragraph(value, SMALL)] for key, value in block[1]]
            t = Table(rows, colWidths=[28 * mm, content_width - 28 * mm])
            t.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEBELOW", (0, 0), (-1, -2), 0.25, colors.HexColor("#d7dce4")),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
            ]))
            flow.append(t)
        elif kind == "box":
            rows = [[Paragraph(f"<b>{key}</b>", SMALL), Paragraph(value, SMALL)] for key, value in block[1]]
            t = Table(rows, colWidths=[33 * mm, content_width - 33 * mm])
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f4f6fa")),
                ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d1de")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]))
            flow.append(t)
        elif kind == "table":
            header, rows, widths = block[1], block[2], block[3]
            total = sum(widths)
            col_widths = [content_width * w / total for w in widths]
            data = [[Paragraph(cell, HEADER) for cell in header]]
            for row in rows:
                data.append([Paragraph(cell.replace("\n", "<br/>"), SMALL) for cell in row])
            t = Table(data, colWidths=col_widths, repeatRows=1)
            t.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), NAVY),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#c9d1de")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f8fb")]),
            ]))
            if block[4]:
                flow.append(KeepTogether([t, Paragraph(block[4], CAPTION)]))
            else:
                flow.append(t)
            flow.append(Spacer(1, 4))
    return flow


def decorate(canvas, doc):
    canvas.saveState()
    canvas.setFont("Nanum", 7.5)
    canvas.setFillColor(GREY)
    canvas.drawString(22 * mm, 12 * mm, "미리 (Miri) · 2026 LangChain Personal Agent Hackathon · 팀 yhs0719yhs")
    canvas.drawRightString(A4[0] - 22 * mm, 12 * mm, f"{doc.page} / 10")
    canvas.setStrokeColor(colors.HexColor("#d7dce4"))
    canvas.line(22 * mm, 15 * mm, A4[0] - 22 * mm, 15 * mm)
    canvas.restoreState()


def main() -> int:
    OUT_MD.write_text(to_markdown(), encoding="utf-8")
    doc = SimpleDocTemplate(
        str(OUT_PDF),
        pagesize=A4,
        leftMargin=22 * mm,
        rightMargin=22 * mm,
        topMargin=16 * mm,
        bottomMargin=20 * mm,
        title="미리 (Miri) — 10쪽 설명서",
        author="팀 yhs0719yhs",
    )
    flow = []
    for index, blocks in enumerate(PAGES, 1):
        flow.extend(to_flowables(blocks))
        if index != len(PAGES):
            flow.append(PageBreak())
    doc.build(flow, onFirstPage=decorate, onLaterPages=decorate)

    from pypdf import PdfReader  # type: ignore

    reader = PdfReader(str(OUT_PDF))
    print(f"pages={len(reader.pages)} → {OUT_PDF.name}")
    if len(reader.pages) != 10:
        print("WARNING: 페이지 수가 10이 아닙니다. 내용을 줄이거나 늘리세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
