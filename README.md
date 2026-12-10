# 미리 (Miri) — 막아야 할 위험은 막고, 거절은 배우고, 예산이 바뀌면 다시 계산하는 개인 비서

> 2026 LangChain Personal Agent Hackathon 제출작 · 팀 `yhs0719yhs`
> LangChain · LangGraph · **Deep Agents** 기반, 오프라인에서도 그대로 재현됩니다.
> 저장소: <https://github.com/yhs0719yhs/miri-personal-agent>

미리는 한 사람의 **기회 공고·마감·서버 비용**을 대신 지켜봅니다. 새로 판단할 사실이 없으면 아무것도 하지 않고,
실행할 가치가 있으면 **바로 쓸 수 있는 결과물**(제출 준비표, 문의 메일 초안, 비용 대응 계획, 대안 비교표)을 만들어 둡니다.
사용자 공간 밖으로 나가는 행동은 **두 게이트(verifier·critic)와 승인**을 모두 통과해야 실행됩니다.

이번 버전의 세 가지 킬러 기능:

| 기능 | 한 줄 | 근거가 남는 방식 |
| --- | --- | --- |
| **비평·리스크 게이트** | '무료' 뒤에 숨은 가승인·선결제·자동 결제를 찾아 근거와 함께 막는다 | `critic_review` 도구 + `critic` 서브에이전트, `파일#필드` + 인용문 |
| **거절 이유 자동 학습** | 거절 사유를 `learned_rules`로 저장하고, 다음 공고를 자동으로 거르거나 대안을 제시한다 | `update_learned_rules` → `get_learned_rules` → `SILENT/FILTERED` |
| **비용·대안 자동 재계산** | 대기열·잔액·마감이 바뀌면 남은 예산·시간·품질로 대안 비교표를 다시 만든다 | `replan_budget` → `drafts/*-budget_replan.md` |

```
입력(이벤트) → 원문·프로필·선호·학습 규칙·이전 기록 읽기 → 사실 확인 + 위험 검토
            → 판단(ACT/HOLD/SILENT) → 초안 작성 → verifier → critic → [승인] → 외부 전송 → 기록
```

### 데모 영상 (2:48 · 1080p)

[`dist/miri-demo.mp4`](dist/miri-demo.mp4) — 실제 `python -m miri replay` 출력 화면을 그대로 쓰고,
그 위에 모션 그래픽 자막을 얹어 만들었습니다. 화면에 나오는 도구 호출·판단·경고는 모두
`traces/*.jsonl`의 실제 실행 기록입니다(합성한 대사가 아닙니다).

| 구간 | 장면 | 무엇을 보여 주는가 |
| --- | --- | --- |
| 0:00–0:21 | 문제 | 알림 과다 · '무료'의 숨은 조건 · 배우지 않는 비서 |
| 0:21–0:41 | 미리 소개 | 입력→판단→두 게이트→승인→기록 파이프라인, `create_deep_agent` 구성 |
| 0:41–1:09 | 정상 작동 (T01) | 원문 읽기 → 자격·우선순위 → 초안 2종 → verifier/critic → 승인 → `outbox/sent/` |
| 1:09–1:33 | 위험 게이트 (T10) | 약관 속 `$100` 임시 가승인 → `BLOCK` → `HOLD/BLOCKED_RISK`, 초안·승인 카드 없음 |
| 1:33–2:03 | 거절 학습 (T08→T09) | 거절 사유 → `LR-001` → 다음 공고 `SILENT/FILTERED` + 대안 2건 |
| 2:03–2:29 | 비용 재계산 (T11) | 대안 4개 비교표, A100 100건 추천, 20건 이월(L4) |
| 2:29–2:48 | 결과 | 실행 기록 12건 · 테스트 54개 · API 키 0 |

대본과 촬영용 커맨드는 [`docs/demo-script.md`](docs/demo-script.md)에 있습니다.

