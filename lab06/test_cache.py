import asyncio
import unittest
from cache import Flights, ReadThrough, expiry_ms


class CacheTests(unittest.IsolatedAsyncioTestCase):
    def test_jitter(self):
        self.assertEqual(expiry_ms(120, 0), 120000)
        self.assertEqual(expiry_ms(5, .3, min), 3500)
        self.assertEqual(expiry_ms(5, .3, max), 6500)

    async def test_through(self):
        seen = {}
        async def lookup(k):
            return seen.get(k)
        async def fill(k):
            self.assertNotIn(k, seen)
            seen[k] = 9
            return 9
        cache = ReadThrough(lookup, fill)
        self.assertEqual(await cache.get(1), 9)
        self.assertEqual(await cache.get(1), 9)

    async def test_flights(self):
        calls, joins, flights = [], [], Flights()
        async def load(k):
            calls.append(k)
            await asyncio.sleep(.01)
            return k
        async def get(k):
            return await flights.run(k, lambda: load(k), lambda: joins.append(k))
        result = await asyncio.gather(*[get(k%2) for k in range(50)])
        self.assertEqual(result, [k%2 for k in range(50)])
        self.assertEqual(len(joins),48)
        self.assertEqual(len(calls),2)
        self.assertFalse(flights.tasks)

    async def test_failure_does_not_poison_next_load(self):
        flights = Flights()
        async def fail():
            raise ValueError()
        with self.assertRaises(ValueError):
            await flights.run(1, fail, lambda: None)
        self.assertFalse(flights.tasks)
