import time

from django.core.management.base import BaseCommand

from core.jobs import run_due_jobs
from files.services import cleanup_stale_uploads, process_next_preview


class Command(BaseCommand):
    help = "Background worker: file previews, recurring tasks, overdue flags, clean-up. Keep it running."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process what is waiting, then exit.")

    def handle(self, *args, once=False, **opts):
        last_cleanup = 0.0
        while True:
            done = 0
            while process_next_preview():
                done += 1
            if done:
                self.stdout.write(f"Made {done} preview(s).")
            run_due_jobs()
            if time.time() - last_cleanup > 3600:
                cleanup_stale_uploads()
                last_cleanup = time.time()
            if once:
                return
            time.sleep(3)
