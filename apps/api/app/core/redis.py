from redis.asyncio import Redis
from app.core.config import settings


def get_redis() -> Redis:
    return Redis.from_url(settings.redis_url, decode_responses=True)


redis_client = get_redis()
