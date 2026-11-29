import json
import os
import subprocess
import sys
from pathlib import Path

from journey_api.main import app


def test_export_needs_no_environment(tmp_path: Path) -> None:
    target = tmp_path / "openapi.json"
    env = {k: v for k, v in os.environ.items() if not k.startswith("JOURNEY_")}

    subprocess.run(
        [sys.executable, "-m", "journey_api.export_openapi", str(target)], env=env, check=True
    )

    text = target.read_text(encoding="utf-8")
    assert json.loads(text) == app.openapi()
    assert text.endswith("}\n")


def test_operation_ids_are_unique_route_names() -> None:
    # They name the functions of the generated client
    ids = [
        operation["operationId"]
        for path in app.openapi()["paths"].values()
        for operation in path.values()
    ]

    assert "get_health" in ids
    assert len(ids) == len(set(ids))