---

## 1. 30초 안에 돌려 보기

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

.venv/bin/python -m miri list                    # 시나리오 12건
.venv/bin/python -m miri run --all               # 12/12 PASS + traces/*.jsonl 생성
.venv/bin/python -m miri replay traces/T09.jsonl # 거절 학습이 다음 공고를 거르는 장면
.venv/bin/python -m pytest -q                    # 54 passed
```

**API 키가 필요 없습니다.** Deep Agents 그래프·도구·서브에이전트·승인 게이트는 그대로 실행되고,
호스팅 모델 자리에 결정론적 플래너(`miri/planner.py`)가 들어갑니다([§6](#6-왜-키-없이도-돌아가는가)).

---

## 2. 무엇을 해결하는가

| 지금 | 미리 |
| --- | --- |
| 공고를 여러 사이트에서 직접 찾고, 자격을 읽고, 마감을 계산한다 | 마감 10일 이내 + 자격 충족일 때만 알리고, 준비표·체크리스트·문의 항목까지 만들어 둔다 |
| '무료 체험'을 믿고 신청했다가 카드 청구를 나중에 본다 | 약관의 가승인·선결제·자동 결제를 **근거와 함께 찾아** 진행을 멈춘다 (`HOLD/BLOCKED_RISK`) |
| '가승인 있는 건 싫어'라고 거절해도 다음 주에 또 온다 | 거절 사유를 **규칙으로 배워** 같은 유형은 초안 없이 거르고 대안을 제시한다 (`SILENT/FILTERED`) |
| 같은 공지가 다시 올라오면 같은 판단을 반복한다 | 이전 알림과 내용이 같으면 **침묵**하고 기록만 남긴다 |
| 상금이 커서 일단 읽어 본다 (대부분 자격 미달) | 자격 불일치 항목을 근거로 **보류**, 초안은 만들지 않는다 |
| 대기열이 밀리거나 크레딧이 줄면 감으로 옵션을 바꾼다 | 남은 예산·시간·품질로 **대안 비교표**를 다시 계산해 추천과 포기할 것을 함께 보여준다 |
| 메일·제출은 자동화가 무섭다 | 외부 전송은 `send_external` 하나뿐이고, **두 게이트 + 승인/거절**이 그래프에 기록된다 |

---

## 3. 세 가지 킬러 기능

### 3-1. 비평·리스크 게이트 (`miri/critic.py`)

검증(verifier)이 "초안이 원문과 맞는가"를 본다면, 비평(critic)은 **"원문이 말하지 않은 것은 무엇인가"**를 봅니다.

* `fine_print`·`terms`(숨은 약관)에만 가승인·선결제·보증금이 있으면 **BLOCK** → `HOLD/BLOCKED_RISK`, 초안도 승인 카드도 만들지 않는다.
* `fees`처럼 공고가 직접 밝힌 비용은 **WARN** → 초안과 승인 카드에 `[위험 경고]`로 표시하고 사용자가 정한다.
* **근거가 없으면 지적하지 않습니다.** 모든 지적은 `programs/PROG-2409.json#fine_print` 같은 필드와 인용문을 함께 남깁니다.
* 게이트는 두 번 작동합니다: 판단 전 `critic_review` 도구(초안 생성 자체를 막음)와, 전송 직전 `critic` 서브에이전트(초안이 근거·경고를 갖췄는지 확인).

### 3-2. 거절 이유 자동 학습 (`miri/learning.py`)

승인 게이트에서 거절하며 남긴 사유는 **이 공고 하나가 아니라 공고의 한 종류**에 대한 판단입니다.

```
거절: "가승인이나 카드 등록 있는 건 싫어. 다음에도 이런 건 제안하지 마."
  → update_learned_rules(rejection_reason=…)
  → memory/learned_rules.json
     { "id": "LR-001", "kind": "forbid_fee_trap",
       "text": "가승인·선결제·카드 등록이 필요한 공고는 제안하지 않기",
       "source": { "program_id": "PROG-2407", "rejection": "…" }, "hit_count": 0 }
```

