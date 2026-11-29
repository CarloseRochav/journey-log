"""Write the OpenAPI schema to a file: python -m journey_api.export_openapi <path>"""

import json
import sys
from pathlib import Path

from journey_api.main import app


def main() -> None:
    schema = json.dumps(app.openapi(), indent=2, ensure_ascii=False)
    Path(sys.argv[1]).write_text(schema + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
