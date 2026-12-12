from django.conf import settings
from django.core.management.base import BaseCommand

from files import storage


class Command(BaseCommand):
    help = "Create the file storage bucket if it does not exist."

    def handle(self, *args, **opts):
        created = storage.ensure_bucket()
        self.stdout.write(self.style.SUCCESS(
            f"Bucket '{settings.S3_BUCKET}' {'created' if created else 'already exists'} at {settings.S3_ENDPOINT_URL}."
        ))
