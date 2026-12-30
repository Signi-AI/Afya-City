import hashlib
import re

from app.core.config import get_settings

DEFAULT_PLACEHOLDER_PII_SALT = "change_me_never_store_in_db"
LAB_HASH_TOKEN_PREFIX = "[LAB_HASH:"
LAB_HASH_TOKEN_SUFFIX = "]"
LAB_HASH_HEX_LENGTH = 64
LAB_HASH_TOKEN_RE = re.compile(r"\[LAB_HASH:[0-9a-f]{64}\]")


def validate_pii_hash_salt(salt: str | None) -> str:
    if not isinstance(salt, str) or not salt.strip():
        raise ValueError("PII_HASH_SALT must be configured before hashing lab identifiers.")
    lowered = salt.strip().lower()
    if lowered == DEFAULT_PLACEHOLDER_PII_SALT or lowered.startswith("change_me"):
        raise ValueError(
            "PII_HASH_SALT must be set to a non-placeholder secret before hashing lab identifiers."
        )
    return salt


def resolve_pii_hash_salt(salt: str | None = None) -> str:
    candidate = get_settings().pii_hash_salt if salt is None else salt
    return validate_pii_hash_salt(candidate)


def hash_lab_identifier(raw_identifier: str, salt: str | None = None) -> str:
    if not isinstance(raw_identifier, str):
        raise ValueError("Lab identifier must be a non-empty string.")
    if "\x00" in raw_identifier:
        raise ValueError("Lab identifier cannot contain null bytes.")
    normalized = raw_identifier.strip().upper()
    if not normalized:
        raise ValueError("Lab identifier cannot be empty when computing deduplication hash.")
    active_salt = resolve_pii_hash_salt(salt)
    # Never include raw_identifier or salt in logs or exceptions.
    return hashlib.sha256(f"{active_salt}:{normalized}".encode("utf-8")).hexdigest()


def format_lab_hash_token(raw_identifier: str, salt: str | None = None) -> str:
    digest = hash_lab_identifier(raw_identifier, salt)
    return f"{LAB_HASH_TOKEN_PREFIX}{digest}{LAB_HASH_TOKEN_SUFFIX}"
