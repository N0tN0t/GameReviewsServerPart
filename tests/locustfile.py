import os

from locust import HttpUser, between, task


class GameReviewsUser(HttpUser):
    wait_time = between(0.2, 1.0)
    game_id: str | None = None

    def on_start(self) -> None:
        env_game_id = os.getenv("GAME_ID")
        if env_game_id:
            self.game_id = env_game_id
        else:
            resp = self.client.get("/api/v1/games", name="/api/v1/games (init)")
            if resp.status_code == 200:
                items = resp.json()
                if items:
                    self.game_id = items[0]["id"]
        if self.game_id:
            # Предварительный прогрев кэша Redis перед замерами попаданий
            self.client.get(f"/api/v1/games/{self.game_id}", name="/api/v1/games/{id} (warmup)")

    @task(7)
    def read_cached_game_card(self) -> None:
        if self.game_id:
            self.client.get(f"/api/v1/games/{self.game_id}", name="/api/v1/games/{id}")

    @task(3)
    def read_games_catalog(self) -> None:
        self.client.get("/api/v1/games", name="/api/v1/games")