다음 이벤트에서 `get_learned_rules`가 이 파일을 읽고, `judge_opportunity`가 가장 먼저 적용합니다.
걸리면 `SILENT/FILTERED`로 초안·승인 요청 없이 넘어가고, `suggest_alternatives`가 **지금 조건에 맞는 대안**을 찾아 함께 제시합니다.

* 배우는 규칙: **비용 함정**(가승인·선결제·카드 등록), **오프라인**, **상금 하한**(문장에서 숫자를 읽음).
* 배우지 **않아야** 할 때도 있습니다. "지금 보내지 말고 내가 퇴근해서 직접 볼게"(T04)는 타이밍 문제이므로 `parsed_rules=0`으로 끝나고 규칙 파일은 비어 있습니다.
* 규칙은 사용자가 쓴 `preferences.yaml`과 **다른 파일**에 쌓입니다. 사용자가 정한 선호와, 에이전트가 경험으로 배운 규칙을 섞지 않아야 둘 다 검토할 수 있습니다.

### 3-3. 비용·대안 자동 재계산 (`miri/replan.py`)

대기열 지연·잔액 감소·마감 변경 이벤트가 오면, 각 옵션에 대해 **예산 한도와 시간 한도 중 먼저 걸리는 것**으로 실제 처리량을 계산합니다.

* `처리량 = min(필요량, 예산//단가, 남은시간×병렬÷건당지연)`
* `점수 = 품질 × 처리율` — "전량을 낮은 품질로"와 "3/4을 높은 품질로"를 한 줄에서 비교
* 산출물: 마크다운 비교표 + 추천 이유 + **포기하는 것** + 남은 건수의 이월 계획
* 지금 계획이 여전히 마감·예산 안에서 전량 처리 가능하면 아무것도 만들지 않습니다(`SILENT/NO_CHANGE`).

---

## 4. 저장소 구조

```
miri/
  agent.py      # create_deep_agent 구성 (도구·서브에이전트 2개·승인 게이트·파일 시스템 백엔드)
  planner.py    # BaseChatModel 구현: 오프라인 결정론적 플래너 (+ 라이브 모델 팩토리)
  policy.py     # 판단 정책: FILTERED/BLOCKED_RISK/중복/자격/우선순위/비용 재계산 (순수 함수)
  critic.py     # 비평 게이트: 숨은 가승인·선결제·자동 결제 스캔 + 근거
  learning.py   # 거절 사유 → 규칙 파싱·병합·매칭
  replan.py     # 예산·지연·품질 대안 재계산
  tools.py      # 도메인 도구 15개 (모두 JSON 반환 → 트레이스에 근거가 남는다)
  drafts.py     # 산출물 렌더러 (준비표·문의 메일·제출 메일·비용 계획·대안 비교표)
  runner.py     # 시나리오 실행기: 작업공간 복사(연쇄 실행 포함) → 실행 → 승인 응답 → 기대값 검증
  trace.py      # JSONL 트레이스 기록/재생
  cli.py        # python -m miri
data/
  workspace/    # 예제 데이터: profile, preferences, programs(9), incidents, capacity, inbox(11), memory, state
  scenarios/    # 시나리오 12건 정의 + 기대값
traces/         # 실행 기록 12건 (T01~T11 + T05a/T05b, index.json)
runs/           # 실행별 작업공간 사본과 summary.json
docs/           # 10쪽 설명서(PDF/MD), 3분 데모 대본, PDF 빌드 스크립트
tests/          # 정책·도구·시나리오·critic·learning·replan 테스트 54개
scripts/        # 제출용 ZIP 묶음 (python scripts/package.py)
```

---

## 5. Deep Agents가 하는 일

