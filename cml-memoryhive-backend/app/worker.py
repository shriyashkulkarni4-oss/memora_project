"""Long-running content processing worker entry point."""

import asyncio
import logging
import signal
import time

from redis.asyncio import Redis

from app.ai.audit import AIRunRecorder
from app.ai.budgets import DatabaseBudgetGuard
from app.config import get_settings
from app.database import async_session_maker
from app.observability import start_component_metrics
from app.services.processing import ContentProcessor
from app.services.processing_worker import ProcessingWorker
from app.services.storage import get_storage_service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def run() -> None:
    settings = get_settings()
    start_component_metrics(settings.worker_metrics_port, "database_worker")
    worker = ProcessingWorker(
        async_session_maker,
        ContentProcessor(
            get_storage_service(),
            settings,
            budget_guard=DatabaseBudgetGuard(async_session_maker, settings),
            run_recorder=AIRunRecorder(async_session_maker),
        ),
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for event in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(event, stop.set)
        except NotImplementedError:
            signal.signal(event, lambda _sig, _frame: stop.set())
    logger.info("Memoryhive processing worker started")
    redis_client = Redis.from_url(settings.redis_url) if settings.redis_url else None
    try:
        while not stop.is_set():
            if redis_client is not None:
                try:
                    await redis_client.set(
                        "memoryhive:worker:heartbeat:database_worker",
                        str(time.time()),
                        ex=120,
                    )
                except Exception:
                    pass
            if not await worker.run_once():
                try:
                    await asyncio.wait_for(stop.wait(), settings.processing_poll_seconds)
                except TimeoutError:
                    pass
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        if redis_client is not None:
            try:
                await redis_client.aclose()
            except Exception:
                pass
        logger.info("Memoryhive processing worker stopped")


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
