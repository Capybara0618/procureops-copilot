from __future__ import annotations

import argparse
import json
from pathlib import Path


def assemble(inputs: list[Path], output: Path) -> int:
    if output.exists():
        raise FileExistsError(f"refusing to overwrite existing dataset: {output}")
    rows: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    for path in inputs:
        for line_number, raw_line in enumerate(
            path.read_text(encoding="utf-8").splitlines(),
            start=1,
        ):
            if not raw_line.strip():
                continue
            row = json.loads(raw_line)
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: JSONL row must be an object")
            case_id = str(row.get("case_id", "")).strip()
            if not case_id:
                raise ValueError(f"{path}:{line_number}: missing case_id")
            if case_id in seen_ids:
                raise ValueError(f"duplicate case_id across inputs: {case_id}")
            seen_ids.add(case_id)
            rows.append(row)

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    return len(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Assemble JSONL shards without changing row contents.")
    parser.add_argument("--inputs", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    count = assemble(args.inputs, args.output)
    print(f"[assemble-jsonl] rows={count} output={args.output}")


if __name__ == "__main__":
    main()
