from django import template
from django.conf import settings

from files import registry
from files.models import StoredFile

register = template.Library()


@register.inclusion_tag("files/_panel.html", takes_context=True)
def files_panel(context, obj, title="Files", tag="", empty="No files yet.", upload_label="Upload files"):
    """File list + upload button for any record registered in files.registry (optionally one tag only)."""
    user = context["request"].user
    return {
        "files": StoredFile.on(obj, tag=tag or None).prefetch_related("versions__uploaded_by"),
        "obj": obj, "title": title, "tag": tag, "empty": empty, "upload_label": upload_label,
        "can_attach": registry.can_attach(user, obj),
    }


@register.inclusion_tag("files/_uploader_button.html")
def uploader_button(obj, label="Upload files", file=None, css="btn btn-primary btn-sm", tag=""):
    return {"obj": obj, "label_text": label, "file": file, "css": css, "tag": tag,
            "parent": obj._meta.label_lower, "max_bytes": settings.FILE_MAX_BYTES,
            "chunk": settings.UPLOAD_CHUNK_BYTES}


@register.inclusion_tag("files/_gallery.html")
def photo_gallery(obj, tag=None):
    """Thumbnails of the images/videos on a record (site updates, proofs)."""
    files = [f for f in StoredFile.on(obj, tag=tag).prefetch_related("versions") if f.kind in ("image", "video")]
    return {"files": files}
