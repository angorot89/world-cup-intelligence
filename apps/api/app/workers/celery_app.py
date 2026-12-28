from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "world_cup_intelligence",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.workers.product_tasks"],
)
celery_app.conf.update(
    accept_content=["json"],
    task_serializer="json",
    result_serializer="json",
    enable_utc=True,
    timezone="UTC",
    task_track_started=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_time_limit=settings.celery_task_time_limit_seconds,
    result_expires=3600,
)


@celery_app.task(name="infrastructure.ping")  # type: ignore[untyped-decorator]
def ping() -> dict[str, str]:
    """Infrastructure-only smoke task; no domain result is persisted here."""

    return {"status": "ok"}
