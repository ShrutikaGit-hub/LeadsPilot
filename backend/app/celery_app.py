from celery import Celery
from .config import CELERY_BROKER_URL, CELERY_RESULT_BACKEND

celery_app = Celery(
    "leadpilot",
    broker=CELERY_BROKER_URL,
    backend=CELERY_RESULT_BACKEND,
    include=["app.tasks"],
)

celery_app.conf.update(
    task_default_queue="discovery",
    task_routes={
        "app.tasks.run_campaign_task": {"queue": "discovery"},
        "app.tasks.run_direct_campaign_task": {"queue": "discovery"},
        "app.tasks.submit_lead_task": {"queue": "browser"},
        "app.tasks.submit_linkedin_lead_task": {"queue": "browser"},
        "app.tasks.email_linkedin_lead_task": {"queue": "discovery"},
        "app.tasks.run_linkedin_campaign_task": {"queue": "discovery"},
    },
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 7200},
    result_backend_transport_options={"visibility_timeout": 7200},
    visibility_timeout=7200,
    result_expires=3600,
    task_soft_time_limit=3600,
    task_time_limit=3900,
)