| 단계 | 구현 | 근거가 남는 방식 |
| --- | --- | --- |
| 원문 확인 | 내장 `read_file`로 `inbox/EV-*.json`을 그대로 읽음 | 트레이스 `tool` 행에 원문 |
| 사용자 맥락 | `read_file`로 `profile/persona.json`, `preferences.yaml`, `memory/learned_rules.json` | 어떤 선호·규칙으로 판단했는지 |
| 사실 확인 | `get_program` `check_eligibility` `check_history` `score_priority` | 각 도구의 JSON 결과 |
| 위험 검토 | `critic_review` (+ 전송 직전 `critic` 서브에이전트) | `파일#필드` + 인용문, BLOCK/WARN/OK |
| 판단 | `miri/policy.py` (도구가 아니라 정책이 결정) | `reason_code` (READY/FILTERED/BLOCKED_RISK/…) |
| 산출물 | `prepare_draft` → `drafts/*.md` | 초안 경로와 길이 |
| 검증 | `verifier` 서브에이전트가 초안과 원본을 다시 대조 | `VERDICT: OK` / `ISSUE` |
| 통제 | `interrupt_on={"send_external": True}` + `Command(resume=…)` | `interrupt` / `resume` 행 |
| 학습 | 거절 사유 → `update_learned_rules` → `memory/learned_rules.json` | 규칙 id·source·hit_count |
| 기록 | `record_decision` → `memory/action_log.jsonl`, `state/watch_state.json` | 다음 판단의 입력이 됨 |

에이전트가 스스로 파일을 읽고 쓰는 것은 Deep Agents의 파일 시스템 미들웨어(`FilesystemBackend`)를 통해서이며,
도구는 15개 모두 JSON만 돌려줘서 **"무엇을 보고 판단했는지"가 트레이스에 그대로 남습니다.**

---

## 6. 왜 키 없이도 돌아가는가

Deep Agents는 `BaseChatModel`이면 무엇이든 받습니다. 이 제출물의 기본 모델은 같은 인터페이스를 구현한
**결정론적 플래너**입니다:

* 도구가 **사실**을 만들고, `policy.py`가 **판단**을 만들고, 플래너는 그 사실·판단을 읽어 **다음 도구 호출**만 고릅니다.
* 그래서 실행이 결정론적이고(같은 입력 → 같은 트레이스), 심사자가 키 없이 그대로 재현할 수 있습니다.
* 진짜 LLM으로 돌리고 싶으면:

```bash
export OPENAI_API_KEY=...            # 또는 ANTHROPIC_API_KEY 등
.venv/bin/python -m miri run T01 --llm openai:gpt-5.1
```

그래프·도구·서브에이전트·게이트·트레이스 형식은 동일하고, 바뀌는 것은 문장을 만드는 주체뿐입니다.

---

## 7. 실행 기록 12건

