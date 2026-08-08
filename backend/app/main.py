import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from .db import Base, engine, get_db
from .models import AuditEvent, Document
from .security import screen_query
from .services import minio_client, record, retrieve, synthesize
from .config import get_settings
from .worker import index_document_task


@asynccontextmanager
async def lifespan(app: FastAPI):
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
        Base.metadata.create_all(bind=connection)
    yield


app = FastAPI(title="Enterprise Knowledge Copilot", version="0.1.0", lifespan=lifespan)
static_dir = Path(__file__).resolve().parent.parent / "static"
app.mount("/static", StaticFiles(directory=static_dir), name="static")


class QueryRequest(BaseModel):
    query: str = Field(min_length=3, max_length=2000)


class FeedbackRequest(BaseModel):
    audit_id: str
    rating: str = Field(pattern="^(up|down)$")
    comment: str = Field(default="", max_length=800)


def identity(x_user_role: str = Header(default="employee"), x_tenant_id: str = Header(default="acme")):
    return {"role": x_user_role, "tenant_id": x_tenant_id}


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(static_dir / "index.html")


@app.get("/health")
def health():
    return {"status": "healthy", "azure_configured": bool(get_settings().azure_openai_api_key)}


@app.post("/api/documents", status_code=202)
async def upload_document(file: UploadFile = File(...), user=Depends(identity), db: Session = Depends(get_db)):
    allowed = {".pdf", ".docx", ".txt", ".md"}
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"Unsupported file type. Use: {', '.join(sorted(allowed))}")
    payload = await file.read()
    if not payload or len(payload) > 25 * 1024 * 1024:
        raise HTTPException(400, "File must be between 1 byte and 25 MB.")
    doc = Document(filename=file.filename or "untitled", object_key=f"{user['tenant_id']}/{uuid.uuid4()}{suffix}", tenant_id=user["tenant_id"], allowed_roles=[user["role"]])
    minio_client().put_object(get_settings().minio_bucket, doc.object_key, __import__('io').BytesIO(payload), len(payload), content_type=file.content_type or "application/octet-stream")
    db.add(doc); db.flush()
    record(db, "document_uploaded", user["tenant_id"], {"document_id": str(doc.id), "filename": doc.filename, "role": user["role"]})
    db.commit()
    index_document_task.delay(str(doc.id))
    return {"id": str(doc.id), "status": "queued", "message": "Document uploaded and queued for secure indexing."}


@app.get("/api/documents")
def list_documents(user=Depends(identity), db: Session = Depends(get_db)):
    docs = db.scalars(select(Document).where(Document.tenant_id == user["tenant_id"]).order_by(Document.created_at.desc())).all()
    return [{"id": str(d.id), "filename": d.filename, "status": d.status, "chunks": d.chunk_count, "pages": d.page_count, "roles": d.allowed_roles, "created_at": d.created_at} for d in docs]


@app.post("/api/query")
def query_knowledge(body: QueryRequest, user=Depends(identity), db: Session = Depends(get_db)):
    valid, message = screen_query(body.query)
    if not valid:
        record(db, "query_blocked", user["tenant_id"], {"query": body.query, "reason": "prompt_injection"})
        db.commit()
        raise HTTPException(422, message)
    sources = retrieve(db, body.query, user["tenant_id"], user["role"])
    answer, mode = synthesize(body.query, sources) if sources else ("I could not find authorized evidence to answer this question.", "no_evidence")
    audit = AuditEvent(event_type="query_completed", tenant_id=user["tenant_id"], payload={"query": body.query, "source_count": len(sources), "mode": mode})
    db.add(audit); db.commit(); db.refresh(audit)
    return {"audit_id": str(audit.id), "answer": answer, "mode": mode, "sources": [{"id": f"S{i+1}", "filename": s["filename"], "page": s["page_number"], "excerpt": s["content"], "score": round(float(s["semantic_score"] or 0), 3)} for i, s in enumerate(sources)], "trust": {"access_filtered": True, "injection_screened": True, "grounded": bool(sources)}}


@app.post("/api/feedback")
def feedback(body: FeedbackRequest, user=Depends(identity), db: Session = Depends(get_db)):
    record(db, "answer_feedback", user["tenant_id"], body.model_dump())
    db.commit()
    return {"status": "recorded"}


@app.get("/api/dashboard")
def dashboard(user=Depends(identity), db: Session = Depends(get_db)):
    docs = db.scalars(select(Document).where(Document.tenant_id == user["tenant_id"])).all()
    events = db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == user["tenant_id"], AuditEvent.event_type == "query_completed").order_by(AuditEvent.created_at.desc()).limit(20)).all()
    return {"documents": len(docs), "ready": sum(d.status == "ready" for d in docs), "indexing": sum(d.status in {"queued", "indexing"} for d in docs), "chunks": sum(d.chunk_count for d in docs), "queries": len(events), "azure_configured": bool(get_settings().azure_openai_api_key), "recent_queries": [{"query": e.payload.get("query"), "sources": e.payload.get("source_count"), "mode": e.payload.get("mode"), "at": e.created_at} for e in events[:5]]}


@app.get("/api/audit")
def audit(user=Depends(identity), db: Session = Depends(get_db)):
    events = db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == user["tenant_id"]).order_by(AuditEvent.created_at.desc()).limit(30)).all()
    return [{"id": str(e.id), "type": e.event_type, "actor": e.actor, "payload": e.payload, "created_at": e.created_at} for e in events]
