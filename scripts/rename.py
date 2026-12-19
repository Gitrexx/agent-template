#!/usr/bin/env python3
"""Turn this template into your own agent.

    python scripts/rename.py ticket-helper --owner team-a [--package ticket_helper]

Rewrites agent.yaml, pyproject.toml, the Python package directory and its imports,
deploy/values.yaml, README.md, AGENTS.md and CHANGELOG.md. The current names are read from
agent.yaml, so the script also works on an already renamed repo. It refuses to run if the target
package already exists.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
GRAPH_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$")
PACKAGE_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
TEXT_SUFFIXES = {".py", ".md", ".json", ".yaml", ".yml", ".toml", ".txt"}

NEW_CHANGELOG = """\
# Changelog

All notable changes to this agent. Mark every state-schema change as breaking or not
(breaking changes need at least a minor version bump, see AGENTS.md).

## 0.1.0

- Initial version, created from agent-template.
"""


def fail(message: str) -> None:
    print(f"error: {message}", file=sys.stderr)
    sys.exit(1)


def set_yaml_field(text: str, field: str, value: str) -> str:
    """Replace a top-level `field: value`, keeping any trailing comment and alignment."""
    pattern = re.compile(rf"^({re.escape(field)}:\s*)(\S+)", re.MULTILINE)
    if not pattern.search(text):
        fail(f"agent.yaml has no {field!r} field")

    def repl(match: re.Match[str]) -> str:
        old = match.group(2)
        return match.group(1) + value + " " * max(len(old) - len(value), 0)

    return pattern.sub(repl, text, count=1)


def replace_words(text: str, old: str, new: str) -> str:
    """Replace `old` where it is not part of a longer identifier / graph id."""
    return re.sub(rf"(?<![\w-]){re.escape(old)}(?![\w-])", new, text)


def rewrite(path: Path, transform) -> None:
    if not path.exists():
        return
    before = path.read_text()
    after = transform(before)
    if after != before:
        path.write_text(after)
        print(f"  rewrote {path.relative_to(ROOT)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Rename the template agent.")
    parser.add_argument("graph_id", help="new graph id, e.g. ticket-helper")
    parser.add_argument("--package", help="python package name (default: graph id with '_')")
    parser.add_argument("--owner", help="owning team (default: keep the current owner)")
    args = parser.parse_args()

    graph_id: str = args.graph_id
    package: str = args.package or graph_id.replace("-", "_")
    if not GRAPH_ID_RE.match(graph_id):
        fail(f"graph id {graph_id!r} must match {GRAPH_ID_RE.pattern}")
    if not PACKAGE_RE.match(package):
        fail(f"package {package!r} must be a lowercase python identifier")

    spec_path = ROOT / "agent.yaml"
    spec = yaml.safe_load(spec_path.read_text())
    old_graph_id: str = spec["graph_id"]
    old_package: str = spec["entrypoint"].split(":", 1)[0].split(".", 1)[0]
    old_dir, new_dir = ROOT / "src" / old_package, ROOT / "src" / package

    if new_dir.exists():
        fail(f"src/{package} already exists; refusing to run (already renamed?)")
    if not old_dir.is_dir():
        fail(f"src/{old_package} (from agent.yaml entrypoint) not found")

    owner = args.owner or str(spec["owner"])
    entrypoint = spec["entrypoint"].replace(old_package, package, 1)
    print(f"Renaming {old_graph_id} ({old_package}) -> {graph_id} ({package}), owner {owner}")

    # agent.yaml
    def agent_yaml(text: str) -> str:
        for field, value in [
            ("graph_id", graph_id),
            ("version", "0.1.0"),
            ("owner", owner),
            ("entrypoint", entrypoint),
        ]:
            text = set_yaml_field(text, field, value)
        return text

    rewrite(spec_path, agent_yaml)

    # pyproject.toml
    def pyproject(text: str) -> str:
        text = re.sub(r'^name = "[^"]*"', f'name = "{graph_id}"', text, count=1, flags=re.M)
        text = re.sub(r'^version = "[^"]*"', 'version = "0.1.0"', text, count=1, flags=re.M)
        return text.replace(f'"src/{old_package}"', f'"src/{package}"')

    rewrite(ROOT / "pyproject.toml", pyproject)

    # package directory + imports
    for cache in old_dir.rglob("__pycache__"):
        shutil.rmtree(cache)
    old_dir.rename(new_dir)
    print(f"  moved src/{old_package} -> src/{package}")
    for base in (ROOT / "src", ROOT / "tests"):
        for path in sorted(base.rglob("*")):
            if path.is_file() and path.suffix in TEXT_SUFFIXES:
                rewrite(path, lambda t: replace_words(t, old_package, package))

    # deploy values
    rewrite(
        ROOT / "deploy" / "values.yaml",
        lambda t: re.sub(
            rf"^(\s*repository:\s*){re.escape(old_graph_id)}(?![\w-])",
            rf"\g<1>{graph_id}",
            t,
            flags=re.M,
        ).replace(f"/{old_graph_id}", f"/{graph_id}"),
    )

    # docs for humans and coding agents
    for doc in ("README.md", "AGENTS.md"):
        rewrite(
            ROOT / doc,
            lambda t: replace_words(replace_words(t, old_graph_id, graph_id), old_package, package),
        )
    (ROOT / "CHANGELOG.md").write_text(NEW_CHANGELOG)
    print("  reset CHANGELOG.md")

    print(
        f"""
Done. Next steps:
  1. uv lock                         # the project name changed
  2. make dev-install lint test check
  3. Edit README.md ("What this agent does"), agent.yaml (description) and src/{package}/
  4. Ask the platform team whether graph id '{graph_id}' is free for owner '{owner}'
  5. git add -A && git commit -m "Rename example-agent to {graph_id}"
"""
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
