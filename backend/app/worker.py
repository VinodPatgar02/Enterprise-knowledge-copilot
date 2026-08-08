from celery import Celery
from .config import get_settings
from .db import SessionLocal
from .services import index_document

celery_app = Celery("knowledge_copilot", broker=get_settings().redis_url, backend=get_settings().redis_url)


@celery_app.task(name="index_document")
def index_document_task(document_id: str):
    db = SessionLocal()
    try:
        index_document(db, document_id)
    finally:
        db.close()
