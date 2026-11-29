import asyncio
import logging

import psycopg

from journey_api.db import Pool

TIMEOUT_SECONDS = 2

logger = logging.getLogger(__name__)

# asyncio keeps only weak references to tasks
_running: set[asyncio.Task[bool]] = set()


async def database_is_healthy(pool: Pool) -> bool:
    task = asyncio.create_task(_check(pool))
    _running.add(task)
    task.add_done_callback(_running.discard)

    # Not asyncio.timeout: it waits for the cancelled query to end, and psycopg can
    # spend 10 seconds on that when the server does not answer
    done, _ = await asyncio.wait({task}, timeout=TIMEOUT_SECONDS)
    if not done:
        task.cancel()
        logger.warning("Health check failed: no answer in %s s", TIMEOUT_SECONDS)
        return False
    return task.result()


async def _check(pool: Pool) -> bool:
    try:
        async with pool.connection() as conn:
            cursor = await conn.execute("SELECT app.health_check()")
            return await cursor.fetchone() == (True,)
    except psycopg.Error as error:
        # The reason stays in the log; the public response does not reveal it
        logger.warning("Health check failed: %r", error)
        return False
