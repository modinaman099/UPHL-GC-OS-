import json
import os
import re
import subprocess
import sys
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path, PurePath

from django.conf import settings
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from core.activity import log
from core.models import Project

from . import kinds, storage
from .models import FileVersion, PendingUpload, StoredFile


class UploadError(Exception):
    pass


def clean_name(name):
    name = PurePath(str(name).replace("\\", "/")).name.strip()
    return name[:200] or "file"


def project_of(obj):
    return obj if isinstance(obj, Project) else getattr(obj, "project", None)


def start(user, parent, filename, size, target_file=None, tag=""):
    name = clean_name(filename)
    if size <= 0:
        raise UploadError("The file is empty.")
    if size > settings.FILE_MAX_BYTES:
        raise UploadError(f"Files can be at most {settings.FILE_MAX_BYTES // 1024**3} GB.")
    key = f"uploads/{uuid.uuid4().hex}/{re.sub(r'[^A-Za-z0-9._-]+', '-', name)[-120:]}"
    upload_id = storage.start_multipart(key, kinds.mime_of(name))
    PendingUpload.objects.create(user=user, key=key, upload_id=upload_id, filename=name,
                                 parent=parent, target_file=target_file, tag=tag)
    return {"key": key, "uploadId": upload_id}


def finish(pending, parts):
    """Join the uploaded parts in storage and check the real size."""
    if not pending.uploaded:
        storage.complete_multipart(pending.key, pending.upload_id, parts)
    size = storage.size_of(pending.key)
    if size > settings.FILE_MAX_BYTES:
        storage.delete(pending.key)
        pending.delete()
        raise UploadError("The file is larger than allowed.")
    pending.uploaded, pending.size = True, size
    pending.save(update_fields=["uploaded", "size"])


def _free_name(parent, name):
    p = PurePath(name)
    taken = {n.lower() for n in StoredFile.on(parent).values_list("name", flat=True)}
    n = 2
    while (candidate := f"{p.stem} ({n}){p.suffix}").lower() in taken:
        n += 1
    return candidate


@transaction.atomic
def register(pending, mode=None):
    """Turn a finished upload into a file version. Never overwrites.

    Same name already on the record: with mode=None returns (None, existing) so the user can
    choose; mode="version" adds a version to it; mode="separate" keeps both under a new name.
    """
    parent, name = pending.parent, pending.filename
    f = pending.target_file
    if f is None:
        clash = StoredFile.on(parent).filter(name__iexact=name).select_for_update().first()
        if clash and mode is None:
            return None, clash
        if clash and mode == "version":
            f = clash
        elif clash:
            name = _free_name(parent, name)
    if f is None:
        f = StoredFile.objects.create(parent=parent, project=project_of(parent), name=name,
                                      tag=pending.tag, created_by=pending.user)
    else:
        f = StoredFile.objects.select_for_update().get(pk=f.pk)
    number = (f.versions.aggregate(m=Max("number"))["m"] or 0) + 1
    v = FileVersion.objects.create(
        file=f, number=number, key=pending.key, original_name=pending.filename, size=pending.size,
        mime=kinds.mime_of(pending.filename), uploaded_by=pending.user,
        preview=FileVersion.preview_for(pending.filename),
    )
    pending.delete()
    log(pending.user, "uploaded a file" if number == 1 else f"uploaded version {number}", f, project=f.project)
    return v, None


def attach_generated(parent, path, name, user, tag=""):
    """Store a file the software made (reports, exports) on a record, as a normal versioned file."""
    path = Path(path)
    key = f"generated/{uuid.uuid4().hex}/{re.sub(r'[^A-Za-z0-9._-]+', '-', name)[-120:]}"
    storage.upload(path, key, kinds.mime_of(name))
    pending = PendingUpload.objects.create(user=user, key=key, upload_id="generated", filename=clean_name(name),
                                           parent=parent, uploaded=True, size=path.stat().st_size, tag=tag)
    return register(pending, mode="version")[0]


# ---------- previews (run by the worker) ----------

def make_preview(v):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src = tmp / f"source.{kinds.ext(v.original_name)}"  # never use the uploaded name on disk
        out = tmp / "out"
        out.mkdir()
        try:
            storage.download(v.key, src)
            env = {**os.environ, "SOFFICE_PATH": settings.SOFFICE_PATH, "DWG2DXF_PATH": settings.DWG2DXF_PATH,
                   "PREVIEW_TOOL_TIMEOUT": str(settings.PREVIEW_TIMEOUT_SECONDS - 20)}
            r = subprocess.run([sys.executable, "-m", "files.convert", v.kind, str(src), str(out)],
                               capture_output=True, text=True, cwd=settings.BASE_DIR, env=env,
                               timeout=settings.PREVIEW_TIMEOUT_SECONDS)
            if r.returncode:
                raise RuntimeError((r.stderr.strip().splitlines() or ["Conversion failed."])[-1])
            res = json.loads(r.stdout.strip().splitlines()[-1])
            key = f"previews/{v.pk}/{Path(res['path']).name}"
            storage.upload(res["path"], key, res["mime"])
            v.preview, v.preview_key, v.preview_mime, v.preview_error = FileVersion.Preview.READY, key, res["mime"], ""
        except subprocess.TimeoutExpired:
            v.preview, v.preview_error = FileVersion.Preview.FAILED, "The file took too long to convert."
        except Exception as e:  # any bad file must not stop the worker
            v.preview, v.preview_error = FileVersion.Preview.FAILED, str(e)[:500]
        v.save(update_fields=["preview", "preview_key", "preview_mime", "preview_error"])


def process_next_preview():
    with transaction.atomic():
        v = (FileVersion.objects.select_for_update(skip_locked=True)
             .filter(preview=FileVersion.Preview.PENDING).order_by("uploaded_at").first())
        if v is None:
            return False
        make_preview(v)
    return True


def cleanup_stale_uploads(older_than=timedelta(days=2)):
    """Uploads started but never finished or registered: free the storage."""
    n = 0
    for p in PendingUpload.objects.filter(created_at__lt=timezone.now() - older_than):
        try:
            storage.delete(p.key) if p.uploaded else storage.abort_multipart(p.key, p.upload_id)
        except Exception:
            pass  # already gone in storage
        p.delete()
        n += 1
    return n
