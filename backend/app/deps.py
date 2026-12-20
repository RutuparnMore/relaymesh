"""FastAPI dependency helpers for accessing app-scoped singletons."""

from __future__ import annotations

from fastapi import Request

from app.db.base import DataStore
from app.events.broker import PubSubBroker
from app.events.emitter import ConnectionEventEmitter
from app.storage.blobs import BlobStore


def get_store(request: Request) -> DataStore:
    return request.app.state.store


def get_broker(request: Request) -> PubSubBroker:
    return request.app.state.broker


def get_emitter(request: Request) -> ConnectionEventEmitter:
    return request.app.state.emitter


def get_blob_store(request: Request) -> BlobStore:
    return request.app.state.blob_store
