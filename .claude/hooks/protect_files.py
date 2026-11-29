"""PreToolUse: block edits to the generated client and to merged migrations.

Fails closed: exit 2 blocks the edit, and any doubt ends in exit 2.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

GENERATED = "web/src/client/"
MIGRATIONS = "api/migrations/versions/"


def block(reason: str) -> NoReturn:
    print(reason, file=sys.stderr)
    sys.exit(2)


def is_merged(root: Path, relative: str) -> bool:
    # ls-tree tells "not there" (empty output) from "git failed" (non-zero exit)
    result = subprocess.run(
        ["git", "ls-tree", "--full-tree", "--name-only", "origin/main", "--", relative],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if result.returncode != 0:
        block(f"Cannot read origin/main (try: git fetch origin main): {result.stderr.strip()}")
    return bool(result.stdout.strip())


def main() -> None:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    file_path = json.load(sys.stdin)["tool_input"]["file_path"]
    if not file_path:
        block("protect_files hook got an empty file path")

    # Check the path as written and, for symlinks, the file it resolves to
    absolute = Path(os.path.normpath(root / file_path))
    for path in {absolute, absolute.resolve()}:
        if not path.is_relative_to(root):
            continue
        parts = path.relative_to(root).parts
        if parts[:2] == (".claude", "worktrees"):
            parts = parts[3:]
        relative = "/".join(parts)

        if relative.startswith(GENERATED):
            block(f"{relative} is generated. Change the API, then run: just gen-client")
        if relative.startswith(MIGRATIONS) and is_merged(root, relative):
            block(f"{relative} is merged. Migrations are append-only: create a new one.")


try:
    main()
except Exception as error:  # fail closed on anything unexpected
    block(f"protect_files hook could not decide, so the edit is blocked: {error!r}")
