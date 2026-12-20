from collections.abc import AsyncGenerator
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from src.application.use_cases import AuthUseCase, GameUseCase, ReviewUseCase
from src.infrastructure.cache.redis_cache import RedisGameCache, RedisRateLimiter
from src.infrastructure.db.repositories import GameRepository, ReviewRepository, UserRepository
from src.infrastructure.db.session import async_session_factory
from src.infrastructure.moderation.text_filter import SimpleTextModerationFilter
from src.infrastructure.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)

bearer_scheme = HTTPBearer()


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_factory() as session:
        yield session


def get_cache(request: Request) -> RedisGameCache:
    return RedisGameCache(request.app.state.redis)


def get_auth_use_case(session: AsyncSession = Depends(get_db_session)) -> AuthUseCase:
    return AuthUseCase(
        user_repo=UserRepository(session),
        hash_password_fn=hash_password,
        verify_password_fn=verify_password,
        create_access_fn=create_access_token,
        create_refresh_fn=create_refresh_token,
        decode_refresh_fn=lambda token: decode_token(token, expected_type="refresh"),
    )


def get_game_use_case(
    session: AsyncSession = Depends(get_db_session),
    cache: RedisGameCache = Depends(get_cache),
) -> GameUseCase:
    return GameUseCase(GameRepository(session), cache)


def get_review_use_case(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    cache: RedisGameCache = Depends(get_cache),
) -> ReviewUseCase:
    review_repo = ReviewRepository(session)
    return ReviewUseCase(
        game_repo=GameRepository(session),
        review_repo=review_repo,
        moderation=SimpleTextModerationFilter(review_repo),
        cache=cache,
        event_bus=request.app.state.event_bus,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> tuple[UUID, str]:
    try:
        payload = decode_token(credentials.credentials, expected_type="access")
        return UUID(payload["sub"]), str(payload["role"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недействительный токен авторизации",
        ) from exc


def get_current_user_id(current: tuple[UUID, str] = Depends(get_current_user)) -> UUID:
    return current[0]


def _extract_optional_user_id(request: Request) -> str:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return "anon"
    token = auth_header[7:].strip()
    try:
        payload = decode_token(token, expected_type="access")
        return str(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return "anon"


def rate_limit(max_requests: int, window_seconds: int):
    async def _limiter(request: Request) -> None:
        limiter = RedisRateLimiter(request.app.state.redis)
        client_ip = request.client.host if request.client else "unknown"
        user_key = _extract_optional_user_id(request)
        if not await limiter.is_allowed(
            f"rl:ip:{request.url.path}:{client_ip}", max_requests, window_seconds
        ):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Превышен лимит запросов по IP, попробуйте позже",
            )
        if user_key != "anon" and not await limiter.is_allowed(
            f"rl:user:{request.url.path}:{user_key}", max_requests, window_seconds
        ):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Превышен лимит запросов для учётной записи, попробуйте позже",
            )

    return _limiter
