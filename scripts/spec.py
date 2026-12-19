#!/usr/bin/env python3
"""Print one field of agent.yaml, e.g. `python scripts/spec.py version`.

Used by the Makefile and ci/pipeline.sh, so agent.yaml stays the single source of truth for
graph_id and version. Exits 1 if the field is missing.
"""

import argparse
import json
import sys
from pathlib import Path

import yaml

DEFAULT_SPEC = Path(__file__).resolve().parent.parent / "agent.yaml"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("field", help="top-level field, e.g. graph_id, version, concurrency, owner")
    parser.add_argument("--file", type=Path, default=DEFAULT_SPEC, help="path to agent.yaml")
    args = parser.parse_args()

    spec = yaml.safe_load(args.file.read_text()) or {}
    value = spec.get(args.field)
    if value is None or value == "":
        print(f"error: field {args.field!r} missing from {args.file}", file=sys.stderr)
        return 1
    print(json.dumps(value) if isinstance(value, list | dict) else value)
    return 0


if __name__ == "__main__":
    sys.exit(main())
