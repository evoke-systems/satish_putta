from pathlib import Path
from contextlib import asynccontextmanager
import logging
import sys

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.image_generation import router as image_generation_router
from app.api.nl2sql import router as nl2sql_router
from app.api.pdf_rag import router as pdf_rag_router
from app.api.threads import router as threads_router
from app.api.research import router as research_api_router
from app.api.v1.endpoints.tools import router as tools_v1_router
from app.routers.dataframe_router import router as dataframe_router
from app.routers.research_router import router as research_router
from app.routers.tictactoe_router import router as tictactoe_router
from app.core.config import settings
from app.db.session import engine

# Import models so SQLAlchemy registers them before create_all
import app.models.user  # noqa: F401
import app.models.thread  # noqa: F401
import app.models.message  # noqa: F401
import app.models.pdf_document  # noqa: F401
import app.models.db_connection  # noqa: F401
from app.db.session import Base


def _configure_backend_logging() -> None:
    # Configure root logger with console output
    log_format = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)

    # Remove existing handlers to avoid duplicates
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)

    # Add fresh console handler to stdout
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(logging.Formatter(log_format))
    root_logger.addHandler(console_handler)

    # Set app loggers explicitly to INFO and ensure propagation
    for logger_name in ["app", "app.api", "app.routers", "app.agents", "app.services"]:
        logger_obj = logging.getLogger(logger_name)
        logger_obj.setLevel(logging.INFO)
        logger_obj.propagate = True

    # Specific research loggers
    logging.getLogger("app.routers.research_router").setLevel(logging.INFO)
    logging.getLogger("app.routers.research_router").propagate = True
    logging.getLogger("app.agents.research_agent").setLevel(logging.INFO)
    logging.getLogger("app.agents.research_agent").propagate = True
    logging.getLogger("app.services.research_digest_agent_service").setLevel(logging.INFO)
    logging.getLogger("app.services.research_digest_agent_service").propagate = True

    # Suppress noisy HTTP libs
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)


_configure_backend_logging()
logger = logging.getLogger(__name__)


# Test that logging is working at startup
logger.info("=" * 100)
logger.info("[BACKEND_STARTUP] Logging configured successfully | handler=StreamHandler(sys.stdout) | level=INFO")
logger.info("[BACKEND_STARTUP] Research Digest Agent endpoint: POST /api/research/stream or GET /api/research/stream")
logger.info("[BACKEND_STARTUP] Expected logs will start with [RESEARCH_AGENT] prefix when research endpoint is called")
logger.info("=" * 100)


@asynccontextmanager
async def lifespan(app: FastAPI):
    import asyncio
    from sqlalchemy import text

    # Retry DB init — Supabase can take 60-90s to fully wake after a cold unpause.
    logger.info("[BACKEND] lifespan startup | db_init=starting")
    max_attempts = 8
    for attempt in range(1, max_attempts + 1):
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

                # Idempotent column migrations — users table
                for col, definition in [
                    ("display_name", "VARCHAR(255)"),
                    ("google_id",    "VARCHAR(255)"),
                ]:
                    await conn.execute(text(
                        f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {col} {definition};"
                    ))

                # Project 5 — idempotent column migrations
                for col, definition in [
                    ("attachment_url",  "TEXT"),
                    ("attachment_type", "VARCHAR(20)"),
                ]:
                    await conn.execute(text(
                        f"ALTER TABLE chat_messages ADD COLUMN IF NOT EXISTS {col} {definition};"
                    ))

                # Project 7 — PDF metadata table
                await conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS pdf_documents (
                        id SERIAL PRIMARY KEY,
                        thread_id VARCHAR(255) REFERENCES threads(id),
                        pdf_name VARCHAR(255),
                        pdf_path TEXT,
                        chunk_count INTEGER,
                        processed_at TIMESTAMPTZ DEFAULT NOW()
                    );
                """))

                # Project 8 — DB connection metadata table
                await conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS db_connections (
                        id SERIAL PRIMARY KEY,
                        thread_id VARCHAR(255) REFERENCES threads(id),
                        db_type VARCHAR(20),
                        host VARCHAR(255),
                        port INTEGER,
                        database_name VARCHAR(255),
                        username VARCHAR(255),
                        connected_at TIMESTAMPTZ DEFAULT NOW()
                    );
                """))
            break
        except Exception as exc:
            wait = 10
            print(f"DB connection attempt {attempt}/{max_attempts} failed ({exc}).")
            if attempt < max_attempts:
                print(f"Retrying in {wait}s...")
                await asyncio.sleep(wait)
            else:
                print("WARNING: Database initialization skipped after all retries. App started; DB-dependent features may fail until connectivity is restored.")
    yield


app = FastAPI(title=settings.APP_NAME, version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def source_mode_middleware(request: Request, call_next):
    raw_mode = request.headers.get("X-Research-Source")
    if raw_mode:
        mode = raw_mode.strip().lower()
        if mode in {"arxiv", "mcp"}:
            request.state.research_source_mode = mode
        else:
            request.state.research_source_mode = "arxiv"
    else:
        request.state.research_source_mode = "arxiv"

    use_mcp_header = request.headers.get("X-Use-MCP-Tools")
    if use_mcp_header is not None:
        request.state.use_mcp_tools = use_mcp_header.strip().lower() in {"1", "true", "yes", "on"}
    else:
        request.state.use_mcp_tools = settings.USE_MCP_TOOLS

    return await call_next(request)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


app.include_router(auth_router)
app.include_router(threads_router)
app.include_router(chat_router)
app.include_router(image_generation_router)
app.include_router(nl2sql_router)
app.include_router(pdf_rag_router)
app.include_router(dataframe_router)
app.include_router(research_api_router)
app.include_router(research_router)
app.include_router(tictactoe_router)
app.include_router(tools_v1_router)

uploads_dir = Path(settings.UPLOAD_DIR)
uploads_dir.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(uploads_dir)), name="uploads")
