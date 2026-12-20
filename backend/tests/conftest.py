from __future__ import annotations

import asyncio
import secrets
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.db.memory import InMemoryDataStore
from app.events.broker import InMemoryPubSubBroker
from app.main import create_app
from app.security import hash_password
from app.storage.blobs import LocalBlobStore


@pytest.fixture()
def test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    user_secret = secrets.token_urlsafe(32)
    user_mfa_key = secrets.token_urlsafe(32)
    obs_secret = secrets.token_urlsafe(32)
    mfa_key = secrets.token_urlsafe(32)
    file_secret = secrets.token_urlsafe(32)
    admin_invite = secrets.token_urlsafe(16)
    employee_invite = secrets.token_urlsafe(16)

    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEV_FALLBACKS_ENABLED", "true")
    monkeypatch.setenv("AUTO_SEED_MEMORY_MODE", "false")
    monkeypatch.setenv("USER_JWT_SECRET", user_secret)
    monkeypatch.setenv("USER_MFA_ENCRYPTION_KEY", user_mfa_key)
    monkeypatch.setenv("USER_COOKIE_SECURE", "false")
    monkeypatch.setenv("OBSERVER_JWT_SECRET", obs_secret)
    monkeypatch.setenv("OBSERVER_MFA_ENCRYPTION_KEY", mfa_key)
    monkeypatch.setenv("ADMIN_SIGNUP_CODE", admin_invite)
    monkeypatch.setenv("EMPLOYEE_SIGNUP_CODE", employee_invite)
    monkeypatch.setenv("OBSERVER_COOKIE_SECURE", "false")
    monkeypatch.setenv("LOCAL_FILE_SIGNING_SECRET", file_secret)
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "proofs"))
    get_settings.cache_clear()

    settings = get_settings()
    store = InMemoryDataStore()
    broker = InMemoryPubSubBroker()
    blob_store = LocalBlobStore(settings)

    app = create_app(
        store_override=store,
        broker_override=broker,
        blob_override=blob_store,
        auto_seed=False,
    )

    passwords = {
        "admin": secrets.token_urlsafe(12),
        "user": secrets.token_urlsafe(12),
    }

    with TestClient(app) as client:
        async def _setup():
            team_a = await store.create_team(name="Alpha Core", description="Core APIs")
            team_b = await store.create_team(name="Beta Billing", description="Payments")
            team_c = await store.create_team(name="Gamma Data", description="ETL Pipelines")

            admin = await store.create_user_and_increment_team(
                name="Admin One",
                email="admin@test.internal",
                password_hash=hash_password(passwords["admin"]),
                designation="Principal Engineer",
                role="admin",
                team_id=team_a["id"],
            )
            alice = await store.create_user_and_increment_team(
                name="Alice Alpha",
                email="alice@test.internal",
                password_hash=hash_password(passwords["user"]),
                designation="Senior Backend Engineer",
                role="lead",
                team_id=team_a["id"],
            )
            bob = await store.create_user_and_increment_team(
                name="Bob Beta",
                email="bob@test.internal",
                password_hash=hash_password(passwords["user"]),
                designation="Payments Engineer",
                role="member",
                team_id=team_b["id"],
            )
            charlie = await store.create_user_and_increment_team(
                name="Charlie Gamma",
                email="charlie@test.internal",
                password_hash=hash_password(passwords["user"]),
                designation="Data Engineer",
                role="member",
                team_id=team_c["id"],
            )
            obs = await store.upsert_observer_for_admin(
                admin_user_id=admin["id"],
                name="admin@test.internal",
            )
            return {
                "teams": {"alpha": team_a, "beta": team_b, "gamma": team_c},
                "users": {"admin": admin, "alice": alice, "bob": bob, "charlie": charlie},
                "observer": obs,
            }

        entities = client.portal.call(_setup) if hasattr(client, "portal") else asyncio.run(_setup())
        yield {
            "client": client,
            "store": store,
            "broker": broker,
            "passwords": passwords,
            "admin_invite_code": admin_invite,
            "employee_invite_code": employee_invite,
            "entities": entities,
            "settings": settings,
            "app": app,
        }

    get_settings.cache_clear()
