from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from src.application.use_cases import ForbiddenError, NotFoundError, ReviewUseCase
from src.presentation.dependencies import get_current_user, get_review_use_case
from src.presentation.schemas import ModerationPatchSchema, ReviewResponseSchema

router = APIRouter(prefix="/api/v1/moderation", tags=["Moderation"])


@router.patch("/reviews/{review_id}", response_model=ReviewResponseSchema)
async def moderate_review(
    review_id: UUID,
    body: ModerationPatchSchema,
    current: tuple[UUID, str] = Depends(get_current_user),
    use_case: ReviewUseCase = Depends(get_review_use_case),
):
    moderator_id, role = current
    try:
        return await use_case.moderate_review(
            review_id=review_id,
            status=body.status,
            is_anomalous=body.is_anomalous,
            reason=body.reason,
            moderator_id=moderator_id,
            moderator_role=role,
        )
    except ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
