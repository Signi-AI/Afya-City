import json
import os
import subprocess
import sys
from pathlib import Path

from app.core.config import Settings
from app.main import app
from scripts.export_openapi import DEFAULT_OUTPUT_PATH, export_openapi_schema, load_openapi_schema

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "export_openapi.py"


def test_export_openapi_schema_contains_health_and_root_contracts(tmp_path: Path) -> None:
    output_path = tmp_path / "contracts" / "openapi.json"
    schema = export_openapi_schema(output_path)

    assert output_path.is_file()
    loaded = json.loads(output_path.read_text(encoding="utf-8"))
    assert loaded == schema
    assert loaded["openapi"].startswith("3.")
    assert loaded["info"]["title"] == "AfyaCity AI API"

    health_get = loaded["paths"]["/api/v1/health"]["get"]
    assert (
        health_get["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
        == "#/components/schemas/HealthResponse"
    )
    assert (
        health_get["responses"]["503"]["content"]["application/json"]["schema"]["$ref"]
        == "#/components/schemas/HealthResponse"
    )

    health_schema = loaded["components"]["schemas"]["HealthResponse"]
    assert set(health_schema["required"]) == {
        "status",
        "version",
        "database",
        "redis",
        "llm_provider",
        "llm_model",
        "active_report_types",
    }
    assert health_schema["properties"]["status"]["enum"] == ["ok", "degraded"]
    assert health_schema["properties"]["database"]["enum"] == ["ok", "error"]
    assert health_schema["properties"]["redis"]["enum"] == ["ok", "error"]

    root_get = loaded["paths"]["/"]["get"]
    assert (
        root_get["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
        == "#/components/schemas/RootResponse"
    )
    root_schema = loaded["components"]["schemas"]["RootResponse"]
    assert set(root_schema["required"]) == {"service", "version", "health", "docs"}


def test_export_openapi_is_deterministic_with_lf_newlines(tmp_path: Path) -> None:
    first_path = tmp_path / "first.json"
    second_path = tmp_path / "second.json"

    export_openapi_schema(first_path)
    export_openapi_schema(second_path)

    first_bytes = first_path.read_bytes()
    second_bytes = second_path.read_bytes()
    assert first_bytes == second_bytes
    assert first_bytes.endswith(b"\n")
    assert b"\r\n" not in first_bytes


def test_export_openapi_cli_runs_offline_from_any_cwd_without_leaking_secrets(
    tmp_path: Path,
) -> None:
    output_path = tmp_path / "nested" / "openapi.json"
    sentinels = {
        "DATABASE_URL": "postgresql+psycopg://offline_user:offline_secret@127.0.0.1:1/offline_db",
        "REDIS_URL": "redis://127.0.0.1:1/0",
        "SECRET_KEY": "sentinel_secret_key_must_not_leak",
        "OPENAI_API_KEY": "sk-sentinel-openai-key-must-not-leak",
        "PII_HASH_SALT": "sentinel_pii_salt_must_not_leak",
        "FILE_ENCRYPTION_KEY": "sentinel_fernet_key_must_not_leak",
    }
    env = {**os.environ, **sentinels}

    result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--output", str(output_path)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    raw_text = output_path.read_text(encoding="utf-8")
    parsed = json.loads(raw_text)
    assert parsed["openapi"].startswith("3.")
    assert "/api/v1/health" in parsed["paths"]

    for secret_value in sentinels.values():
        assert secret_value not in raw_text


def test_export_openapi_ignores_runtime_app_version_and_blank_database_url_overrides(
    tmp_path: Path,
) -> None:
    (tmp_path / ".env").write_text(
        "APP_VERSION=9.9.9-dotenv\nDATABASE_URL=\nREDIS_URL=\n",
        encoding="utf-8",
    )
    dotenv_output = tmp_path / "from_dotenv.json"
    clean_env = {key: value for key, value in os.environ.items() if key in {"PATH", "SYSTEMROOT"}}

    dotenv_result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--output", str(dotenv_output)],
        cwd=tmp_path,
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dotenv_result.returncode == 0, dotenv_result.stderr
    assert dotenv_output.read_bytes() == DEFAULT_OUTPUT_PATH.read_bytes()

    env_output = tmp_path / "from_env.json"
    env_result = subprocess.run(
        [sys.executable, str(SCRIPT_PATH), "--output", str(env_output)],
        cwd=tmp_path,
        env={
            **os.environ,
            "APP_VERSION": "9.9.9-env",
            "DATABASE_URL": "",
            "REDIS_URL": "",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert env_result.returncode == 0, env_result.stderr
    parsed = json.loads(env_output.read_text(encoding="utf-8"))
    assert parsed["info"]["version"] == Settings.model_fields["app_version"].default
    assert env_output.read_bytes() == DEFAULT_OUTPUT_PATH.read_bytes()


def test_load_openapi_schema_returns_isolated_copy() -> None:
    schema = load_openapi_schema()
    schema["info"]["title"] = "Tampered Title"

    assert app.openapi()["info"]["title"] == "AfyaCity AI API"
    assert load_openapi_schema()["info"]["title"] == "AfyaCity AI API"


def test_checked_in_openapi_json_is_in_sync(tmp_path: Path) -> None:
    assert DEFAULT_OUTPUT_PATH.is_file()
    fresh_path = tmp_path / "fresh_openapi.json"
    export_openapi_schema(fresh_path)
    assert DEFAULT_OUTPUT_PATH.read_bytes() == fresh_path.read_bytes()
