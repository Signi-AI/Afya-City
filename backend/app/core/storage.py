import logging
import os
import shutil
import uuid
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class StorageError(Exception):
    pass


class StoragePathError(StorageError):
    pass


class StorageDecryptionError(StorageError):
    pass


def _get_fernet() -> Fernet:
    raw_key = get_settings().file_encryption_key
    try:
        return Fernet(raw_key.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise RuntimeError(
            "FILE_ENCRYPTION_KEY must be a valid 32-byte URL-safe base64 Fernet key."
        ) from exc


def get_storage_root() -> Path:
    return Path(get_settings().upload_storage_dir).resolve()


def resolve_storage_path(relative_path: str) -> Path:
    if not relative_path or not relative_path.strip():
        raise StoragePathError("Storage path cannot be empty.")
    raw_path = Path(relative_path)
    if raw_path.is_absolute():
        raise StoragePathError("Storage path must be relative.")
    storage_root = get_storage_root()
    candidate = (storage_root / raw_path).resolve()
    if candidate == storage_root or not candidate.is_relative_to(storage_root):
        raise StoragePathError("Resolved storage path escapes storage root.")
    return candidate


def build_temp_chunk_relpath(batch_id: uuid.UUID, chunk_index: int) -> str:
    if chunk_index < 0:
        raise StoragePathError("chunk_index must be non-negative.")
    return f"tmp/{batch_id}/{chunk_index}"


def build_temp_batch_dir(batch_id: uuid.UUID) -> Path:
    return resolve_storage_path(f"tmp/{batch_id}")


def build_encrypted_batch_relpath(facility_id: uuid.UUID, batch_id: uuid.UUID) -> str:
    return f"{facility_id}/{batch_id}.enc"


def encrypt_bytes(data: bytes) -> bytes:
    return _get_fernet().encrypt(data)


def decrypt_bytes(ciphertext: bytes) -> bytes:
    try:
        return _get_fernet().decrypt(ciphertext)
    except InvalidToken as exc:
        raise StorageDecryptionError("Encrypted file could not be decrypted.") from exc


def _atomic_write_bytes(target_path: Path, data: bytes) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.{uuid.uuid4().hex}.part")
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def write_temp_chunk(batch_id: uuid.UUID, chunk_index: int, data: bytes) -> str:
    rel_path = build_temp_chunk_relpath(batch_id, chunk_index)
    target_path = resolve_storage_path(rel_path)
    _atomic_write_bytes(target_path, data)
    return rel_path


def read_temp_chunk(batch_id: uuid.UUID, chunk_index: int) -> bytes:
    rel_path = build_temp_chunk_relpath(batch_id, chunk_index)
    return resolve_storage_path(rel_path).read_bytes()


def cleanup_temp_chunks(batch_id: uuid.UUID) -> None:
    batch_dir = build_temp_batch_dir(batch_id)
    try:
        shutil.rmtree(batch_dir)
    except FileNotFoundError:
        return
    except OSError:
        logger.warning("Failed to remove temporary upload directory for batch_id=%s", batch_id)


def write_encrypted_batch(facility_id: uuid.UUID, batch_id: uuid.UUID, raw_bytes: bytes) -> str:
    rel_path = build_encrypted_batch_relpath(facility_id, batch_id)
    target_path = resolve_storage_path(rel_path)
    encrypted_bytes = encrypt_bytes(raw_bytes)
    _atomic_write_bytes(target_path, encrypted_bytes)
    return rel_path


def read_encrypted_batch(relative_path: str) -> bytes:
    encrypted_bytes = resolve_storage_path(relative_path).read_bytes()
    return decrypt_bytes(encrypted_bytes)


def delete_encrypted_batch(relative_path: str) -> bool:
    target_path = resolve_storage_path(relative_path)
    if not target_path.exists():
        return False
    target_path.unlink()
    return True
