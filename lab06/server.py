import asyncio
import json
import os
import time
from collections import Counter

import asyncpg
from aiohttp import web
from redis.asyncio import Redis
from redis.exceptions import RedisError
import prometheus_client as pm
from cache import ReadThrough, Flights, expiry_ms

RUN = os.environ["RUN_ID"]
MODE = os.environ["MODE"]
TTL = float(os.environ["TTL"])
JITTER = float(os.environ["JITTER"])
SINGLE = os.environ["SINGLE_FLIGHT"] == "1"
DELAY = float(os.environ["DB_DELAY_MS"]) / 1000
if MODE not in ("aside", "through") or TTL <= 0 or not 0 <= JITTER < 1 or DELAY < 0:
    raise ValueError("Invalid catalog settings")

buckets = (.0005,.001,.002,.003,.005,.01,.02,.04,.06,.08,.1,.11,.125,.15,.2,.3,.5,1,2,5)
requests = pm.Counter("catalog_requests", "Completed product requests", ["status"])
events = pm.Counter("catalog_events", "Catalog activity", ["kind"])
times = pm.Histogram("catalog_duration_seconds", "Wall time per operation", ["op"], buckets=buckets)
inflight = pm.Gauge("catalog_db_inflight", "Concurrent product queries")
ttl_hist = pm.Histogram("catalog_ttl_seconds", "TTL on fills", buckets=(1,2,3,3.5,4,4.5,5,5.5,6,6.5,7,10,30,60,120,160))
counts = Counter()
started = None
flights = Flights()
for kind in ("hit","miss","db","joined","redis_error","read","write","db_error"):
    events.labels(kind)
for code in ("200","404","503"):
    requests.labels(code)


def note(kind):
    counts[kind] += 1
    events.labels(kind).inc()


async def redis_call(op, fn):
    with times.labels(op).time():
        try:
            result = await fn()
            note(op)
            return result
        except (RedisError, OSError, asyncio.TimeoutError):
            note("redis_error")
            return None


async def lookup(key):
    value = await redis_call("read", lambda: cache.get(f"{RUN}:{key}"))
    note("miss" if value is None else "hit")
    return value


async def load(key):
    note("db")
    with times.labels("load").time(), inflight.track_inprogress():
        try:
            async with asyncio.timeout(3):
                row = await pool.fetchrow(
                    "SELECT id, name, cents, pg_sleep($2::float8) AS delay FROM products WHERE id=$1",
                    key, DELAY)
        except (asyncpg.PostgresError, asyncpg.InterfaceError, OSError, asyncio.TimeoutError):
            note("db_error")
            raise web.HTTPServiceUnavailable(text="Database unavailable")
    if row is None:
        raise web.HTTPNotFound()
    value = json.dumps(dict(id=key, name=row["name"], cents=row["cents"]))
    ttl = expiry_ms(TTL, JITTER)
    if await redis_call("write", lambda: cache.set(f"{RUN}:{key}", value, px=ttl)):
        ttl_hist.observe(ttl / 1000)
    return value


async def fill(key):
    if not SINGLE:
        return await load(key)
    return await flights.run(key, lambda: load(key), lambda: note("joined"))


through = ReadThrough(lookup, fill)


async def product(request):
    global started
    if started is None:
        started = time.time()
    status = 503
    with times.labels("endpoint").time():
        try:
            key = int(request.match_info["id"])
            if not 1 <= key <= 100000:
                raise web.HTTPNotFound()
            if MODE == "through":
                value = await through.get(key)
            else:
                value = await lookup(key)
                if value is None:
                    value = await fill(key)
            status = 200
            return web.Response(text=value, content_type="application/json")
        except web.HTTPException as exc:
            status = exc.status
            raise
        finally:
            counts[str(status)] += 1
            requests.labels(str(status)).inc()


async def stats(request):
    return web.json_response(dict(run=RUN, mode=MODE, ttl=TTL, jitter=JITTER, single_flight=SINGLE,
        delay_ms=round(DELAY*1000), first_request=started, now=time.time(), counts=dict(counts),
        hit_fraction=counts["hit"]/max(1,counts["hit"]+counts["miss"])))


async def metrics(request):
    return web.Response(body=pm.generate_latest(), headers={"Content-Type": pm.CONTENT_TYPE_LATEST})


async def prepare_products(db):
    # Setup can take much longer than a single product read on Docker Desktop.
    print("Startup: creating the products table", flush=True)
    await db.execute("""CREATE TABLE IF NOT EXISTS products (
        id int PRIMARY KEY, name text NOT NULL, cents int NOT NULL)""", timeout=30)
    count_sql = "SELECT count(*) FROM products WHERE id BETWEEN 1 AND 100000"
    print("Startup: checking the product ID range", flush=True)
    count = await db.fetchval(count_sql, timeout=30)
    if count < 100000:
        print(f"Startup: adding {100000-count} missing products", flush=True)
        await db.execute("""INSERT INTO products (id, name, cents)
            SELECT n, 'Product ' || n, 100 + (n % 5000) FROM generate_series(1,100000) n
            ON CONFLICT (id) DO NOTHING""", timeout=120)
        count = await db.fetchval(count_sql, timeout=30)
    if count != 100000:
        raise RuntimeError(f"Only {count} products in the expected range")
    print(f"Startup: verified {count} products", flush=True)


async def startup(app):
    global pool, cache
    print("Startup: connecting to PostgreSQL", flush=True)
    async with asyncpg.create_pool(os.environ["DSN"], min_size=1, max_size=80,
                                   timeout=30, command_timeout=4) as pool:
        async with pool.acquire() as db:
            await prepare_products(db)
        cache = Redis(host="redis", decode_responses=True, socket_timeout=.25,
                      socket_connect_timeout=.15, max_connections=256)
        try:
            print("Startup: opening the catalog HTTP service", flush=True)
            yield
        finally:
            await cache.aclose()


if __name__ == "__main__":
    app = web.Application()
    app.cleanup_ctx.append(startup)
    app.router.add_get(r"/products/{id:\d{1,9}}", product)
    app.router.add_get("/metrics", metrics)
    app.router.add_get("/stats", stats)
    web.run_app(app, port=8000, access_log=None)
