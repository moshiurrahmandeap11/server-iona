"""Export the FastAPI OpenAPI schema to openapi.json for frontend client generation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.main import create_app  # noqa: E402


def export_openapi(output_path: Path | None = None) -> Path:
    """Write OpenAPI schema JSON to disk."""
    target = output_path or (ROOT_DIR / "openapi.json")
    app = create_app()
    schema = app.openapi()
    target.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    result = export_openapi(out)
    print(f"Exported OpenAPI schema to {result}")
