"""Command line entry point.

  python -m miri list                       # 시나리오 목록
  python -m miri run T01                    # 한 건 실행(작업공간·트레이스 생성)
  python -m miri run --all                  # 전체 실행 + 기대값 검증
  python -m miri replay traces/T01.jsonl    # 기록된 트레이스를 사람이 읽는 형태로 재생
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from .runner import run_scenario
from .trace import render_trace

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = ROOT / "data"
DEFAULT_RUNS = ROOT / "runs"
DEFAULT_TRACES = ROOT / "traces"


def load_scenarios(path: Path) -> tuple[dict, list[dict]]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    defaults = raw.get("defaults", {})
    scenarios = []
    for item in raw["scenarios"]:
        scenario = dict(defaults)
        scenario.update(item)
        scenarios.append(scenario)
    return defaults, scenarios


def cmd_list(args) -> int:
    _, scenarios = load_scenarios(args.scenarios)
    print(f"{'ID':<6} {'분류':<24} 제목")
    for scenario in scenarios:
        print(f"{scenario['id']:<6} {scenario.get('category', ''):<24} {scenario['title']}")
    return 0


def _build_model(args):
    if args.llm:
        from .planner import build_live_model

        print(f"[live] model={args.llm} (제공자 API 키가 필요합니다)")
        return build_live_model(args.llm)
    return None


def _with_parents(wanted: list[dict], scenarios: list[dict]) -> list[dict]:
    """A chained scenario needs the workspace its parent leaves behind."""
    by_id = {s["id"]: s for s in scenarios}
    ordered: list[dict] = []
    seen: set[str] = set()

    def add(scenario: dict) -> None:
        parent = scenario.get("chain_from")
        if parent and parent not in seen and parent in by_id:
            add(by_id[parent])
        if scenario["id"] not in seen:
            ordered.append(scenario)
            seen.add(scenario["id"])

    for scenario in wanted:
        add(scenario)
    return ordered


def cmd_run(args) -> int:
    _, scenarios = load_scenarios(args.scenarios)
    wanted = [s for s in scenarios if args.all or s["id"] in args.ids]
    if not wanted:
        print(f"시나리오를 찾지 못했습니다: {args.ids}")
        return 2
    wanted = _with_parents(wanted, scenarios)

    model = _build_model(args)
    results = []
    for scenario in wanted:
        summary = run_scenario(
            scenario,
            data_dir=args.data,
            runs_dir=args.runs,
            traces_dir=args.traces,
            model=model,
        )
        results.append(summary)
        mark = "PASS" if summary["passed"] else "FAIL"
        print(f"[{mark}] {summary['trace_id']} · {summary['decision']} · {summary['title']}")
        print(f"        trace: {summary['trace']}  workspace: {summary['workspace']}")
        if not summary["passed"]:
            failed = [k for k, ok in summary["checks"].items() if not ok]
            print(f"        기대값 불일치: {failed}")

    if args.all:
        out = args.traces / "index.json"
        out.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        passed = sum(1 for r in results if r["passed"])
        print(f"\n{passed}/{len(results)} 통과 · 요약: {out.relative_to(ROOT)}")
        return 0 if passed == len(results) else 1
    return 0 if all(r["passed"] for r in results) else 1


def cmd_replay(args) -> int:
    path = Path(args.trace)
    if not path.exists():
        print(f"트레이스 파일이 없습니다: {path}")
        return 2
    print(render_trace(path))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="miri", description="미리 — 묻기 전에 알아채는 개인 비서")
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_DATA / "scenarios" / "scenarios.yaml")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--runs", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--traces", type=Path, default=DEFAULT_TRACES)
    parser.add_argument("--llm", default=None, help="라이브 모드: 'openai:gpt-5.1' 처럼 provider:model 지정")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list", help="시나리오 목록")

    run = sub.add_parser("run", help="시나리오 실행")
    run.add_argument("ids", nargs="*", help="시나리오 ID (예: T01)")
    run.add_argument("--all", action="store_true", help="전체 실행")

    replay = sub.add_parser("replay", help="기록된 트레이스 재생")
    replay.add_argument("trace", help="traces/xxx.jsonl")

    args = parser.parse_args(argv)
    args.ids = getattr(args, "ids", [])
    if args.command == "list":
        return cmd_list(args)
    if args.command == "run":
        return cmd_run(args)
    if args.command == "replay":
        return cmd_replay(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
