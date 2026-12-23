"""Rate limits, kept in Redis so that all servers share them."""

import time
from collections.abc import Callable
from contextlib import suppress

from redis.asyncio import Redis
from redis.exceptions import RedisError

from tillkeeper.contracts import ErrorCode, TillkeeperError

LOGINS_PER_MINUTE = 5
"""For one person."""
ALL_LOGINS_PER_MINUTE = 120
"""For everybody together. A password takes about 0.1 seconds of a processor core to check."""
PERSON_PER_MINUTE = 600
"""For one person. The page with held payments asks about 40 times a minute."""
POLICIES_PER_HOUR = 60
"""For one owner. We keep every version of a policy, so without a limit they could fill the disk."""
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
        await self._if_we_can_count(f"key:{key_id}", 1, self._checks_per_second)

    async def for_person(self, owner: str, name: str) -> None:
        """Limit one person. If Redis is down, carry on: they may need to stop something."""
        await self._if_we_can_count(f"person:{owner}:{name}", 60, PERSON_PER_MINUTE)

    async def for_policy(self, owner: str) -> None:
        """Limit new policies. If Redis is down, carry on: a lower limit may be urgent."""
        await self._if_we_can_count(f"policy:{owner}", 3600, POLICIES_PER_HOUR)

    async def _if_we_can_count(self, name: str, seconds: int, most: int) -> None:
        with suppress(RedisError):
            if await self._count(name, seconds) > most:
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
