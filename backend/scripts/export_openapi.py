"""Export the FastAPI OpenAPI schema to stdout or a file for openapi-typescript."""

import json
import sys
from pathlib import Path

from app.main import app


def main() -> None:
    schema = app.openapi()
    serialized = json.dumps(schema, indent=2) + "\n"
    if len(sys.argv) > 1:
        output_path = Path(sys.argv[1])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(serialized, encoding="utf-8")
    else:
        sys.stdout.write(serialized)


if __name__ == "__main__":
    main()
