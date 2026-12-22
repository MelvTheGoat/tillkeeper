"""Rate limits, kept in Redis so that all servers share them."""

import time
from collections.abc import Callable

from redis.asyncio import Redis
from redis.exceptions import RedisError

from tillkeeper.contracts import ErrorCode, TillkeeperError

LOGINS_PER_MINUTE = 5
"""For one person."""
ALL_LOGINS_PER_MINUTE = 120
"""For everybody together. A password takes about 0.1 seconds of a processor core to check."""
FORECASTS_PER_MINUTE = 10
"""One forecast costs as much computer time as dozens of checks."""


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

    async def for_strangers(self) -> None:
        """Limit all callers without an account together. If Redis is down, refuse them."""
        try:
            count = await self._count("strangers", 1)
        except RedisError as error:
            raise TillkeeperError(ErrorCode.UNAVAILABLE) from error
        if count > self._checks_per_second:
            raise TillkeeperError(ErrorCode.TOO_MANY_REQUESTS)

    async def for_login(self, owner: str, name: str) -> None:
        """Limit password guesses. If Redis is down, refuse, so nobody can guess freely."""
        await self._per_minute(f"login:{owner}:{name}", LOGINS_PER_MINUTE)
        await self._per_minute("logins", ALL_LOGINS_PER_MINUTE)

    async def for_forecast(self, owner: str, agent: str) -> None:
        """Limit forecasts, so that nobody can slow down the checks with them."""
        await self._per_minute(f"forecast:{owner}:{agent}", FORECASTS_PER_MINUTE)

    async def _per_minute(self, name: str, most: int) -> None:
        try:
            count = await self._count(name, 60)
        except RedisError as error:
            raise TillkeeperError(ErrorCode.UNAVAILABLE) from error
        if count > most:
            raise TillkeeperError(ErrorCode.TOO_MANY_REQUESTS)
