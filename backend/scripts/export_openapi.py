import argparse
import copy
import json
import os
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_PATH = BACKEND_DIR / "openapi.json"


def _ensure_backend_on_sys_path() -> None:
    backend_dir_str = str(BACKEND_DIR)
    if backend_dir_str not in sys.path:
        sys.path.insert(0, backend_dir_str)


def load_openapi_schema() -> dict[str, Any]:
    _ensure_backend_on_sys_path()
    from app.core.config import Settings, get_settings

    default_db_url = Settings.model_fields["database_url"].default
    previous_db_url = os.environ.get("DATABASE_URL")
    restore_db_env = False

    # Prevent blank DATABASE_URL in CI or local .env from failing offline engine creation.
    if (
        "app.core.db" not in sys.modules
        and isinstance(default_db_url, str)
        and not (previous_db_url or "").strip()
    ):
        os.environ["DATABASE_URL"] = default_db_url
        get_settings.cache_clear()
        restore_db_env = True

    try:
        from app.main import app
    finally:
        if restore_db_env:
            if previous_db_url is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous_db_url
            get_settings.cache_clear()

    schema = copy.deepcopy(app.openapi())
    canonical_version = Settings.model_fields["app_version"].default
    if isinstance(schema.get("info"), dict) and isinstance(canonical_version, str):
        schema["info"]["version"] = canonical_version
    return schema


def export_openapi_schema(output_path: Path = DEFAULT_OUTPUT_PATH) -> dict[str, Any]:
    schema = load_openapi_schema()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(schema, indent=2, sort_keys=True) + "\n"
    output_path.write_text(serialized, encoding="utf-8", newline="\n")
    return schema


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Export FastAPI OpenAPI schema without a server.")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="Destination path for the generated OpenAPI JSON file.",
    )
    args = parser.parse_args(argv)
    export_openapi_schema(args.output)


if __name__ == "__main__":
    main()
