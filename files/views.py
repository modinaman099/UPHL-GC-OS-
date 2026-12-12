import json
import re
from pathlib import PurePath

from django.apps import apps
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import BadRequest, PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.activity import log

from . import registry, services, storage
from .models import FileVersion, PendingUpload, StoredFile


def _json(request):
    try:
        return json.loads(request.body or b"{}")
    except ValueError:
        raise BadRequest("Bad JSON")


def _parent(label, pk):
    try:
        model = apps.get_model(label)
    except (LookupError, ValueError):
        raise Http404
    obj = get_object_or_404(model, pk=pk)
    if not registry.is_attachable(obj):
        raise Http404
    return obj


def _pending(request, key, upload_id):
    return get_object_or_404(PendingUpload, key=key, upload_id=upload_id, user=request.user)


def _error(e, status=400):
    return JsonResponse({"error": str(e)}, status=status)


# ---------- upload API used by the browser uploader (S3 multipart, resumable) ----------

@login_required
@require_POST
def upload_start(request):
    d = _json(request)
    parent = _parent(str(d.get("parent", "")), d.get("parent_id"))
    if not registry.can_attach(request.user, parent):
        raise PermissionDenied
    target = get_object_or_404(StoredFile.on(parent), pk=d["file_id"]) if d.get("file_id") else None
    tag = str(d.get("tag") or "")
    if not re.fullmatch(r"[a-z0-9_-]{0,30}", tag):
        return _error("Bad tag")
    try:
        return JsonResponse(services.start(request.user, parent, d.get("name", ""), int(d.get("size") or 0), target, tag))
    except (services.UploadError, ValueError) as e:
        return _error(e)


@login_required
def upload_sign(request):
    g = request.GET
    p = _pending(request, g.get("key"), g.get("uploadId"))
    try:
        n = int(g.get("partNumber", ""))
    except ValueError:
        n = 0
    if not 1 <= n <= 10000:
        return _error("Bad part number")
    return JsonResponse({"url": storage.sign_part(p.key, p.upload_id, n)})


@login_required
def upload_parts(request):
    p = _pending(request, request.GET.get("key"), request.GET.get("uploadId"))
    return JsonResponse(storage.list_parts(p.key, p.upload_id), safe=False)


@login_required
@require_POST
def upload_complete(request):
    d = _json(request)
    p = _pending(request, d.get("key"), d.get("uploadId"))
    if not registry.can_attach(request.user, p.parent):
        raise PermissionDenied
    try:
        services.finish(p, d.get("parts") or [])
    except services.UploadError as e:
        return _error(e)
    v, clash = services.register(p)
    if clash:
        return JsonResponse({"conflict": True, "existing": clash.name, "pending": p.pk})
    return JsonResponse({"location": v.file.get_absolute_url()})


@login_required
@require_POST
def upload_resolve(request):
    d = _json(request)
    if d.get("mode") not in ("version", "separate"):
        return _error("Choose version or separate")
    p = get_object_or_404(PendingUpload, pk=d.get("pending"), user=request.user, uploaded=True)
    if not registry.can_attach(request.user, p.parent):
        raise PermissionDenied
    v, _ = services.register(p, d["mode"])
    return JsonResponse({"location": v.file.get_absolute_url()})


@login_required
@require_POST
def upload_abort(request):
    d = _json(request)
    p = PendingUpload.objects.filter(key=d.get("key"), upload_id=d.get("uploadId"), user=request.user).first()
    if p:
        storage.delete(p.key) if p.uploaded else storage.abort_multipart(p.key, p.upload_id)
        p.delete()
    return JsonResponse({})


# ---------- viewing ----------

def _visible_file(request, pk):
    f = get_object_or_404(StoredFile.objects.select_related("project"), pk=pk, is_deleted=False)
    if not registry.can_view(request.user, f.parent):
        raise Http404  # do not reveal that the file exists
    return f


def _visible_version(request, vid):
    v = get_object_or_404(FileVersion.objects.select_related("file"), pk=vid)
    if v.file.is_deleted or not registry.can_view(request.user, v.file.parent):
        raise Http404
    return v


def _preview_context(v):
    ctx = {"v": v, "P": FileVersion.Preview}
    if v.kind == "sheet" and v.preview == FileVersion.Preview.READY:
        ctx["sheet"] = json.loads(storage.read(v.preview_key))
    return ctx


@login_required
def file_detail(request, pk):
    f = _visible_file(request, pk)
    versions = list(f.versions.select_related("uploaded_by"))
    num = request.GET.get("v", "")
    v = next((x for x in versions if str(x.number) == num), versions[0] if versions else None)
    if v is None:
        raise Http404
    ctx = _preview_context(v)
    if request.headers.get("HX-Request"):
        return render(request, "files/_preview.html", ctx)
    parent = f.parent
    ctx.update({
        "f": f, "versions": versions, "parent": parent,
        "parent_url": (parent.get_provider_url() if request.user.is_provider and hasattr(parent, "get_provider_url")
                       else parent.get_absolute_url() if hasattr(parent, "get_absolute_url") else ""),
        "can_attach": registry.can_attach(request.user, parent),
        "can_remove": request.user.is_firm_admin or f.created_by_id == request.user.pk,
    })
    return render(request, "files/detail.html", ctx)


@login_required
def version_open(request, vid):
    """Short-lived inline link for showing a file (or its preview) inside the page."""
    v = _visible_version(request, vid)
    if request.GET.get("preview"):
        if v.preview != FileVersion.Preview.READY:
            raise Http404
        name = PurePath(v.original_name).stem + PurePath(v.preview_key).suffix
        return redirect(storage.link(v.preview_key, name, v.preview_mime, inline=True))
    if v.preview != FileVersion.Preview.ORIGINAL:
        raise Http404
    return redirect(storage.link(v.key, v.original_name, v.mime, inline=True))


@login_required
def version_download(request, vid):
    v = _visible_version(request, vid)
    log(request.user, f"downloaded version {v.number}", v.file, project=v.file.project)
    return redirect(storage.link(v.key, v.original_name, v.mime))


@login_required
@require_POST
def file_remove(request, pk):
    f = _visible_file(request, pk)
    if not (request.user.is_firm_admin or f.created_by_id == request.user.pk):
        raise PermissionDenied
    f.is_deleted = True
    f.save(update_fields=["is_deleted"])
    log(request.user, "removed a file", f, project=f.project)
    messages.success(request, f"{f.name} removed. Its versions are kept for the record.")
    parent = f.parent
    return redirect(parent.get_absolute_url() if hasattr(parent, "get_absolute_url") else "dashboard")
