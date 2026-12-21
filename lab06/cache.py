"""Read-through owns miss handling. Cache-aside leaves it to the caller."""
import asyncio
import random


def expiry_ms(ttl, jitter, draw=random.uniform):
    return max(1, round(1000 * ttl * (1 + draw(-jitter, jitter))))


class Flights:
    """One running loader per key, including when a waiting client disconnects."""
    def __init__(self):
        self.tasks = {}

    async def run(self, key, load, on_join):
        task = self.tasks.get(key)
        if task is None:
            async def owner():
                try:
                    return await load()
                finally:
                    self.tasks.pop(key, None)
            task = asyncio.create_task(owner())
            self.tasks[key] = task
        else:
            on_join()
        return await asyncio.shield(task)


class ReadThrough:
    def __init__(self, lookup, fill):
        self.lookup = lookup
        self.fill = fill

    async def get(self, key):
        data = await self.lookup(key)
        if data is None:
            return await self.fill(key)
        return data
