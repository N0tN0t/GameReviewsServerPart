from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from src.application.use_cases import ForbiddenError, NotFoundError
from src.main import app
from src.presentation.dependencies import (
    get_auth_use_case,
    get_current_user,
    get_game_use_case,
    get_review_use_case,
)


class FakePipeline:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    def zremrangebyscore(self, *args):
        return self

    def zadd(self, *args):
        return self

    def zcard(self, *args):
        return self

    def expire(self, *args):
        return self

    async def execute(self):
        return [0, 1, 1, True]


class FakeRedis:
    def pipeline(self, transaction=True):
        return FakePipeline()


def _sample_game(gid):
    return {
        "id": str(gid),
        "slug": "elden-ring",
        "title": "Elden Ring",
        "description": "Action RPG",
        "developer": "FromSoftware",
        "release_date": date(2022, 2, 25).isoformat(),
        "genres": ["RPG"],
        "platforms": ["PC"],
        "raw_avg_rating": 9.4,
        "bayesian_rating": 9.2,
        "reviews_count": 50,
        "under_review_bombing": False,
    }


def _sample_review(rid, uid, gid):
    return {
        "id": str(rid),
        "game_id": str(gid),
        "user_id": str(uid),
        "rating": 9,
        "body": "Отличная боевая система и проработанный мир.",
        "status": "approved",
        "is_anomalous": False,
        "helpful_count": 0,
        "created_at": datetime.now(UTC).isoformat(),
    }


@pytest.mark.asyncio
async def test_api_contracts_tokens_filters_update_and_validation():
    gid = uuid4()
    uid = uuid4()
    rid = uuid4()
    captured = {}

    class FakeAuthUC:
        async def register(self, username, email, password):
            return "access-1", "refresh-1"

        def refresh(self, refresh_token):
            return "access-2", "refresh-2"

    class FakeGameUC:
        async def list_games(self, query=None, genre=None, platform=None, limit=20, offset=0):
            captured["genre"] = genre
            captured["platform"] = platform
            return [_sample_game(gid)]

        async def update_game(self, game_id, actor_role, **fields):
            if actor_role != "admin":
                raise ForbiddenError("Требуются права администратора")
            data = _sample_game(game_id)
            data.update(fields)
            return data

    class FakeReviewUC:
        async def list_game_reviews(self, game_id, limit=20, offset=0):
            raise NotFoundError("Игра не найдена")

        async def publish_or_update(self, user_id, game_id, rating, text):
            return _sample_review(rid, user_id, game_id), True

    app.state.redis = FakeRedis()
    app.dependency_overrides[get_auth_use_case] = lambda: FakeAuthUC()
    app.dependency_overrides[get_game_use_case] = lambda: FakeGameUC()
    app.dependency_overrides[get_review_use_case] = lambda: FakeReviewUC()
    app.dependency_overrides[get_current_user] = lambda: (uid, "admin")

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={"username": "player", "email": "p@test.ru", "password": "secret"},
            )
            assert reg.status_code == 201
            assert "access_token" in reg.json() and "refresh_token" in reg.json()

            ref = await client.post("/api/v1/auth/refresh", json={"refresh_token": "refresh-1"})
            assert ref.status_code == 200 and ref.json()["access_token"] == "access-2"

            lst = await client.get("/api/v1/games?genre=RPG&platform=PC")
            assert lst.status_code == 200
            assert captured["genre"] == "RPG" and captured["platform"] == "PC"

            upd = await client.patch(f"/api/v1/games/{gid}", json={"title": "Elden Ring DLC"})
            assert upd.status_code == 200 and upd.json()["title"] == "Elden Ring DLC"

            miss = await client.get(f"/api/v1/games/{uuid4()}/reviews")
            assert miss.status_code == 404

            bad_len = await client.put(
                f"/api/v1/games/{gid}/reviews",
                json={"rating": 8, "text": "a" + (" " * 30) + "b"},
            )
            assert bad_len.status_code == 422
    finally:
        app.dependency_overrides.clear()