| ID | 분류 | 입력 | 판단 | 결과 |
| --- | --- | --- | --- | --- |
| T01 | ① 행동 완수 | 마감 3일 전 공모전, 보호자 동의 여부 미기재 | ACT → 검증 → 비평 → 승인(approve) | 준비표 + 문의 메일 초안, 승인 후 `outbox/sent/` 전송 |
| T02 | ② 침묵 | 이미 알린 공고가 그대로 재수집 | SILENT/NO_CHANGE | 파일 생성 없음, 기록만 |
| T03 | ③ 보류 | 상금 700만원이지만 만 20세·3인·부산 오프라인 | HOLD/INELIGIBLE | 초안 없음, 불일치 4개 근거 |
| T04 | ④ 승인 거절 | 마감 2일 전 이메일 접수 챌린지 | ACT → 승인 요청 → reject | REJECTED, `outbox/` 비어 있음, 규칙 0건 |
| T05a | ⑤ 선호 변경 전 | 상금 30만원 아이디어톤 (기본 선호) | ACT → DRAFTED | 준비표 생성 |
| T05b | ⑤ 선호 변경 후 | 같은 이벤트, `min_prize_krw: 500000` | SILENT/BELOW_PRIZE_FLOOR | 생성 없음 |
| T06 | ⑥ 서버·비용 | 무료 크레딧 92% 소진, 41시간 내 예상 | ACT/COST_RISK → DRAFTED | 영향 서비스 표 + 절감 순 조치 3개 |
| T07 | ⑦ 변경 감지 | 이미 알린 공모전 마감 12/13 → 12/20 | ACT/CHANGED → DRAFTED | 변경점을 근거로 다시 준비표 |
| **T08** | **⑧ 거절 학습** | '무료' 체험 크레딧 — `fees`에 카드 등록·자동 결제 → WARN | ACT → 검증 → 비평 WARN → 승인 요청 → reject | REJECTED, `LR-001` 생성, 초안 유지 |
| **T09** | **⑨ 학습 적용** | T08 작업공간을 이어받아 같은 결제 조건의 새 공고 | SILENT/FILTERED | 규칙 위반 근거 + 대안 2건, 승인 요청 0회 |
| **T10** | **⑩ 비평 게이트** | '무료 전환' 200만원 크레딧, 약관에 $100 임시 가승인 | HOLD/BLOCKED_RISK | 인용 근거, 초안·승인·전송 없음 |
| **T11** | **⑪ 비용 재계산** | 대기열 210분 지연·잔여 크레딧 19,000원·마감 06:00 | ACT/REPLAN → DRAFTED | 대안 4개 비교표 + 추천(A100 100건) + 20건 이월 |

```bash
.venv/bin/python -m miri replay traces/T01.jsonl
```

한 줄 한 줄이 `run_start · model · tool · interrupt · resume · decision · final · run_end` 중 하나이고,
`traces/index.json`에 실행 요약(판단·산출물·기대값 통과 여부)이 들어 있습니다.
라이브 모드에서는 `LANGCHAIN_TRACING_V2=true` 로 LangSmith에도 같은 실행이 올라갑니다.

**T08 → T09는 이어서 실행됩니다.** T09의 시나리오에 `chain_from: T08`이 있어 T08이 남긴 작업공간을 복사해 시작하므로,
T08에서 배운 `LR-001`이 실제로 T09의 판단을 바꿉니다(`run --all`은 선언 순서대로 실행).

---

## 8. 개인화와 학습

`data/workspace/preferences.yaml` (사람이 쓴 선호)

```yaml
notify:
  min_days_before_deadline: 10
  quiet_hours: ["22:00", "07:00"]
opportunity:
  min_prize_krw: 0          # ← 이 값을 500000으로 바꾸면 T05a가 T05b가 된다
  min_priority_score: 40
drafting:
  external_send: approval   # never | approval | auto
infra:
  budget_alert_krw: 5000
  alert_within_hours: 72
```

`data/workspace/memory/learned_rules.json` (에이전트가 배운 규칙)

```json
{ "version": 1,
  "rules": [
    { "id": "LR-001", "kind": "forbid_fee_trap",
      "text": "가승인·선결제·카드 등록이 필요한 공고는 제안하지 않기",
      "source": { "event_id": "EV-20261210-008", "program_id": "PROG-2407",
                  "rejection": "가승인이나 카드 등록 있는 건 싫어. 다음에도 이런 건 제안하지 마." },
      "learned_at": "2026-12-10T20:20+09:00", "hit_count": 0 }
  ] }
```

* **선호** — 상금 하한, 알림 시점, 조용한 시간, 승인 정책 (사용자가 정함)
* **학습** — 거절에서 나온 금지 규칙 (에이전트가 기록, source로 추적)
* **이력** — `memory/action_log.jsonl`이 중복 억제와 재알림 판단의 근거

T05a/T05b(선호 한 줄)와 T08/T09(거절 한 문장)가 같은 코드·같은 그래프에서 **다른 결정**을 내는 것을 그대로 보여 줍니다.

