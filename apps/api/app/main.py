from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.agents.checkpointer import get_checkpointer
from app.api.v1 import api_router
from app.core.config import settings
from app.core.db import get_session
from app.core.logging import configure_logging
from app.services.llm_source_service import seed_from_env
from app.services.user_service import seed_admin_from_env
from app.tools import get_all_tools


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    # Load MCP tools (e.g. weather) at startup so first request doesn't
    # pay the cold-start cost. Failures are non-fatal — agent still works
    # with local-only tools.
    await get_all_tools()
    # Initialize the Postgres checkpointer so the first chat request
    # doesn't pay the schema-creation cost. Setup is idempotent.
    await get_checkpointer()
    async for session in get_session():
        # One-time env→DB seed for LLM sources. Idempotent: only inserts a
        # `{provider}-default` row if no source for that provider exists yet.
        # Existing DB rows (e.g. configured via admin UI) are left alone —
        # env credentials stop mattering the moment any DB row appears.
        seeded = await seed_from_env(session, settings)
        if seeded:
            import logging
            logging.getLogger(__name__).info(
                "seeded llm_sources from env: %s", seeded,
            )
        # One-time env→DB seed for the default admin account. Same
        # idempotency shape as seed_from_env above: only creates an
        # is_admin=True row when the users table is empty AND both
        # ADMIN_EMAIL and ADMIN_PASSWORD are set. Once any user exists
        # (incl. one inserted manually via SQL) the env values stop
        # mattering — the admin just logs in with whichever credential
        # already lives in the DB.
        admin = await seed_admin_from_env(
            session, settings.admin_email, settings.admin_password,
        )
        if admin:
            import logging
            logging.getLogger(__name__).info(
                "seeded default admin from env: %s", admin,
            )
        break
    yield


app = FastAPI(
    title="Jlmlh Agent API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> dict[str, str]:
    return {"status": "ready"}