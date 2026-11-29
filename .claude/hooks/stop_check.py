"""Stop: hold the turn while `just check` fails."""

import json
import os
import subprocess
import sys
from pathlib import Path


def output_of(root: Path, *command: str) -> tuple[int, str]:
    try:
        result = subprocess.run(
            command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
        )
    except FileNotFoundError:
        return 127, f"{command[0]}: command not found"
    return result.returncode, result.stdout


def main() -> None:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    event = json.load(sys.stdin)

    if not (root / "justfile").is_file():
        return
    code, recipes = output_of(root, "just", "--summary")
    if code == 0 and "check" not in recipes.split():
        return

    code, output = output_of(root, "just", "check")
    if code == 0:
        return

    # Docker being down is not something the agent can fix by trying again
    if event.get("stop_hook_active") and os.environ.get("IN_DEV") != "1":
        if output_of(root, "docker", "info")[0] != 0:
            print(json.dumps({"systemMessage": "just check did NOT run: Docker is unreachable."}))
            return

    print(f"just check fails:\n{output[-4000:]}", file=sys.stderr)
    sys.exit(2)


main()
