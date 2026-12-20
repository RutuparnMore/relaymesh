"""User management and team reassignment router (/api/users)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.db.base import DataStore, DuplicateEntityError, EntityNotFoundError
from app.deps import get_store
from app.schemas.users import UserCreateRequest, UserResponse, UserUpdateRequest
from app.security import AuthenticatedUser, get_current_user, hash_password, require_admin

router = APIRouter(prefix="/api/users", tags=["users"])


def _to_response(user: dict, team_names: dict[str, str]) -> UserResponse:
    return UserResponse(
        id=user["id"],
        name=user["name"],
        email=user["email"],
        designation=user["designation"],
        role=user["role"],
        team_id=user["team_id"],
        team_name=team_names.get(user["team_id"], ""),
    )


@router.get("", response_model=list[UserResponse])
async def list_users(
    team_id: str | None = Query(default=None),
    _user: AuthenticatedUser = Depends(get_current_user),
    store: DataStore = Depends(get_store),
) -> list[UserResponse]:
    users = await store.list_users(team_id=team_id)
    teams = await store.list_teams()
    team_names = {t["id"]: t["name"] for t in teams}
    return [_to_response(u, team_names) for u in users]


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreateRequest,
    _admin: AuthenticatedUser = Depends(require_admin),
    store: DataStore = Depends(get_store),
) -> UserResponse:
    try:
        user = await store.create_user_and_increment_team(
            name=body.name,
            email=body.email,
            password_hash=hash_password(body.password),
            designation=body.designation,
            role=body.role,
            team_id=body.team_id,
        )
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except DuplicateEntityError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    team = await store.get_team(user["team_id"])
    return _to_response(user, {user["team_id"]: team["name"]} if team else {})


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    body: UserUpdateRequest,
    _admin: AuthenticatedUser = Depends(require_admin),
    store: DataStore = Depends(get_store),
) -> UserResponse:
    try:
        user = await store.update_user_and_rebalance_teams(
            user_id,
            name=body.name,
            designation=body.designation,
            role=body.role,
            team_id=body.team_id,
        )
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    # Instant kill-switch: revoke active Observer & Workspace sessions if role changes.
    if body.role is not None:
        await store.bump_user_token_version(user_id)
        if body.role != "admin":
            await store.revoke_observer_sessions_for_admin(user_id)
    team = await store.get_team(user["team_id"])
    return _to_response(user, {user["team_id"]: team["name"]} if team else {})


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: str,
    admin: AuthenticatedUser = Depends(require_admin),
    store: DataStore = Depends(get_store),
) -> None:
    if user_id == admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admins cannot delete their own active account.",
        )
    deleted = await store.delete_user_and_decrement_team(user_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    await store.revoke_observer_sessions_for_admin(user_id)
