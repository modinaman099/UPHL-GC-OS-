"""Runs registered background jobs when they are due. Called by `manage.py run_worker`."""
import logging

from django.utils import timezone

from .models import JobRun
from .registries import JOBS

logger = logging.getLogger(__name__)


def run_due_jobs(force=False):
    now = timezone.now()
    ran = []
    for name, every, fn in JOBS:
        jr = JobRun.objects.filter(name=name).first()
        if not force and jr and (now - jr.last_run).total_seconds() < every:
            continue
        try:
            result = fn() or ""
        except Exception as e:  # one failing job must not stop the others
            logger.exception("job %s failed", name)
            result = f"FAILED: {e}"
        JobRun.objects.update_or_create(name=name, defaults={"last_run": now, "last_result": str(result)[:300]})
        ran.append(name)
    return ran
