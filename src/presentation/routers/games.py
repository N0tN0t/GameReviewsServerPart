from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.application.use_cases import ForbiddenError, GameUseCase, NotFoundError
from src.presentation.dependencies import get_current_user, get_game_use_case
from src.presentation.schemas import GameCardSchema, GameCreateSchema, GameUpdateSchema

router = APIRouter(prefix="/api/v1/games", tags=["Games"])


@router.get("", response_model=list[GameCardSchema])
async def list_games(
    q: str | None = Query(default=None),
    genre: str | None = Query(default=None),
    platform: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    use_case: GameUseCase = Depends(get_game_use_case),
):
    return await use_case.list_games(
        query=q, genre=genre, platform=platform, limit=limit, offset=offset
    )


@router.get("/{game_id}", response_model=GameCardSchema)
async def get_game(game_id: UUID, use_case: GameUseCase = Depends(get_game_use_case)):
    try:
        return await use_case.get_game_card(game_id)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("", response_model=GameCardSchema, status_code=status.HTTP_201_CREATED)
async def create_game(
    body: GameCreateSchema,
    current: tuple[UUID, str] = Depends(get_current_user),
    use_case: GameUseCase = Depends(get_game_use_case),
):
    _, role = current
    try:
        return await use_case.create_game(actor_role=role, **body.model_dump())
    except ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.patch("/{game_id}", response_model=GameCardSchema)
async def update_game(
    game_id: UUID,
    body: GameUpdateSchema,
    current: tuple[UUID, str] = Depends(get_current_user),
    use_case: GameUseCase = Depends(get_game_use_case),
):
    _, role = current
    fields = body.model_dump(exclude_unset=True)
    try:
        return await use_case.update_game(game_id=game_id, actor_role=role, **fields)
    except ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
