import uuid

from app.core.db import SessionLocal
from app.services.ingestion_pipeline import process_upload_batch
from app.worker.celery_app import celery_app


@celery_app.task(name="uploads.process_batch")
def process_batch(batch_id: str) -> dict[str, str]:
    parsed_batch_id = uuid.UUID(batch_id)
    session = SessionLocal()
    try:
        return process_upload_batch(session, parsed_batch_id)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
