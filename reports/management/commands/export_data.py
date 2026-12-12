import zipfile
from pathlib import Path

from django.core.management.base import BaseCommand

from files import storage
from files.models import FileVersion
from reports.views import build_export


class Command(BaseCommand):
    help = "Export all firm data to a zip (Excel per module). --with-files also adds every file version."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--with-files", action="store_true")

    def handle(self, path, with_files=False, **opts):
        build_export(path)
        if with_files:
            import tempfile

            with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z, tempfile.TemporaryDirectory() as tmp:
                for v in FileVersion.objects.select_related("file").iterator():
                    local = Path(tmp) / "f"
                    storage.download(v.key, local)
                    z.write(local, f"files/{v.file_id}/v{v.number}/{v.original_name}")
        self.stdout.write(self.style.SUCCESS(f"Wrote {path}"))
