from fastapi import APIRouter, Depends, HTTPException, status

from src.application.use_cases import AuthUseCase, ConflictError, UnauthorizedError
from src.presentation.dependencies import get_auth_use_case, rate_limit
from src.presentation.schemas import (
    LoginSchema,
    RefreshTokenSchema,
    RegisterSchema,
    TokenResponseSchema,
)

router = APIRouter(prefix="/api/v1/auth", tags=["Auth"])


@router.post("/register", response_model=TokenResponseSchema, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterSchema, use_case: AuthUseCase = Depends(get_auth_use_case)):
    try:
        access, refresh = await use_case.register(body.username, body.email, body.password)
    except ConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return TokenResponseSchema(access_token=access, refresh_token=refresh)


@router.post(
    "/login",
    response_model=TokenResponseSchema,
    dependencies=[Depends(rate_limit(max_requests=10, window_seconds=60))],
)
async def login(body: LoginSchema, use_case: AuthUseCase = Depends(get_auth_use_case)):
    try:
        access, refresh = await use_case.login(body.email, body.password)
    except UnauthorizedError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return TokenResponseSchema(access_token=access, refresh_token=refresh)


@router.post("/refresh", response_model=TokenResponseSchema)
async def refresh_tokens(
    body: RefreshTokenSchema, use_case: AuthUseCase = Depends(get_auth_use_case)
):
    try:
        access, refresh = use_case.refresh(body.refresh_token)
    except UnauthorizedError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    return TokenResponseSchema(access_token=access, refresh_token=refresh)
