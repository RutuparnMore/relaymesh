"""Observation Plane service — strictly isolated from content collections."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.db.base import DataStore
from app.schemas.observer import (
    ConnectionEventPayload,
    ConnectionStatus,
    ObserverConnectionEdge,
    ObserverEventsResponse,
    ObserverTeamNode,
    TimeWindow,
    TopologyResponse,
)

_WINDOW_DELTAS: dict[TimeWindow, timedelta | None] = {
    "1h": timedelta(hours=1),
    "24h": timedelta(hours=24),
    "7d": timedelta(days=7),
    "all": None,
}


def _cutoff(window: TimeWindow, now: datetime) -> datetime | None:
    delta = _WINDOW_DELTAS.get(window)
    return now - delta if delta is not None else None


async def build_topology(
    store: DataStore,
    *,
    window: TimeWindow = "24h",
    team_id: str | None = None,
) -> TopologyResponse:
    now = datetime.now(timezone.utc)
    since = _cutoff(window, now)

    team_rows = await store.get_observer_team_projections()
    event_rows = await store.get_observer_connection_events(
        since=since,
        team_id=team_id,
        limit=2000,
    )

    nodes_by_id: dict[str, ObserverTeamNode] = {
        row["id"]: ObserverTeamNode(id=row["id"], name=row["name"])
        for row in team_rows
    }

    # Aggregate undirected team pairs using canonical pair key to avoid duplicate edges.
    pair_event_counts: dict[tuple[str, str], int] = {}
    pair_latest_event: dict[tuple[str, str], dict] = {}
    for ev in event_rows:
        src = ev["source_team_id"]
        tgt = ev["target_team_id"]
        if src == tgt:
            continue
        key = (src, tgt) if src < tgt else (tgt, src)
        pair_event_counts[key] = pair_event_counts.get(key, 0) + 1
        prev = pair_latest_event.get(key)
        if prev is None or ev["timestamp"] > prev["timestamp"]:
            pair_latest_event[key] = ev

    pair_ledger: dict[tuple[str, str], dict] = {}
    for team in team_rows:
        owner_id = team["id"]
        for conn in team.get("connections", []):
            peer_id = conn["team_id"]
            if owner_id == peer_id:
                continue
            key = (owner_id, peer_id) if owner_id < peer_id else (peer_id, owner_id)
            last_at = conn.get("last_activity_at")
            existing = pair_ledger.get(key)
            if existing is None or (
                last_at is not None
                and (existing["last_activity_at"] is None or last_at > existing["last_activity_at"])
            ):
                pair_ledger[key] = {
                    "source_team_id": owner_id,
                    "target_team_id": peer_id,
                    "status": conn["status"],
                    "active_count": int(conn.get("active_ticket_count", 0)),
                    "total_count": int(conn.get("total_ticket_count", 0)),
                    "last_activity_at": last_at,
                }

    edges: list[ObserverConnectionEdge] = []
    all_keys = set(pair_ledger.keys()) | set(pair_event_counts.keys())
    for key in sorted(all_keys):
        if team_id and team_id not in key:
            continue
        ledger = pair_ledger.get(key)
        latest_ev = pair_latest_event.get(key)
        ev_count = pair_event_counts.get(key, 0)

        last_at: datetime | None = None
        if ledger and ledger["last_activity_at"] is not None:
            last_at = ledger["last_activity_at"]
        if latest_ev and (last_at is None or latest_ev["timestamp"] > last_at):
            last_at = latest_ev["timestamp"]

        if since is not None:
            in_window = ev_count > 0 or (last_at is not None and last_at >= since)
            if not in_window:
                continue

        src = latest_ev["source_team_id"] if latest_ev else (ledger["source_team_id"] if ledger else key[0])
        tgt = latest_ev["target_team_id"] if latest_ev else (ledger["target_team_id"] if ledger else key[1])
        active_count = ledger["active_count"] if ledger else 0
        status: ConnectionStatus = "active" if active_count > 0 else (
            ledger["status"] if ledger else (latest_ev["status"] if latest_ev else "idle")
        )
        effective_events = ev_count if ev_count > 0 else (ledger["total_count"] if ledger else 0)
        edges.append(
            ObserverConnectionEdge(
                source_team_id=src,
                target_team_id=tgt,
                status=status,
                active_count=active_count,
                event_count=effective_events,
                last_activity_at=last_at,
            )
        )

    if team_id and team_id in nodes_by_id:
        keep_ids = {team_id}
        for edge in edges:
            keep_ids.add(edge.source_team_id)
            keep_ids.add(edge.target_team_id)
        nodes = [nodes_by_id[nid] for nid in sorted(keep_ids) if nid in nodes_by_id]
        nodes.sort(key=lambda n: n.name.lower())
    else:
        nodes = list(nodes_by_id.values())

    return TopologyResponse(
        nodes=nodes,
        edges=edges,
        window=window,
        filtered_team_id=team_id,
        generated_at=now,
    )


async def fetch_sanitized_events(
    store: DataStore,
    *,
    window: TimeWindow = "24h",
    team_id: str | None = None,
    limit: int = 100,
) -> ObserverEventsResponse:
    now = datetime.now(timezone.utc)
    since = _cutoff(window, now)
    rows = await store.get_observer_connection_events(
        since=since,
        team_id=team_id,
        limit=min(max(limit, 1), 500),
    )
    return ObserverEventsResponse(
        events=[
            ConnectionEventPayload(
                source_team_id=r["source_team_id"],
                target_team_id=r["target_team_id"],
                status=r["status"],
                timestamp=r["timestamp"],
            )
            for r in rows
        ],
        window=window,
        filtered_team_id=team_id,
    )
