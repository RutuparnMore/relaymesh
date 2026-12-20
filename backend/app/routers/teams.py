"""Team administration router (/api/teams)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from app.db.base import DataStore, DuplicateEntityError
from app.deps import get_store
from app.schemas.teams import TeamCreateRequest, TeamResponse, TeamUpdateRequest
from app.security import AuthenticatedUser, get_current_user, require_admin

router = APIRouter(prefix="/api/teams", tags=["teams"])


@router.get("", response_model=list[TeamResponse])
async def list_teams(
    _user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
) -> list[TeamResponse]:
    teams = await store.list_teams()
    return [TeamResponse(**t) for t in teams]


@router.get("/{team_id}", response_model=TeamResponse)
async def get_team(
    team_id: str,
    _user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
) -> TeamResponse:
    team = await store.get_team(team_id)
    if team is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found.")
    return TeamResponse(**team)


@router.post("", response_model=TeamResponse, status_code=status.HTTP_201_CREATED)
async def create_team(
    body: TeamCreateRequest,
    _admin: AuthenticatedUser = Depends(require_admin),
    store: DataStore = Depends(get_store),
) -> TeamResponse:
    try:
        team = await store.create_team(name=body.name, description=body.description)
    except DuplicateEntityError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return TeamResponse(**team)


@router.patch("/{team_id}", response_model=TeamResponse)
async def update_team(
    team_id: str,
    body: TeamUpdateRequest,
    _admin: AuthenticatedUser = Depends(require_admin),
    store: DataStore = Depends(get_store),
) -> TeamResponse:
    try:
        team = await store.update_team(team_id, name=body.name, description=body.description)
    except DuplicateEntityError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if team is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Team not found.")
    return TeamResponse(**team)
