# Chat Simulation Review Snapshot

> Sanitized source snapshot for code review. It contains no production credentials,
> private repository history, uploaded business documents, user data, or generated
> exports.

这是一个用于制作微信 / 企业微信风格模拟对话素材的 Web 应用。运营人员可以创建或
AI 生成对话、编辑消息与素材、实时预览手机界面，并在人工确认后导出 PNG。

## Responsible use

本项目只能用于获得授权的原型设计、测试、培训和内容审核。不得用于冒充真实个人或
机构、伪造交易证据、欺骗传播或其他违法用途。微信、企业微信及相关标识属于其各自
权利人；本项目与相关平台不存在隶属或官方合作关系。

## Architecture

```text
Browser editor (HTML/CSS/JS)
        |
        v
FastAPI API ---- SQLAlchemy ---- SQLite / PostgreSQL
        |
        +---- RAG retrieval ---- Embedding API ---- Qdrant
        |
        +---- OpenAI-compatible chat model
        |
        +---- Jinja2 templates ---- Playwright ---- PNG
```

## Main features

- WeChat and WeCom-style preview templates
- Dialogue and message CRUD with revision checks
- Image, avatar, sticker, quick-reply, quote and mini-program-card editing
- TXT / CSV / DOCX / XLS / XLSX knowledge ingestion
- Cleaning, privacy redaction, chunking, embedding and vector retrieval
- OpenAI-compatible structured dialogue generation
- Human approval followed by Playwright PNG export
- SQLite offline mode and PostgreSQL / Qdrant production mode

## Safe offline start

Requirements:

- Python 3.12
- A Chromium installation managed by Playwright

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

macOS / Linux:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m playwright install chromium
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>.

No `.env` file is required for the offline review path. The application defaults to:

- SQLite
- mock dialogue generation
- hash embeddings
- in-process vector storage
- inline knowledge jobs

These defaults are intended for development only.

## Configuration

Copy `.env.example` to `.env` and edit `.env` when external services are needed.
Never commit `.env` or paste credentials into frontend JavaScript.

Important groups:

| Purpose | Variables |
| --- | --- |
| Database | `CHAT_DATABASE_URL`, `CHAT_AUTO_CREATE_SCHEMA` |
| Chat model | `CHAT_LLM_PROVIDER`, `CHAT_LLM_BASE_URL`, `CHAT_LLM_API_KEY`, `CHAT_LLM_MODEL` |
| Embedding | `CHAT_EMBEDDING_PROVIDER`, `CHAT_EMBEDDING_API_KEY`, `CHAT_DASHSCOPE_API_KEY` |
| Vector store | `CHAT_VECTOR_STORE_PROVIDER`, `CHAT_QDRANT_URL`, `CHAT_QDRANT_API_KEY` |
| Worker | `CHAT_KNOWLEDGE_INLINE_JOBS`, `CHAT_KNOWLEDGE_WORKER_MAX_ATTEMPTS` |

Changing an embedding model or vector dimension requires a compatible Qdrant
collection and reindexing existing documents.

## Source map

```text
app/main.py                 FastAPI entry point
app/api/                    HTTP routes
app/models.py               SQLAlchemy models
app/schemas.py              API validation
app/services/generator.py   RAG + LLM dialogue generation
app/services/renderer.py    Shared preview and export rendering
app/knowledge/              parsing, cleaning, chunking and vector retrieval
app/templates/              WeChat / WeCom Jinja2 templates
web/                        browser editor
alembic/                    PostgreSQL migrations
tests/                      API, migration and service tests
```

The active browser entry is `web/index.html`. The preview and PNG export share
the templates under `app/templates/`.

## Validation

```bash
python -m unittest discover -s tests -v
```

The JavaScript entry can also be syntax-checked with:

```bash
node --check web/app.js
```

## Review focus and known limitations

- There is no real authentication. `X-User-ID` and a browser cookie provide
  namespace separation only. Do not expose the application directly to the public.
- Generation and export use in-process background tasks; a process restart can
  leave work pending.
- The readiness probe checks the database but not the model provider, Qdrant,
  embedding service or Playwright.
- Dependency constraints currently use lower bounds rather than a reproducible lockfile.
- Production operation expects externally managed PostgreSQL and Qdrant services.
- In-memory vector storage is not persistent across process restarts.

## Public snapshot policy

This repository intentionally excludes:

- production `.env` files and credentials
- previous Git history
- uploaded Word / Excel business documents
- user databases, assets, corpus files and exports
- internal requirement documents, PDFs and screenshots

The review snapshot also separates chat-model and embedding credentials so that
one provider's key is never used as an automatic fallback for another provider.

If a secret is found, revoke it before opening an issue or sharing it anywhere.

## License

No open-source license is granted. This source is published for review only.
