"""Idempotent database seed script for teams, users, tickets, messages, and Observer.

Passwords are never hardcoded in source: configure them via environment variables
(SEED_ADMIN_PASSWORD, SEED_USER_PASSWORD, SEED_OBSERVER_PASSWORD) or pass
--dev-generate on the CLI to emit fresh random passwords once to stdout.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import secrets
from datetime import datetime, timedelta, timezone

from app.config import get_settings
from app.db.base import DataStore
from app.db.memory import InMemoryDataStore
from app.db.mongo import MongoDataStore
from app.security import hash_password
from app.storage.blobs import BlobStore, LocalBlobStore, S3BlobStore

logger = logging.getLogger(__name__)

DEMO_TEAMS = [
    ("Platform Core", "Auth gateway, API runtime, Kubernetes ingress, and shared SDKs."),
    ("Billing Services", "Invoicing engine, payment webhooks, tax calculations, and ledgers."),
    ("Identity & Security", "IAM policies, JWT rotation, secrets vault, and audit telemetry."),
    ("Data Pipeline", "Streaming ETL, event schemas, warehouse ingestion, and CDC sync."),
    ("Frontend Guild", "Design system, web shells, telemetry visualizations, and accessibility."),
    ("QA Automation", "End-to-end integration suites, contract testing, and release gates."),
]

DEMO_USERS = [
    # (name, email, designation, role, team_name)
    ("Maya Patel", "admin@acme.internal", "Principal Platform Architect", "admin", "Platform Core"),
    ("Liam Chen", "liam.chen@acme.internal", "Senior Backend Engineer", "lead", "Platform Core"),
    ("Priya Nair", "priya.nair@acme.internal", "Staff Payments Engineer", "lead", "Billing Services"),
    ("Omar Farooq", "omar.farooq@acme.internal", "Backend Engineer", "member", "Billing Services"),
    ("Elena Rostova", "elena.rostova@acme.internal", "Security Engineer", "lead", "Identity & Security"),
    ("Noah Alvarez", "noah.alvarez@acme.internal", "Data Platform Engineer", "lead", "Data Pipeline"),
    ("Sofia Kim", "sofia.kim@acme.internal", "Staff Frontend Engineer", "lead", "Frontend Guild"),
    ("Marcus Vance", "marcus.vance@acme.internal", "QA Automation Lead", "lead", "QA Automation"),
    ("Anika Rao", "anika.rao@acme.internal", "QA Analyst", "member", "QA Automation"),
]


async def seed_datastore(
    store: DataStore,
    blob_store: BlobStore,
    *,
    admin_email: str,
    admin_password: str,
    user_password: str,
    observer_name: str,
    observer_password: str,
) -> dict[str, str]:
    now = datetime.now(timezone.utc)
    team_map: dict[str, dict] = {}

    for name, desc in DEMO_TEAMS:
        existing = await store.get_team_by_name(name)
        if existing is None:
            existing = await store.create_team(name=name, description=desc)
        team_map[name] = existing

    user_map: dict[str, dict] = {}
    for full_name, email, designation, role, team_name in DEMO_USERS:
        actual_email = admin_email.lower() if role == "admin" else email.lower()
        existing = await store.get_user_by_email(actual_email)
        if existing is None:
            pw = admin_password if role == "admin" else user_password
            existing = await store.create_user_and_increment_team(
                name=full_name,
                email=actual_email,
                password_hash=hash_password(pw),
                designation=designation,
                role=role,
                team_id=team_map[team_name]["id"],
            )
        user_map[email.lower()] = existing

    admin_user = user_map["admin@acme.internal"]
    await store.upsert_observer_for_admin(
        admin_user_id=admin_user["id"],
        name=admin_email.lower(),
    )
    _ = observer_name
    _ = observer_password

    existing_tickets, _ = await store.list_tickets(limit=1)
    if not existing_tickets:
        # Active bug: Billing -> Identity
        t1 = await store.create_ticket_and_activate_connection(
            ticket_type="bug",
            title="JWT rotation causes 401 spikes on Stripe webhook retries",
            description=(
                "During key rotation windows, Billing webhook consumers reject tokens signed "
                "with the previous kid for ~90 seconds. Repro: replay webhook event while JWKS TTL expires."
            ),
            source_team_id=team_map["Billing Services"]["id"],
            target_team_id=team_map["Identity & Security"]["id"],
            created_by=user_map["priya.nair@acme.internal"]["id"],
            assigned_to=user_map["elena.rostova@acme.internal"]["id"],
            created_at=now - timedelta(minutes=38),
        )
        await store.create_message(
            ticket_id=t1["id"],
            sender_id=user_map["priya.nair@acme.internal"]["id"],
            sender_team_id=team_map["Billing Services"]["id"],
            content="Seeing ~2.4% 401s on billing-webhook-02 during the last rotation cycle.",
            sent_at=now - timedelta(minutes=35),
        )
        await store.create_message(
            ticket_id=t1["id"],
            sender_id=user_map["elena.rostova@acme.internal"]["id"],
            sender_team_id=team_map["Identity & Security"]["id"],
            content="Confirmed: dual-key grace window was clamped to 15s on staging-eu. Preparing patch.",
            sent_at=now - timedelta(minutes=22),
        )

        # Active feature: Frontend -> Platform Core
        t2 = await store.create_ticket_and_activate_connection(
            ticket_type="feature",
            title="Expose cursor pagination metadata header on /v2/deployments",
            description=(
                "Frontend Guild needs X-Next-Cursor and X-Total-Estimate exposed via CORS "
                "for the infinite deployment history table."
            ),
            source_team_id=team_map["Frontend Guild"]["id"],
            target_team_id=team_map["Platform Core"]["id"],
            created_by=user_map["sofia.kim@acme.internal"]["id"],
            assigned_to=user_map["liam.chen@acme.internal"]["id"],
            created_at=now - timedelta(hours=3, minutes=10),
        )
        await store.create_message(
            ticket_id=t2["id"],
            sender_id=user_map["sofia.kim@acme.internal"]["id"],
            sender_team_id=team_map["Frontend Guild"]["id"],
            content="Happy to verify against preview env once Access-Control-Expose-Headers is updated.",
            sent_at=now - timedelta(hours=2, minutes=50),
        )

        # Active help: QA -> Data Pipeline
        t3 = await store.create_ticket_and_activate_connection(
            ticket_type="help",
            title="Clarify CDC schema compatibility flag for ephemeral test DBs",
            description=(
                "Our nightly integration suite fails Avro compatibility check when seeding "
                "synthetic order events. Which registry mode should QA use?"
            ),
            source_team_id=team_map["QA Automation"]["id"],
            target_team_id=team_map["Data Pipeline"]["id"],
            created_by=user_map["marcus.vance@acme.internal"]["id"],
            assigned_to=user_map["noah.alvarez@acme.internal"]["id"],
            created_at=now - timedelta(hours=6),
        )
        await store.create_message(
            ticket_id=t3["id"],
            sender_id=user_map["noah.alvarez@acme.internal"]["id"],
            sender_team_id=team_map["Data Pipeline"]["id"],
            content="Use BACKWARD_TRANSITIVE on the qa-* namespaces; I'll share the exact env snippet shortly.",
            sent_at=now - timedelta(hours=5, minutes=40),
        )

        # Active bug: QA -> Billing
        await store.create_ticket_and_activate_connection(
            ticket_type="bug",
            title="Rounding mismatch on multi-currency credit memo export",
            description=(
                "EUR-to-USD credit notes round down by 0.01 in CSV export compared to the PDF invoice summary."
            ),
            source_team_id=team_map["QA Automation"]["id"],
            target_team_id=team_map["Billing Services"]["id"],
            created_by=user_map["anika.rao@acme.internal"]["id"],
            assigned_to=user_map["omar.farooq@acme.internal"]["id"],
            created_at=now - timedelta(minutes=18),
        )

        # Resolved (idle edge): Data Pipeline -> Platform Core (with real proof artifact!)
        t5 = await store.create_ticket_and_activate_connection(
            ticket_type="bug",
            title="Increase ingress body limit for bulk parquet manifests",
            description="Batch ingestion uploads over 20 MB returned HTTP 413 from ingress proxy.",
            source_team_id=team_map["Data Pipeline"]["id"],
            target_team_id=team_map["Platform Core"]["id"],
            created_by=user_map["noah.alvarez@acme.internal"]["id"],
            assigned_to=user_map["liam.chen@acme.internal"]["id"],
            created_at=now - timedelta(days=2, hours=4),
        )
        proof_bytes = (
            b"diff --git a/ingress.conf b/ingress.conf\n"
            b"-client_max_body_size 20m;\n"
            b"+client_max_body_size 64m;\n"
            b"# Verified: 48MB parquet manifest returned HTTP 201 Created.\n"
        )
        stored = await blob_store.put_proof(
            ticket_id=t5["id"],
            filename="ingress-body-limit.diff",
            content_type="text/plain",
            data=proof_bytes,
        )
        await store.add_proof_to_ticket(
            t5["id"],
            proof_key=stored.key,
            asset_meta={
                "key": stored.key,
                "filename": stored.filename,
                "content_type": stored.content_type,
                "size_bytes": stored.size_bytes,
                "uploaded_by": user_map["liam.chen@acme.internal"]["id"],
                "uploaded_at": now - timedelta(days=2, hours=1),
            },
        )
        await store.resolve_ticket_and_update_connection(
            t5["id"],
            resolved_by=user_map["liam.chen@acme.internal"]["id"],
            resolved_at=now - timedelta(days=2),
        )

    return {
        "admin_email": admin_email,
        "sample_lead_email": "priya.nair@acme.internal",
        "observer_name": observer_name,
    }


async def _run_cli(dev_generate: bool) -> None:
    settings = get_settings()
    admin_pw = settings.seed_admin_password
    user_pw = settings.seed_user_password
    obs_pw = settings.seed_observer_password

    generated = False
    if dev_generate:
        if not admin_pw:
            admin_pw = secrets.token_urlsafe(14)
            generated = True
        if not user_pw:
            user_pw = secrets.token_urlsafe(14)
            generated = True

    if not (admin_pw and user_pw):
        raise SystemExit(
            "SEED_ADMIN_PASSWORD and SEED_USER_PASSWORD must be set "
            "(or pass --dev-generate)."
        )

    store: DataStore
    if settings.mongodb_uri:
        store = MongoDataStore(
            settings.mongodb_uri,
            settings.mongodb_db_name,
            settings.mongodb_connect_timeout_ms,
        )
        try:
            await store.connect()
        except Exception:
            if not settings.dev_fallbacks_enabled:
                raise
            store = InMemoryDataStore()
            await store.connect()
    else:
        store = InMemoryDataStore()
        await store.connect()

    blob_store: BlobStore
    if settings.s3_endpoint_url and settings.s3_access_key and settings.s3_secret_key:
        s3 = S3BlobStore(settings)
        try:
            await s3.ensure_bucket()
            blob_store = s3
        except Exception:
            if not settings.dev_fallbacks_enabled:
                raise
            blob_store = LocalBlobStore(settings)
    else:
        blob_store = LocalBlobStore(settings)

    summary = await seed_datastore(
        store,
        blob_store,
        admin_email=settings.seed_admin_email,
        admin_password=admin_pw,
        user_password=user_pw,
        observer_name=settings.seed_observer_name,
        observer_password=obs_pw,
    )
    await store.close()
    print("Seed completed successfully.")
    print(f"  Store mode:   {store.mode}")
    print(f"  Blob mode:    {blob_store.mode}")
    print(f"  Admin login:  {summary['admin_email']} (Observer Console is admin-only + TOTP 2FA)")
    print(f"  Lead login:   {summary['sample_lead_email']}")
    if generated:
        print(f"  Generated ADMIN password:    {admin_pw}")
        print(f"  Generated USER password:     {user_pw}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Idempotent seed script.")
    parser.add_argument(
        "--dev-generate",
        action="store_true",
        help="Generate random credentials if seed password env vars are unset.",
    )
    args = parser.parse_args()
    asyncio.run(_run_cli(args.dev_generate))


if __name__ == "__main__":
    main()
