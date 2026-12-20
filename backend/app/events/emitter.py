"""Unidirectional Connection Event Emitter bridging Communication -> Observation plane."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from app.events.broker import PubSubBroker
from app.schemas.observer import ConnectionEventPayload, ConnectionStatus

OBSERVER_CONNECTIONS_CHANNEL = "observer:connections"

logger = logging.getLogger(__name__)


class ConnectionEventEmitter:
    """Strictly unidirectional emitter that scrubs everything except connection metadata.

    Payload contains only: { source_team_id, target_team_id, status, timestamp }.
    """

    def __init__(self, broker: PubSubBroker) -> None:
        self._broker = broker

    async def emit(
        self,
        *,
        source_team_id: str,
        target_team_id: str,
        status: ConnectionStatus,
        timestamp: datetime | None = None,
    ) -> ConnectionEventPayload:
        ts = timestamp or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        payload = ConnectionEventPayload(
            source_team_id=str(source_team_id),
            target_team_id=str(target_team_id),
            status=status,
            timestamp=ts,
        )
        try:
            await self._broker.publish(OBSERVER_CONNECTIONS_CHANNEL, payload.model_dump_json())
        except Exception as exc:  # non-blocking telemetry failure must not break ticket flow
            logger.warning("Failed to publish sanitized connection event: %s", exc)
        return payload
