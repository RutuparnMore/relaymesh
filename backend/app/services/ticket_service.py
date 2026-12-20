"""Ticket hydration and lifecycle helpers for the Communication Plane."""

from __future__ import annotations

from typing import Any

from app.db.base import DataStore
from app.schemas.tickets import ProofAssetResponse, TicketResponse
from app.storage.blobs import BlobStore


async def hydrate_tickets(
    store: DataStore,
    blob_store: BlobStore,
    tickets: list[dict[str, Any]],
) -> list[TicketResponse]:
    if not tickets:
        return []
    teams = await store.list_teams()
    users = await store.list_users()
    team_names = {t["id"]: t["name"] for t in teams}
    user_names = {u["id"]: u["name"] for u in users}

    results: list[TicketResponse] = []
    for t in tickets:
        assets: list[ProofAssetResponse] = []
        for meta in t.get("proof_assets_meta", []):
            url = await blob_store.generate_download_url(meta["key"], meta["filename"])
            assets.append(
                ProofAssetResponse(
                    key=meta["key"],
                    filename=meta["filename"],
                    content_type=meta["content_type"],
                    size_bytes=meta["size_bytes"],
                    url=url,
                    uploaded_by=meta["uploaded_by"],
                    uploaded_at=meta["uploaded_at"],
                )
            )
        results.append(
            TicketResponse(
                id=t["id"],
                type=t["type"],
                title=t["title"],
                description=t["description"],
                resolved=t["resolved"],
                created_at=t["created_at"],
                created_by=t["created_by"],
                created_by_name=user_names.get(t["created_by"], ""),
                assigned_to=t.get("assigned_to"),
                assigned_to_name=(
                    user_names.get(t["assigned_to"], "") if t.get("assigned_to") else None
                ),
                resolved_at=t.get("resolved_at"),
                resolved_by=t.get("resolved_by"),
                resolved_by_name=(
                    user_names.get(t["resolved_by"], "") if t.get("resolved_by") else None
                ),
                proof=list(t.get("proof", [])),
                proof_assets=assets,
                source_team_id=t["source_team_id"],
                source_team_name=team_names.get(t["source_team_id"], ""),
                target_team_id=t["target_team_id"],
                target_team_name=team_names.get(t["target_team_id"], ""),
            )
        )
    return results


async def hydrate_ticket(
    store: DataStore,
    blob_store: BlobStore,
    ticket: dict[str, Any],
) -> TicketResponse:
    return (await hydrate_tickets(store, blob_store, [ticket]))[0]
