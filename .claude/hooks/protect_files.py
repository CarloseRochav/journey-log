"""PreToolUse: block edits to the generated client and to merged migrations.

Fails closed: exit 2 blocks the edit, and any doubt ends in exit 2.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

GENERATED = "web/src/client/"
MIGRATIONS = "api/migrations/versions/"


def block(reason: str) -> None:
    print(reason, file=sys.stderr)
    sys.exit(2)


def git(root: Path, *args: str) -> bool:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, timeout=10).returncode == 0


def main() -> None:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    requested = Path(json.load(sys.stdin)["tool_input"]["file_path"])

    # Check the path as written and, for symlinks, the file it resolves to
    absolute = Path(os.path.normpath(root / requested))
    for path in {absolute, absolute.resolve()}:
        if not path.is_relative_to(root):
            continue
        relative = path.relative_to(root).as_posix()

        if relative.startswith(GENERATED):
            block(f"{relative} is generated. Change the API, then run: just gen-client")

        if relative.startswith(MIGRATIONS):
            if not git(root, "rev-parse", "--verify", "--quiet", "origin/main^{commit}"):
                block(
                    "origin/main is unknown, so merged migrations cannot be told apart. Run: git fetch origin main"
                )
            if git(root, "cat-file", "-e", f"origin/main:{relative}"):
                block(f"{relative} is merged. Migrations are append-only: create a new one.")


try:
    main()
except Exception as error:  # fail closed on anything unexpected
    block(f"protect_files hook could not decide, so the edit is blocked: {error!r}")
