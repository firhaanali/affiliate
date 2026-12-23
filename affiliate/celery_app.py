from __future__ import annotations

from celery import Celery, Task
from celery.schedules import crontab

from config.logging_config import get_logger
from config.settings import settings
from db.session import get_session
from db.states import log_event
from affiliate import engine

log = get_logger(__name__)

celery_app = Celery("affiliate", broker=settings.redis_url, backend=settings.redis_url)

AUTO_PUBLISH_TASKS = {
    "schedule-approved": {"task": "affiliate.schedule_approved", "schedule": 60.0},
    "publish-due": {"task": "affiliate.publish_due", "schedule": 60.0},
    "refresh-instagram-token": {"task": "affiliate.refresh_instagram_token", "schedule": 86400.0},
}


def beat_schedule(auto_publish: bool) -> dict:
    schedule = {
        "sweep-stuck": {"task": "affiliate.sweep_stuck", "schedule": 600.0},
        "scan-drive": {"task": "affiliate.scan_drive", "schedule": 900.0},
        "send-approvals": {"task": "affiliate.send_approvals", "schedule": 60.0},
        "archive-drive": {"task": "affiliate.archive_drive", "schedule": 300.0},
        "send-alerts": {"task": "affiliate.send_alerts", "schedule": 60.0},
        "export-packs": {"task": "affiliate.export_packs", "schedule": 300.0},
        "weekly-report": {"task": "affiliate.weekly_report", "schedule": crontab(hour=8, minute=0, day_of_week="mon")},
        "clean-media": {"task": "affiliate.clean_media", "schedule": crontab(hour=4, minute=0)},
        "heartbeat": {"task": "affiliate.heartbeat", "schedule": 300.0},
    }
    if settings.catalog_api_url.strip():
        schedule["sync-catalog"] = {"task": "affiliate.sync_catalog", "schedule": crontab(hour=5, minute=30)}
        if settings.sales_api_user.strip() and settings.sales_api_password:
            schedule["sync-sales"] = {"task": "affiliate.sync_sales", "schedule": crontab(hour=5, minute=45)}
        if settings.smtp_host.strip() and settings.email_to.strip():
            schedule["daily-digest"] = {"task": "affiliate.send_daily_digest", "schedule": crontab(hour=7, minute=0)}
        if settings.telegram_bot_token:
            schedule["daily-picks"] = {"task": "affiliate.send_daily_picks", "schedule": crontab(hour=7, minute=0)}
    return {**schedule, **AUTO_PUBLISH_TASKS} if auto_publish else schedule


celery_app.conf.update(
    task_default_queue="light",
    task_routes={"affiliate.run_step": {"queue": "heavy"}},
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone=settings.timezone,
    task_track_started=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=60 * 30,
    task_soft_time_limit=60 * 25,
    worker_max_tasks_per_child=20,
    beat_schedule=beat_schedule(settings.auto_publish),
)


class StepTask(Task):
    def on_retry(self, exc, task_id, args, kwargs, einfo):
        video_id, step_name = args
        with get_session() as session:
            log_event(session, video_id, step_name, "retry", f"{type(exc).__name__}: {exc}"[:2000])

    def on_failure(self, exc, task_id, args, kwargs, einfo):
        video_id, step_name = args
        engine.fail_step(video_id, step_name, exc)


@celery_app.task(
    base=StepTask,
    name="affiliate.run_step",
    autoretry_for=(Exception,),
    dont_autoretry_for=(engine.PermanentError,),
    retry_backoff=30,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=3,
)
def run_step(video_id: int, step_name: str) -> str:
    return engine.execute_step(video_id, step_name)


@celery_app.task(name="affiliate.sweep_stuck")
def sweep_stuck() -> int:
    return engine.sweep_stuck()


@celery_app.task(name="affiliate.scan_drive")
def scan_drive() -> int:
    from affiliate import health
    from affiliate.ingest.scan import scan_folder

    if not settings.drive_final_folder_id:
        return 0
    try:
        new = scan_folder()
    except Exception as exc:
        health.record_drive_scan(error=str(exc) or type(exc).__name__)
        raise
    health.record_drive_scan(new=new)
    return new


@celery_app.task(name="affiliate.send_approvals")
def send_approvals() -> int:
    from affiliate.approval.notify import send_pending_approvals

    return send_pending_approvals()


@celery_app.task(name="affiliate.schedule_approved")
def schedule_approved() -> int:
    from affiliate.publish.schedule import schedule_approved as run

    return run()


@celery_app.task(name="affiliate.publish_due")
def publish_due() -> int:
    from affiliate.publish.runner import publish_due as run

    return run()


@celery_app.task(name="affiliate.refresh_instagram_token")
def refresh_instagram_token() -> bool:
    from db.models import Platform
    from affiliate.alerts import notify_approvers
    from affiliate.publish import PublishError
    from affiliate.publish.instagram import refresh_token_if_needed
    from affiliate.security.tokens import load_account

    try:
        load_account(Platform.instagram)
    except LookupError:
        return False

    try:
        return refresh_token_if_needed()
    except PublishError as exc:
        log.error("instagram token refresh failed: %s", exc)
        notify_approvers(f"⚠️ Refresh token Instagram gagal: {exc}. Jalankan ulang scripts.instagram_connect sebelum token kedaluwarsa.")
        return False


@celery_app.task(name="affiliate.archive_drive")
def archive_drive() -> int:
    from affiliate.ingest.archive import archive_finished

    return archive_finished()


@celery_app.task(name="affiliate.send_alerts")
def send_alerts() -> int:
    from affiliate.alerts import send_failure_alerts

    return send_failure_alerts()


@celery_app.task(name="affiliate.export_packs")
def export_packs() -> int:
    from affiliate.publish.packs import export_packs as run

    return run()


@celery_app.task(name="affiliate.sync_catalog", autoretry_for=(Exception,), retry_backoff=60, max_retries=3)
def sync_catalog() -> dict:
    from affiliate.products.dbusana import sync_catalog as run

    return run()


@celery_app.task(name="affiliate.sync_sales", autoretry_for=(Exception,), retry_backoff=60, max_retries=3)
def sync_sales() -> int:
    from affiliate.products.sales import sync_sales as run

    return run()


@celery_app.task(name="affiliate.send_daily_picks")
def send_daily_picks() -> int:
    from affiliate.alerts import notify_approvers
    from affiliate.products.recommend import daily_picks, picks_message

    with get_session() as session:
        picks = daily_picks(session)
        text = picks_message(picks)
    if text:
        notify_approvers(text)
    return len(picks)


@celery_app.task(name="affiliate.send_daily_digest")
def send_daily_digest() -> bool:
    from affiliate.report import send_daily_digest as run

    return run()


@celery_app.task(name="affiliate.clean_media")
def clean_media() -> int:
    from affiliate.cleanup import clean_old_media

    return clean_old_media()


@celery_app.task(name="affiliate.heartbeat")
def heartbeat() -> None:
    from affiliate.health import record_heartbeat

    record_heartbeat()


@celery_app.task(name="affiliate.weekly_report")
def weekly_report() -> dict:
    from affiliate.report import send_weekly_report

    return send_weekly_report()


import affiliate.handlers  # noqa: E402,F401
