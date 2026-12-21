"""Rate limits, kept in Redis so that all servers share them."""

import time
from collections.abc import Callable

from redis.asyncio import Redis
from redis.exceptions import RedisError

from tillkeeper.contracts import ErrorCode, TillkeeperError

LOGINS_PER_MINUTE = 5


class RateLimits:
    """Count requests in short, fixed slices of time."""

    def __init__(
        self,
        redis: Redis,
        checks_per_second: int,
        *,
        prefix: str = "tillkeeper",
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._redis = redis
        self._checks_per_second = checks_per_second
        self._prefix = prefix
        self._clock = clock

    async def _count(self, name: str, seconds: int) -> int:
        slot = f"{self._prefix}:rate:{name}:{int(self._clock()) // seconds}"
        async with self._redis.pipeline(transaction=False) as pipe:
            pipe.incr(slot)
            pipe.expire(slot, seconds * 2)
            count, _ = await pipe.execute()
        return int(count)

    async def for_agent(self, key_id: str) -> None:
        """Limit one agent key. If Redis is down, carry on: the budgets still hold."""
        try:
            count = await self._count(f"key:{key_id}", 1)
        except RedisError:
            return
        if count > self._checks_per_second:
            raise TillkeeperError(ErrorCode.TOO_MANY_REQUESTS)

    async def for_login(self, owner: str, name: str) -> None:
        """Limit password guesses. If Redis is down, refuse, so nobody can guess freely."""
        try:
            count = await self._count(f"login:{owner}:{name}", 60)
        except RedisError as error:
            raise TillkeeperError(ErrorCode.UNAVAILABLE) from error
        if count > LOGINS_PER_MINUTE:
            raise TillkeeperError(ErrorCode.TOO_MANY_REQUESTS)
