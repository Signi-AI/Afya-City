import uuid

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models.ingestion import UploadBatch
from app.worker.celery_app import celery_app


@celery_app.task(name="uploads.process_batch")
def process_batch(batch_id: str) -> dict[str, str]:
    parsed_batch_id = uuid.UUID(batch_id)
    session = SessionLocal()
    try:
        batch = session.scalar(select(UploadBatch).where(UploadBatch.id == parsed_batch_id))
        if batch is None:
            return {"batch_id": str(parsed_batch_id), "status": "not_found"}
        if batch.upload_state != "completed":
            return {"batch_id": str(batch.id), "status": batch.upload_state}
        # Week 2 stops at status="uploaded"; Week 3 adds format parsing, OCR, and PII scrubbing.
        return {"batch_id": str(batch.id), "status": batch.status}
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
