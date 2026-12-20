import asyncio
import json
import logging
from uuid import UUID

import aio_pika
import redis.asyncio as aioredis

from src.application.use_cases import RatingRecalculationUseCase
from src.infrastructure.cache.redis_cache import RedisGameCache
from src.infrastructure.config import settings
from src.infrastructure.db.repositories import GameRepository, ReviewRepository
from src.infrastructure.db.session import async_session_factory
from src.infrastructure.messaging.rabbitmq import (
    MAX_RETRIES,
    RETRY_QUEUE_NAME,
    declare_topology,
)

logger = logging.getLogger(__name__)


async def main() -> None:
    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)
    cache_adapter = RedisGameCache(redis_client)

    connection = await aio_pika.connect_robust(settings.rabbitmq_url)
    channel = await connection.channel()
    await channel.set_qos(prefetch_count=10)
    queue = await declare_topology(channel)

    async def on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
        try:
            payload = json.loads(message.body.decode("utf-8"))
            game_id = UUID(payload["game_id"])
        except (ValueError, KeyError, UnicodeDecodeError):
            logger.exception("Некорректное сообщение отправлено в DLQ")
            await message.reject(requeue=False)
            return

        try:
            async with async_session_factory() as session:
                use_case = RatingRecalculationUseCase(
                    game_repo=GameRepository(session),
                    review_repo=ReviewRepository(session),
                )
                await use_case.recalculate_for_game(game_id)
            await cache_adapter.invalidate_game(game_id)
            await message.ack()
        except Exception:
            retries = int((message.headers or {}).get("x-retry-count", 0))
            if retries < MAX_RETRIES:
                retry_msg = aio_pika.Message(
                    body=message.body,
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                    headers={"x-retry-count": retries + 1},
                )
                await channel.default_exchange.publish(retry_msg, routing_key=RETRY_QUEUE_NAME)
                await message.ack()
                logger.warning("Повтор %s/%s для game_id=%s", retries + 1, MAX_RETRIES, game_id)
            else:
                logger.exception("Лимит повторов исчерпан для game_id=%s, отправка в DLQ", game_id)
                await message.reject(requeue=False)

    await queue.consume(on_message)
    try:
        await asyncio.Future()
    finally:
        await connection.close()
        await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
