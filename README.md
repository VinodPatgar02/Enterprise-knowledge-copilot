# Enterprise Knowledge Copilot

A local-first, enterprise-grade RAG MVP for policies, BRDs, SOPs, and compliance material. Azure OpenAI is used only for answer generation; embeddings, storage, queueing, and search run on free, self-hosted components.

## What it demonstrates

- Asynchronous document ingestion and page-aware citations
- Hybrid retrieval: pgvector similarity + PostgreSQL full-text search
- Tenant and role-based document access filtering
- Prompt-injection screening and grounded-answer guardrails
- Query/audit trail and user feedback capture
- Operational dashboard with ingestion and trust signals

## Architecture

```text
Browser -> FastAPI -> PostgreSQL + pgvector (documents, chunks, audit)
                    -> Redis + Celery (background indexing)
                    -> MinIO (original files)
                    -> Azure OpenAI GPT-5 mini (optional answer synthesis)
                    -> sentence-transformers (free local embeddings)
```

When Azure credentials are not configured, the app remains fully usable in **evidence mode**: it returns the highest-ranked, cited source passages without generating text.

## Run locally

1. Copy `.env.example` to `.env` and add your Azure OpenAI values.
2. Run `docker compose up --build`.
3. Open `http://localhost:8000`.

The compose setup initializes PostgreSQL, MinIO, Redis, API, and a Celery worker. The first run downloads the small local embedding model (`BAAI/bge-small-en-v1.5`).

## Azure configuration

Set the endpoint to your Azure OpenAI resource endpoint, deployment name to your GPT-5 mini deployment, and an API version supported by your resource. Do not commit `.env`.

## API highlights

- `POST /api/documents` - upload and queue a document (`x-user-role`, `x-tenant-id` headers)
- `POST /api/query` - retrieve cited, access-filtered answers
- `GET /api/dashboard` - operational and trust statistics
- `GET /api/audit` - recent query and ingestion audit events
- `POST /api/feedback` - record answer feedback

This is a portfolio MVP. For production, add SSO/OIDC validation, malware scanning, customer-managed encryption keys, a secrets manager, HA database backups, and centralized telemetry.
