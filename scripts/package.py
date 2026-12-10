#!/usr/bin/env python3
"""제출용 ZIP을 만든다.

    python scripts/package.py

포함: 소스(miri), 예제 데이터, 시나리오, 트레이스, 테스트, 문서(10쪽 PDF 포함), README.
제외: .venv, runs/, __pycache__, .pytest_cache — 실행 산출물과 가상환경은 심사자가 직접 만들 수 있다.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dist" / "miri-submission.zip"
TOP = "langchain-personal-agent"

PATTERNS = [
    "README.md",
    "LICENSE",
    "requirements.txt",
    ".gitignore",
    "miri/*.py",
    "data/**/*.json",
    "data/**/*.jsonl",
    "data/**/*.yaml",
    "data/**/*.yml",
    "traces/*.jsonl",
    "traces/index.json",
    "tests/*.py",
    "docs/*.md",
    "docs/*.pdf",
    "docs/*.py",
    "docs/fonts/*.ttf",
    "scripts/*.py",
]


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    for pattern in PATTERNS:
        files.extend(sorted(ROOT.glob(pattern)))
    files = [path for path in dict.fromkeys(files) if path.is_file()]

    with zipfile.ZipFile(OUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, f"{TOP}/{path.relative_to(ROOT).as_posix()}")

    size_mb = OUT.stat().st_size / 1024 / 1024
    print(f"{len(files)} files → {OUT.relative_to(ROOT)} ({size_mb:.2f} MB)")
    for path in files:
        print("  ", path.relative_to(ROOT).as_posix())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
