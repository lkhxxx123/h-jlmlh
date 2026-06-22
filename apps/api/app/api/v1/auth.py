# app/api/v1/auth.py
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.config import settings
from app.core.db import get_session
from app.core.security import create_access_token, create_refresh_token, decode_token
from app.schemas.auth import (
    LoginRequest, RefreshRequest, RegisterRequest, TokenPair, UserOut,
)
from app.services.user_service import UserService, AuthError, EmailTakenError
from jwt import InvalidTokenError

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenPair, status_code=201)
async def register(body: RegisterRequest, session: AsyncSession = Depends(get_session)):
    try:
        user = await UserService(session).register(
            email=body.email, password=body.password, display_name=body.display_name
        )
    except EmailTakenError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered") from e
    return _issue_tokens(user)


@router.post("/login", response_model=TokenPair)
async def login(body: LoginRequest, session: AsyncSession = Depends(get_session)):
    try:
        user = await UserService(session).authenticate(email=body.email, password=body.password)
    except AuthError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid credentials") from e
    return _issue_tokens(user)


@router.post("/refresh", response_model=TokenPair)
async def refresh(body: RefreshRequest, session: AsyncSession = Depends(get_session)):
    try:
        payload = decode_token(body.refresh_token)
    except InvalidTokenError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid refresh token") from e
    if payload.get("type") != "refresh":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not a refresh token")
    try:
        user = await UserService(session).get_by_id(payload["sub"])
    except Exception as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user gone") from e
    return _issue_tokens(user)


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser):
    return UserOut(
        id=str(user.id),
        email=user.email,
        display_name=user.display_name,
        default_model=user.default_model,
        is_admin=user.is_admin,
        created_at=user.created_at,
    )


def _issue_tokens(user) -> TokenPair:
    claims = {"sub": str(user.id)}
    access = create_access_token(claims)
    refresh_t = create_refresh_token(claims)
    return TokenPair(
        access_token=access,
        refresh_token=refresh_t,
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserOut(
            id=str(user.id),
            email=user.email,
            display_name=user.display_name,
            default_model=user.default_model,
            is_admin=user.is_admin,
            created_at=user.created_at,
        ),
    )