---

## 9. 통제: 두 게이트와 승인

```python
create_deep_agent(
    ...,
    subagents=[verifier, critic],           # 사실 대조 + 숨은 위험
    interrupt_on={"send_external": True},   # 외부 전송은 사람이 결정
    checkpointer=InMemorySaver(),
)
```

* **critic이 BLOCK이면 승인 카드 자체가 뜨지 않습니다.** 사용자가 결정할 것조차 만들지 않는 것이 안전의 일부입니다.
* 승인 → `Command(resume={"decisions": [{"type": "approve"}]})`
* 거절 → `Command(resume={"decisions": [{"type": "reject", "message": "..."}]})`
  → 도구는 실행되지 않고, `update_learned_rules`가 사유를 규칙으로 바꾸고, `REJECTED`로 기록한 뒤 초안만 남깁니다.
* `test_trace_keeps_evidence_and_approval`이 **`outbox/sent/`가 비어 있는 것**까지 확인합니다.
* `test_learning_changes_the_next_run`이 T08의 거절이 T09의 `FILTERED`를 만드는 것을 확인합니다.

---

## 10. 알려진 한계

* 연동은 **파일 기반 이벤트 재생**입니다(대회 규칙상 실시간 연동과 동일하게 인정). Gmail·캘린더·호스팅 API 어댑터로 교체 가능하도록 도구 인터페이스를 분리했습니다.
* 비평은 **구조화된 약관 필드**(`fine_print`, `terms`, `fees`)에서 근거를 찾습니다. 자유 서술 약관은 `확인 필요`로 남기고 추정하지 않습니다.
* 학습은 사유 문장의 **패턴**(비용 함정·오프라인·상금 하한)에서 출발합니다. 그 밖의 사유는 기록만 남깁니다.
* 재계산은 **주어진 옵션 목록 위에서** 최적 조합을 고릅니다. 옵션 자체를 새로 조사하지는 않습니다.
* 오프라인 플래너의 **문장 생성은 템플릿**입니다. 판단 경로는 실제 모델과 동일하지만, 문장의 자연스러움은 LLM 모드가 낫습니다.
* 전송은 **아웃박스 파일**로 끝납니다. 데모에서 실제 메일이 나가지 않도록 한 의도적 제한입니다.
* 1인 사용자·순차 실행 기준입니다(다중 사용자/동시 실행 미지원).

---

## 11. 제출물 체크리스트

| 요구 | 충족 |
| --- | --- |
| 동작하는 코드 (deepagents/langchain/langgraph) | `miri/`, `pytest -q` **54 passed** |
| 핵심 실행 기록 5건 이상 | `traces/T01~T11.jsonl` (**12회 실행**, 11개 장면 + 선호 변경 대조) |
| README·실행 방법·예제 데이터 | 이 문서, `data/`, `python -m miri run --all` |
| 10쪽 설명서 (PDF) | `docs/미리(Miri)-설명서.pdf` (**정확히 10쪽**, `.md`, `docs/build_pdf.py`) |
| 3분 이내 데모 영상 | `dist/miri-demo.mp4` (**2분 48초**, 1920×1080, 세 가지 킬러 기능 시연 포함) · 대본 `docs/demo-script.md` |
| Deep Agents 단계·기존 자산/신규 범위·한계 | 설명서 3~4쪽, 9쪽 |

## 라이선스 / 팀

* 팀명: `yhs0719yhs` (1인 참가)
* 코드: 이 저장소의 `miri/` 이하 신규 구현 (**MIT**, [`LICENSE`](LICENSE))
* 사용 라이브러리: `langchain`, `langgraph`, `deepagents` (각 라이선스 따름)
* 예제 데이터의 인물·기관·공고는 **모두 가상**입니다. 실제 개인정보가 포함되어 있지 않습니다.
