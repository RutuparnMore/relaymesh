"""FastAPI application entrypoint with dual-plane routers and graceful infra init."""

from __future__ import annotations

import logging
import secrets
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.db.base import DataStore
from app.db.memory import InMemoryDataStore
from app.db.mongo import MongoDataStore
from app.events.broker import InMemoryPubSubBroker, PubSubBroker, RedisPubSubBroker
from app.events.emitter import ConnectionEventEmitter
from app.mfa import FailedAttemptGuard
from app.routers import auth, observer, observer_auth, teams, tickets, users
from app.seed import seed_datastore
from app.storage.blobs import BlobStore, LocalBlobStore, S3BlobStore

logger = logging.getLogger(__name__)


async def _init_datastore(settings: Settings) -> DataStore:
    if settings.mongodb_uri:
        mongo = MongoDataStore(
            settings.mongodb_uri,
            settings.mongodb_db_name,
            settings.mongodb_connect_timeout_ms,
        )
        try:
            await mongo.connect()
            if settings.is_prod and not mongo.supports_transactions:
                raise RuntimeError(
                    "Production MongoDB must be a replica set or sharded cluster for ACID transactions."
                )
            return mongo
        except Exception as exc:
            if not settings.dev_fallbacks_enabled:
                raise
            logger.warning("MongoDB unavailable (%s); falling back to in-memory dev store.", exc)
    elif not settings.dev_fallbacks_enabled:
        raise RuntimeError("MONGODB_URI is required when DEV_FALLBACKS_ENABLED=false.")

    mem = InMemoryDataStore()
    await mem.connect()
    return mem


async def _init_broker(settings: Settings) -> PubSubBroker:
    if settings.redis_url:
        redis_broker = RedisPubSubBroker(settings.redis_url)
        try:
            await redis_broker.start()
            return redis_broker
        except Exception as exc:
            if not settings.dev_fallbacks_enabled:
                raise
            logger.warning("Redis unavailable (%s); falling back to in-memory pub/sub broker.", exc)
    elif not settings.dev_fallbacks_enabled:
        raise RuntimeError("REDIS_URL is required when DEV_FALLBACKS_ENABLED=false.")

    mem = InMemoryPubSubBroker()
    await mem.start()
    return mem


async def _init_blob_store(settings: Settings) -> BlobStore:
    if settings.s3_endpoint_url and settings.s3_access_key and settings.s3_secret_key:
        s3 = S3BlobStore(settings)
        try:
            await s3.ensure_bucket()
            return s3
        except Exception as exc:
            if not settings.dev_fallbacks_enabled:
                raise
            logger.warning("S3/MinIO unavailable (%s); falling back to local signed filesystem store.", exc)
    elif settings.s3_access_key and settings.s3_secret_key and settings.s3_bucket:
        s3 = S3BlobStore(settings)
        try:
            await s3.ensure_bucket()
            return s3
        except Exception as exc:
            if not settings.dev_fallbacks_enabled:
                raise
            logger.warning("AWS S3 unavailable (%s); falling back to local signed filesystem store.", exc)
    elif not settings.dev_fallbacks_enabled:
        raise RuntimeError("S3 credentials are required when DEV_FALLBACKS_ENABLED=false.")

    return LocalBlobStore(settings)


def create_app(
    *,
    store_override: DataStore | None = None,
    broker_override: PubSubBroker | None = None,
    blob_override: BlobStore | None = None,
    auto_seed: bool | None = None,
) -> FastAPI:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        settings.validate_production_secrets()

        store = store_override or await _init_datastore(settings)
        if store_override is not None:
            await store.connect()
        broker = broker_override or await _init_broker(settings)
        if broker_override is not None:
            await broker.start()
        blob_store = blob_override or await _init_blob_store(settings)
        emitter = ConnectionEventEmitter(broker)

        app.state.store = store
        app.state.broker = broker
        app.state.blob_store = blob_store
        app.state.emitter = emitter
        app.state.observer_auth_guard = FailedAttemptGuard(
            max_attempts=settings.observer_max_failed_attempts,
            window_seconds=settings.observer_lockout_seconds,
        )
        app.state.workspace_auth_guard = FailedAttemptGuard(
            max_attempts=settings.user_max_failed_attempts,
            window_seconds=settings.user_lockout_seconds,
        )
        if settings.admin_signup_code:
            app.state.admin_signup_code = settings.admin_signup_code
        elif settings.dev_fallbacks_enabled and store.mode == "memory":
            ephemeral_invite = secrets.token_urlsafe(12)
            app.state.admin_signup_code = ephemeral_invite
            logger.info("Ephemeral admin signup invite code -> %s", ephemeral_invite)
        else:
            app.state.admin_signup_code = ""
        if settings.employee_signup_code:
            app.state.employee_signup_code = settings.employee_signup_code
        elif settings.dev_fallbacks_enabled and store.mode == "memory":
            ephemeral_emp_invite = secrets.token_urlsafe(12)
            app.state.employee_signup_code = ephemeral_emp_invite
            logger.info("Ephemeral employee signup invite code -> %s", ephemeral_emp_invite)
        else:
            app.state.employee_signup_code = ""

        should_seed = (
            auto_seed
            if auto_seed is not None
            else (settings.auto_seed_memory_mode and store.mode == "memory")
        )
        if should_seed:
            admin_pw = settings.seed_admin_password or secrets.token_urlsafe(12)
            user_pw = settings.seed_user_password or secrets.token_urlsafe(12)
            obs_pw = settings.seed_observer_password or secrets.token_urlsafe(12)
            info = await seed_datastore(
                store,
                blob_store,
                admin_email=settings.seed_admin_email,
                admin_password=admin_pw,
                user_password=user_pw,
                observer_name=settings.seed_observer_name,
                observer_password=obs_pw,
            )
            logger.info(
                "Dev memory store seeded. Admin=%s | Lead=%s (Observer Console is admin-only + TOTP MFA)",
                info["admin_email"],
                info["sample_lead_email"],
            )
            if not (settings.seed_admin_password and settings.seed_user_password):
                logger.info(
                    "Ephemeral dev credentials -> admin: %s | users: %s",
                    admin_pw,
                    user_pw,
                )

        yield

        await broker.close()
        await store.close()

    app = FastAPI(
        title="Cross-Team Dev Communication & Observer API",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if settings.is_prod:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
            )
        return response

    @app.get("/api/health", tags=["health"])
    async def health(request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "datastore": request.app.state.store.mode,
                "transactions": request.app.state.store.supports_transactions,
                "broker": request.app.state.broker.mode,
                "storage": request.app.state.blob_store.mode,
            }
        )

    # Isolated modular routers matching specification
    app.include_router(auth.router)
    app.include_router(teams.router)
    app.include_router(users.router)
    app.include_router(tickets.router)
    app.include_router(observer_auth.router)
    app.include_router(observer.router)

    # Optional unified SPA serving (used by single-container Render / Railway deploys)
    if settings.static_frontend_dir is not None:
        static_root = settings.static_frontend_dir.resolve()
        index_html = static_root / "index.html"
        if index_html.is_file():
            assets_dir = static_root / "assets"
            if assets_dir.is_dir():
                app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

            @app.get("/{full_path:path}", include_in_schema=False)
            async def serve_spa(full_path: str):
                if full_path.startswith(("api/", "ws/")):
                    return JSONResponse({"detail": "Not Found"}, status_code=404)
                candidate = (static_root / full_path).resolve()
                if full_path and candidate.is_relative_to(static_root) and candidate.is_file():
                    return FileResponse(str(candidate))
                return FileResponse(str(index_html))

    return app


app = create_app()
