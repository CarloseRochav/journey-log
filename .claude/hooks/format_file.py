"""PostToolUse: format the edited file. Never blocks; tools that do not exist yet are skipped."""

import json
import os
import subprocess
import sys
from pathlib import Path


def run(root: Path, *command: str) -> None:
    prefix = (
        []
        if os.environ.get("IN_DEV") == "1"
        else [
            "docker",
            "compose",
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "dev",
        ]
    )
    env = {**os.environ, "DEV_UID": str(os.getuid())}
    result = subprocess.run(
        [*prefix, *command], cwd=root, env=env, capture_output=True, text=True, timeout=100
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
    relative = path.relative_to(root).as_posix()

    if path.suffix == ".py" and (root / "api/pyproject.toml").is_file():
        # The config is passed explicitly so files outside api/ get the same style
        ruff = ["uv", "run", "--locked", "--project", "api", "ruff"]
        config = ["--config", "api/pyproject.toml"]
        # Unfixable lint is left for just check, hence --exit-zero
        run(root, *ruff, "check", "--fix", "--exit-zero", "--quiet", *config, relative)
        run(root, *ruff, "format", "--quiet", *config, relative)
    elif path.suffix in {".ts", ".tsx"} and (root / "web/package.json").is_file():
        run(root, "pnpm", "--dir", "web", "exec", "prettier", "--write", str(Path("..") / relative))


main()
