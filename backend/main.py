"""FastAPI application and application-lifetime LangGraph checkpoint pool."""
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.config.database import Base, engine
from backend.config.settings import settings
from backend import models
from backend.routes import patients, dentists, appointments, activity, chat, auth, reports, admin

logger = logging.getLogger(__name__)


def _checkpoint_dsn(database_url: str) -> str:
    """Convert SQLAlchemy URLs to a psycopg 3 connection string."""
    url = database_url.strip()
    for driver in ("postgresql+psycopg2://", "postgresql+psycopg://"):
        if url.startswith(driver):
            return "postgresql://" + url[len(driver):]
    return url


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Never start an application that would sign tokens with a hardcoded or
    # placeholder secret.
    from backend.routes.auth import validate_auth_secret
    validate_auth_secret()

    # Keep the SQLAlchemy engine for ordinary API operations and a separate
    # psycopg 3 pool alive for the entire application lifetime.
    Base.metadata.create_all(bind=engine)
    # create_all does not add columns to existing tables; apply additive compatibility changes.
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    with engine.begin() as conn:
        if "display_name" not in {c["name"] for c in inspector.get_columns("auth_users")}:
            conn.execute(text("ALTER TABLE auth_users ADD COLUMN display_name VARCHAR(120)"))
        if "approval_status" not in {c["name"] for c in inspector.get_columns("dentists")}:
            conn.execute(text("ALTER TABLE dentists ADD COLUMN approval_status VARCHAR(20) NOT NULL DEFAULT 'approved'"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_dentists_approval_status ON dentists (approval_status)"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_auth_users_single_admin ON auth_users (role) WHERE role = 'admin'"))

    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        conninfo=_checkpoint_dsn(settings.database_url),
        min_size=1,
        max_size=10,
        timeout=30,
        max_waiting=50,
        max_lifetime=1800,
        max_idle=300,
        reconnect_timeout=30,
        kwargs={"autocommit": True, "prepare_threshold": 0},
        check=ConnectionPool.check_connection,
        open=False,
    )
    try:
        pool.open(wait=True, timeout=30)
        checkpointer = PostgresSaver(pool)
        # Creates LangGraph checkpoint tables if they do not exist.
        checkpointer.setup()
        app.state.checkpoint_pool = pool
        app.state.checkpointer = checkpointer
        logger.info("LangGraph PostgreSQL checkpointer initialized.")
        yield
    except Exception:
        logger.exception("Failed to initialize LangGraph checkpoint storage.")
        raise
    finally:
        app.state.checkpointer = None
        app.state.checkpoint_pool = None
        pool.close()
        logger.info("LangGraph PostgreSQL checkpoint pool closed.")


app = FastAPI(
    title="Dental Clinic Operations Agent",
    version="1.2.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    pool = getattr(app.state, "checkpoint_pool", None)
    if pool is None:
        return {"status": "degraded", "checkpoint_storage": "unavailable"}
    return {"status": "ok", "checkpoint_storage": "configured"}


for route in (auth.router, admin.router, patients.router, dentists.router, appointments.router, activity.router, chat.router, reports.router):
    app.include_router(route, prefix="/api")
