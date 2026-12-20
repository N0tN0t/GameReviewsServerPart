import asyncio
from collections.abc import Callable
from typing import Any
from uuid import UUID

from src.application.ports import (
    CachePort,
    EventBusPort,
    GameEntity,
    GameRepositoryPort,
    ModerationFilterPort,
    ReviewEntity,
    ReviewRepositoryPort,
    UserRepositoryPort,
)
from src.domain.services import calculate_bayesian_rating, detect_review_bombing


class NotFoundError(Exception):
    pass


class ForbiddenError(Exception):
    pass


class ConflictError(Exception):
    pass


class UnauthorizedError(Exception):
    pass


class BadRequestError(Exception):
    pass


def _serialize_game(game: GameEntity) -> dict[str, Any]:
    return {
        "id": str(game.id),
        "slug": game.slug,
        "title": game.title,
        "description": game.description,
        "developer": game.developer,
        "release_date": game.release_date.isoformat() if game.release_date else None,
        "genres": game.genres,
        "platforms": game.platforms,
        "raw_avg_rating": float(game.raw_avg_rating),
        "bayesian_rating": float(game.bayesian_rating),
        "reviews_count": game.reviews_count,
        "under_review_bombing": game.under_review_bombing,
    }


def _serialize_review(review: ReviewEntity) -> dict[str, Any]:
    return {
        "id": str(review.id),
        "game_id": str(review.game_id),
        "user_id": str(review.user_id),
        "rating": review.rating,
        "body": review.body,
        "status": review.status,
        "is_anomalous": review.is_anomalous,
        "helpful_count": review.helpful_count,
        "created_at": review.created_at.isoformat(),
    }


class AuthUseCase:
    def __init__(
        self,
        user_repo: UserRepositoryPort,
        hash_password_fn: Callable[[str], str],
        verify_password_fn: Callable[[str, str], bool],
        create_access_fn: Callable[[UUID, str], str],
        create_refresh_fn: Callable[[UUID, str], str],
        decode_refresh_fn: Callable[[str], dict[str, Any]],
    ) -> None:
        self._users = user_repo
        self._hash_password = hash_password_fn
        self._verify_password = verify_password_fn
        self._create_access = create_access_fn
        self._create_refresh = create_refresh_fn
        self._decode_refresh = decode_refresh_fn

    def _issue_pair(self, user_id: UUID, role: str) -> tuple[str, str]:
        return self._create_access(user_id, role), self._create_refresh(user_id, role)

    async def register(self, username: str, email: str, password: str) -> tuple[str, str]:
        if await self._users.get_by_email(email) or await self._users.get_by_username(username):
            raise ConflictError("Пользователь с таким email или логином уже есть")
        user = await self._users.create(
            username=username,
            email=email,
            password_hash=self._hash_password(password),
        )
        return self._issue_pair(user.id, user.role)

    async def login(self, email: str, password: str) -> tuple[str, str]:
        user = await self._users.get_by_email(email)
        if user is None or not self._verify_password(password, user.password_hash):
            raise UnauthorizedError("Неверный email или пароль")
        return self._issue_pair(user.id, user.role)

    def refresh(self, refresh_token: str) -> tuple[str, str]:
        try:
            payload = self._decode_refresh(refresh_token)
            user_id = UUID(payload["sub"])
            role = str(payload["role"])
        except Exception as exc:
            raise UnauthorizedError("Недействительный refresh-токен") from exc
        return self._issue_pair(user_id, role)


