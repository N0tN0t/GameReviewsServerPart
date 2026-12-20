from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.application.use_cases import GameUseCase, NotFoundError, ReviewUseCase


class FakeCache:
    def __init__(self) -> None:
        self.cards = {}
        self.reviews = {}
        self.invalidated_cards = []
        self.invalidated_reviews = []

    async def get_game_card(self, game_id):
        return self.cards.get(game_id)

    async def set_game_card(self, game_id, payload):
        self.cards[game_id] = payload

    async def get_reviews_first_page(self, game_id):
        return self.reviews.get(game_id)

    async def set_reviews_first_page(self, game_id, payload):
        self.reviews[game_id] = payload

    async def acquire_stampede_lock(self, game_id):
        return True

    async def invalidate_game(self, game_id):
        self.cards.pop(game_id, None)
        self.reviews.pop(game_id, None)
        self.invalidated_cards.append(game_id)

    async def invalidate_reviews(self, game_id):
        self.reviews.pop(game_id, None)
        self.invalidated_reviews.append(game_id)


class FakeGameRepo:
    def __init__(self, game) -> None:
        self.game = game
        self.calls = 0

    async def get_by_id(self, game_id):
        self.calls += 1
        return self.game if self.game and self.game.id == game_id else None

    async def update_metadata(self, game, **fields):
        for k, v in fields.items():
            setattr(game, k, v)
        return game


class FakeEventBus:
    def __init__(self) -> None:
        self.published = []

    async def publish_review_changed(self, game_id):
        self.published.append(game_id)


def _make_game(gid):
    return SimpleNamespace(
        id=gid,
        slug="witcher-3",
        title="The Witcher 3",
        description="RPG",
        developer="CDPR",
        release_date=date(2015, 5, 19),
        genres=["RPG"],
        platforms=["PC"],
        raw_avg_rating=9.5,
        bayesian_rating=9.4,
        reviews_count=100,
        under_review_bombing=False,
    )


def _make_review(rid, uid, gid, status="approved"):
    return SimpleNamespace(
        id=rid,
        user_id=uid,
        game_id=gid,
        rating=9,
        body="Отличная игра с хорошим сюжетом и геймплеем.",
        content_hash="hash",
        status=status,
        is_anomalous=False,
        helpful_count=0,
        created_at=datetime.now(UTC),
    )


@pytest.mark.asyncio
async def test_game_use_case_uses_cache_aside_and_invalidates_on_update():
    gid = uuid4()
    repo = FakeGameRepo(_make_game(gid))
    cache = FakeCache()
    uc = GameUseCase(repo, cache)

    first = await uc.get_game_card(gid)
    second = await uc.get_game_card(gid)
    assert first["title"] == "The Witcher 3" and second == first and repo.calls == 1

    updated = await uc.update_game(gid, actor_role="admin", title="Witcher 3 GOTY")
    assert updated["title"] == "Witcher 3 GOTY"
    assert gid in cache.invalidated_cards


@pytest.mark.asyncio
async def test_list_reviews_checks_404_and_caches_first_page():
    gid = uuid4()
    uid = uuid4()
    cache = FakeCache()

    class FakeReviewRepo:
        def __init__(self):
            self.list_calls = 0

        async def list_by_game(self, game_id, limit=20, offset=0):
            self.list_calls += 1
            return [_make_review(uuid4(), uid, game_id)]

    rev_repo = FakeReviewRepo()
    uc = ReviewUseCase(FakeGameRepo(_make_game(gid)), rev_repo, None, cache, FakeEventBus())

    with pytest.raises(NotFoundError):
        await uc.list_game_reviews(uuid4())

    first = await uc.list_game_reviews(gid, limit=20, offset=0)
    second = await uc.list_game_reviews(gid, limit=20, offset=0)
    assert len(first) == 1 and second == first and rev_repo.list_calls == 1


@pytest.mark.asyncio
async def test_review_use_case_recalculates_when_approved_becomes_rejected():
    gid = uuid4()
    uid = uuid4()
    rid = uuid4()
    existing = _make_review(rid, uid, gid, status="approved")

    class FakeReviewRepo:
        async def get_by_user_and_game(self, user_id, game_id):
            return existing

        async def upsert_review(self, **kwargs):
            existing.status = kwargs["status"]
            existing.body = kwargs["body"]
            return existing, False

    class FakeModeration:
        def __init__(self, ok: bool) -> None:
            self.ok = ok
            self.seen_exclude = None

        async def check_text(self, user_id, text, exclude_review_id=None):
            self.seen_exclude = exclude_review_id
            return self.ok, "rule", "hash"

    mod = FakeModeration(False)
    bus = FakeEventBus()
    cache = FakeCache()
    uc = ReviewUseCase(FakeGameRepo(_make_game(gid)), FakeReviewRepo(), mod, cache, bus)

    await uc.publish_or_update(uid, gid, 1, "Спам ссылка https://bad.test")
    assert mod.seen_exclude == rid
    assert bus.published == [gid]
    assert gid in cache.invalidated_reviews
