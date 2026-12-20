from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID


class UserEntity(Protocol):
    id: UUID
    username: str
    email: str
    password_hash: str
    role: str
    is_active: bool


class GameEntity(Protocol):
    id: UUID
    slug: str
    title: str
    description: str
    developer: str
    release_date: date | None
    genres: list[str]
    platforms: list[str]
    raw_avg_rating: float
    bayesian_rating: float
    reviews_count: int
    under_review_bombing: bool


class ReviewEntity(Protocol):
    id: UUID
    user_id: UUID
    game_id: UUID
    rating: int
    body: str
    content_hash: str
    status: str
    is_anomalous: bool
    helpful_count: int
    created_at: datetime


class UserRepositoryPort(Protocol):
    async def get_by_email(self, email: str) -> UserEntity | None: ...
    async def get_by_username(self, username: str) -> UserEntity | None: ...
    async def create(
        self, username: str, email: str, password_hash: str, role: str = "user"
    ) -> UserEntity: ...


class GameRepositoryPort(Protocol):
    async def get_by_id(self, game_id: UUID) -> GameEntity | None: ...
    async def list_games(
        self,
        query: str | None = None,
        genre: str | None = None,
        platform: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[GameEntity]: ...
    async def create(self, **kwargs: Any) -> GameEntity: ...
    async def update_metadata(self, game: GameEntity, **fields: Any) -> GameEntity: ...
    async def update_rating_metrics(
        self,
        game_id: UUID,
        raw_avg: float,
        bayesian_rating: float,
        reviews_count: int,
        under_review_bombing: bool,
    ) -> None: ...


class ReviewRepositoryPort(Protocol):
    async def get_by_id(self, review_id: UUID) -> ReviewEntity | None: ...
    async def get_by_user_and_game(self, user_id: UUID, game_id: UUID) -> ReviewEntity | None: ...
    async def list_by_game(
        self, game_id: UUID, limit: int = 20, offset: int = 0
    ) -> list[ReviewEntity]: ...
    async def has_duplicate_hash_recent(
        self, content_hash: str, exclude_review_id: UUID | None = None
    ) -> bool: ...
    async def upsert_review(
        self,
        user_id: UUID,
        game_id: UUID,
        rating: int,
        body: str,
        content_hash: str,
        status: str,
        triggered_rule: str,
    ) -> tuple[ReviewEntity, bool]: ...
    async def moderate_manual(
        self,
        review: ReviewEntity,
        status: str,
        is_anomalous: bool,
        reason: str,
        moderator_id: UUID,
    ) -> ReviewEntity: ...
    async def delete(self, review: ReviewEntity) -> None: ...
    async def add_vote(self, user_id: UUID, review_id: UUID, is_helpful: bool) -> None: ...
    async def get_recent_hour_ratings(self, game_id: UUID) -> list[int]: ...
    async def get_baseline_hourly_rate(self, game_id: UUID) -> float: ...
    async def get_historical_valid_ratings(self, game_id: UUID) -> list[int]: ...
    async def mark_recent_hour_anomalous(self, game_id: UUID) -> None: ...
    async def get_all_valid_ratings(self, game_id: UUID) -> list[int]: ...
    async def get_global_catalog_mean(self) -> float: ...


class CachePort(Protocol):
    async def get_game_card(self, game_id: UUID) -> dict[str, Any] | None: ...
    async def set_game_card(self, game_id: UUID, payload: dict[str, Any]) -> None: ...
    async def get_reviews_first_page(self, game_id: UUID) -> list[dict[str, Any]] | None: ...
    async def set_reviews_first_page(
        self, game_id: UUID, payload: list[dict[str, Any]]
    ) -> None: ...
    async def acquire_stampede_lock(self, game_id: UUID) -> bool: ...
    async def invalidate_game(self, game_id: UUID) -> None: ...
    async def invalidate_reviews(self, game_id: UUID) -> None: ...


class EventBusPort(Protocol):
    async def publish_review_changed(self, game_id: UUID) -> None: ...


class ModerationFilterPort(Protocol):
    async def check_text(
        self,
        user_id: UUID,
        text: str,
        exclude_review_id: UUID | None = None,
    ) -> tuple[bool, str, str]: ...