class GameUseCase:
    def __init__(self, game_repo: GameRepositoryPort, cache: CachePort) -> None:
        self._games = game_repo
        self._cache = cache

    async def list_games(
        self,
        query: str | None = None,
        genre: str | None = None,
        platform: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        games = await self._games.list_games(
            query=query, genre=genre, platform=platform, limit=limit, offset=offset
        )
        return [_serialize_game(g) for g in games]

    async def get_game_card(self, game_id: UUID) -> dict[str, Any]:
        cached = await self._cache.get_game_card(game_id)
        if cached is not None:
            return cached

        if not await self._cache.acquire_stampede_lock(game_id):
            await asyncio.sleep(0.05)
            cached_retry = await self._cache.get_game_card(game_id)
            if cached_retry is not None:
                return cached_retry

        game = await self._games.get_by_id(game_id)
        if game is None:
            raise NotFoundError("Игра не найдена")

        payload = _serialize_game(game)
        await self._cache.set_game_card(game_id, payload)
        return payload

    async def create_game(self, actor_role: str, **kwargs: Any) -> dict[str, Any]:
        if actor_role != "admin":
            raise ForbiddenError("Требуются права администратора")
        game = await self._games.create(**kwargs)
        return _serialize_game(game)

    async def update_game(self, game_id: UUID, actor_role: str, **fields: Any) -> dict[str, Any]:
        if actor_role != "admin":
            raise ForbiddenError("Требуются права администратора")
        game = await self._games.get_by_id(game_id)
        if game is None:
            raise NotFoundError("Игра не найдена")
        updated = await self._games.update_metadata(game, **fields)
        await self._cache.invalidate_game(game_id)
        return _serialize_game(updated)


class ReviewUseCase:
    def __init__(
        self,
        game_repo: GameRepositoryPort,
        review_repo: ReviewRepositoryPort,
        moderation: ModerationFilterPort,
        cache: CachePort,
        event_bus: EventBusPort,
    ) -> None:
        self._games = game_repo
        self._reviews = review_repo
        self._moderation = moderation
        self._cache = cache
        self._event_bus = event_bus

    async def list_game_reviews(
        self, game_id: UUID, limit: int = 20, offset: int = 0
    ) -> list[dict[str, Any]]:
        is_first_page = offset == 0 and limit == 20
        if is_first_page:
            cached = await self._cache.get_reviews_first_page(game_id)
            if cached is not None:
                return cached

        game = await self._games.get_by_id(game_id)
        if game is None:
            raise NotFoundError("Игра не найдена")

        reviews = await self._reviews.list_by_game(game_id, limit=limit, offset=offset)
        payload = [_serialize_review(r) for r in reviews]
        if is_first_page:
            await self._cache.set_reviews_first_page(game_id, payload)
        return payload

    async def publish_or_update(
        self,
        user_id: UUID,
        game_id: UUID,
        rating: int,
        text: str,
    ) -> tuple[dict[str, Any], bool]:
        game = await self._games.get_by_id(game_id)
        if game is None:
            raise NotFoundError("Игра не найдена")

        existing = await self._reviews.get_by_user_and_game(user_id, game_id)
        previous_status = existing.status if existing is not None else None
        exclude_id = existing.id if existing is not None else None

        is_ok, rule_name, content_hash = await self._moderation.check_text(
            user_id, text, exclude_review_id=exclude_id
        )
        status = "approved" if is_ok else "rejected"
        cleaned_text = " ".join(text.split())

        review, is_created = await self._reviews.upsert_review(
            user_id=user_id,
            game_id=game_id,
            rating=rating,
            body=cleaned_text,
            content_hash=content_hash,
            status=status,
            triggered_rule=rule_name,
        )

        if status == "approved" or previous_status == "approved":
            await self._cache.invalidate_reviews(game_id)
            await self._event_bus.publish_review_changed(game_id)

        return _serialize_review(review), is_created

    async def delete_review(self, review_id: UUID, actor_id: UUID, actor_role: str) -> None:
        review = await self._reviews.get_by_id(review_id)
        if review is None:
            raise NotFoundError("Отзыв не найден")

        if review.user_id != actor_id and actor_role not in ("moderator", "admin"):
            raise ForbiddenError("Недостаточно прав для удаления чужого отзыва")

        game_id = review.game_id
        await self._reviews.delete(review)
        await self._cache.invalidate_reviews(game_id)
        await self._event_bus.publish_review_changed(game_id)

    async def vote_review(self, review_id: UUID, user_id: UUID, is_helpful: bool) -> None:
        review = await self._reviews.get_by_id(review_id)
        if review is None:
            raise NotFoundError("Отзыв не найден")
        if review.user_id == user_id:
            raise BadRequestError("Нельзя голосовать за собственный отзыв")
        await self._reviews.add_vote(user_id=user_id, review_id=review_id, is_helpful=is_helpful)
        await self._cache.invalidate_reviews(review.game_id)

    async def moderate_review(
        self,
        review_id: UUID,
        status: str,
        is_anomalous: bool,
        reason: str,
        moderator_id: UUID,
        moderator_role: str,
    ) -> dict[str, Any]:
        if moderator_role not in ("moderator", "admin"):
            raise ForbiddenError("Требуются права модератора")
        review = await self._reviews.get_by_id(review_id)
        if review is None:
            raise NotFoundError("Отзыв не найден")
        updated = await self._reviews.moderate_manual(
            review=review,
            status=status,
            is_anomalous=is_anomalous,
            reason=reason,
            moderator_id=moderator_id,
        )
        await self._cache.invalidate_reviews(updated.game_id)
        await self._event_bus.publish_review_changed(updated.game_id)
        return _serialize_review(updated)


class RatingRecalculationUseCase:
    def __init__(self, game_repo: GameRepositoryPort, review_repo: ReviewRepositoryPort) -> None:
        self._games = game_repo
        self._reviews = review_repo

    async def recalculate_for_game(self, game_id: UUID) -> None:
        game = await self._games.get_by_id(game_id)
        if game is None:
            return

        window_ratings = await self._reviews.get_recent_hour_ratings(game_id)
        baseline_rate = await self._reviews.get_baseline_hourly_rate(game_id)
        historical_ratings = await self._reviews.get_historical_valid_ratings(game_id)

        anomaly = detect_review_bombing(
            window_ratings=window_ratings,
            baseline_hourly_rate=baseline_rate,
            historical_ratings=historical_ratings,
        )
        if anomaly:
            await self._reviews.mark_recent_hour_anomalous(game_id)

        valid_ratings = await self._reviews.get_all_valid_ratings(game_id)
        global_mean = await self._reviews.get_global_catalog_mean()
        agg = calculate_bayesian_rating(valid_ratings=valid_ratings, global_mean=global_mean)

        await self._games.update_rating_metrics(
            game_id=game_id,
            raw_avg=agg.raw_average,
            bayesian_rating=agg.bayesian_rating,
            reviews_count=agg.valid_count,
            under_review_bombing=anomaly,
        )
