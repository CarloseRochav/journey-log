"""PostToolUse: format the edited file. Never blocks; tools that do not exist yet are skipped."""

import json
import os
import subprocess
import sys
from pathlib import Path


def run(root: Path, folder: str, *command: str) -> None:
    """Run a project tool from a folder of the repo, so it resolves its own config."""
    if os.environ.get("IN_DEV") == "1":
        prefix, cwd = [], root / folder
    else:
        workdir = f"/workspace/{folder}"
        prefix = ["docker", "compose", "run", "--rm", "--no-deps", "-T", "-w", workdir, "dev"]
        cwd = root
    env = {**os.environ, "DEV_UID": str(os.getuid())}
    result = subprocess.run(
        [*prefix, *command], cwd=cwd, env=env, capture_output=True, text=True, timeout=55
    )
    if result.returncode != 0:
        # Exit 1 shows the message without blocking
        print((result.stdout + result.stderr)[-2000:], file=sys.stderr)
        sys.exit(1)


def main() -> None:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    path = Path(json.load(sys.stdin)["tool_input"]["file_path"]).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return
    target = f"../{path.relative_to(root).as_posix()}"

    if path.suffix == ".py" and (root / "api/pyproject.toml").is_file():
        # From api/, as in just check: ruff resolves `src` against the working directory.
        # Explicit config, so files outside api/ get the same style.
        ruff = ["uv", "run", "--locked", "ruff"]
        config = ["--config", "pyproject.toml"]
        # Unfixable lint is left for just check, hence --exit-zero
        run(root, "api", *ruff, "check", "--fix", "--exit-zero", "--quiet", *config, target)
        run(root, "api", *ruff, "format", "--quiet", *config, target)
    elif path.suffix in {".ts", ".tsx"} and (root / "web/package.json").is_file():
        run(root, "web", "pnpm", "exec", "prettier", "--write", target)


main()
