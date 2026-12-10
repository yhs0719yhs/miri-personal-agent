"""Trace recording.

Every judging question — "what did it read, why did it decide that, did it
actually send anything?" — should be answerable from one file. A run writes a
JSON Lines trace: one line per step, in order, with the model's tool call, the
tool's result, any approval interrupt, and the final answer.

The same run can also be exported to LangSmith (``--langsmith``) because the
graph is an ordinary LangGraph graph; the local JSONL is what makes the
submission reproducible for a judge with no account and no API key.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


class TraceRecorder:
    def __init__(self, path: Path, meta: dict[str, Any]):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("", encoding="utf-8")
        self.step = 0
        self.started = datetime.now()
        self.write("run_start", **meta)

    def write(self, kind: str, **fields: Any) -> None:
        if kind in {"model", "tool", "interrupt", "resume", "decision", "final"}:
            self.step += 1
        row = {"seq": self.step, "type": kind, "t": datetime.now().isoformat(timespec="milliseconds"), **fields}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def close(self, **fields: Any) -> None:
        fields.setdefault("elapsed_s", round((datetime.now() - self.started).total_seconds(), 2))
        self.write("run_end", **fields)

    # -- convenience ----------------------------------------------------
    def model_call(self, tool_calls: list[dict], text: str = "") -> None:
        self.write(
            "model",
            calls=[{"name": c["name"], "args": c.get("args", {})} for c in tool_calls],
            text=text,
        )

    def tool_result(self, name: str, args: dict, content: str, status: str, ms: int | None = None) -> None:
        payload: Any = content
        try:
            payload = json.loads(content)
        except (ValueError, TypeError):
            payload = _head(content, 1200)
        self.write("tool", name=name, args=args, status=status, ms=ms, result=payload)

    def interrupt(self, action: dict) -> None:
        self.write(
            "interrupt",
            tool=action.get("name"),
            args=action.get("args", {}),
            description=action.get("description", ""),
            note="외부 전송은 사용자 승인 전에는 실행되지 않습니다.",
        )

    def resume(self, decision: str, message: str = "") -> None:
        self.write("resume", decision=decision, message=message)

    def final(self, text: str) -> None:
        self.write("final", text=text)


def _head(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n… (+{len(text) - limit} chars)"


def read_trace(path: Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def render_trace(path: Path) -> str:
    """Human-readable rendering used by ``python -m miri replay``."""
    rows = read_trace(path)
    out: list[str] = []
    for row in rows:
        kind = row["type"]
        if kind == "run_start":
            out.append(f"=== {row.get('trace_id')} · {row.get('title', '')} ===")
            out.append(f"model={row.get('model')} · now={row.get('now')} · event={row.get('event')}")
            out.append("")
        elif kind == "model":
            calls = row.get("calls") or []
            if calls:
                for call in calls:
                    out.append(f"[{row['seq']:02d}] model → {call['name']}({_compact(call['args'])})")
            else:
                out.append(f"[{row['seq']:02d}] model → (final answer)")
        elif kind == "tool":
            status = "✗" if row.get("status") == "error" else "✓"
            out.append(f"[{row['seq']:02d}] tool   {status} {row['name']} → {_compact(row.get('result'))}")
        elif kind == "interrupt":
            out.append(f"[{row['seq']:02d}] ⏸  승인 요청: {row.get('tool')}({_compact(row.get('args'))})")
        elif kind == "resume":
            out.append(f"[{row['seq']:02d}] ▶  사용자 결정: {row.get('decision')} {row.get('message') or ''}".rstrip())
        elif kind == "decision":
            out.append(f"[{row['seq']:02d}] 기록: {row.get('decision')} / {row.get('reason_code')} — {row.get('reason')}")
        elif kind == "final":
            out.append("")
            out.append("--- 사용자가 받는 메시지 ---")
            out.append(row.get("text", ""))
            out.append("---")
        elif kind == "run_end":
            out.append("")
            out.append(f"결과: {row.get('decision')} · 외부 전송 {row.get('external_sent')} · {row.get('elapsed_s')}s")
            out.append(f"산출물: {row.get('artifacts')}")
            out.append("")
    return "\n".join(out)


def _compact(value: Any, limit: int = 220) -> str:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"
