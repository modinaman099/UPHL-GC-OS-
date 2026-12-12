from django.contrib.contenttypes.models import ContentType

from .models import ActivityLog, Notification, Project


def log(actor, verb, obj=None, project=None, changes=None, category=""):
    if project is None:
        project = obj if isinstance(obj, Project) else getattr(obj, "project", None)
    ActivityLog.objects.create(
        actor=actor if actor is not None and actor.is_authenticated else None,
        verb=verb,
        content_type=ContentType.objects.get_for_model(obj) if obj is not None else None,
        object_id=obj.pk if obj is not None else None,
        object_repr=str(obj)[:200] if obj is not None else "",
        project=project,
        changes=changes or {},
        category=category,
    )


def notify(users, text, url="", project=None, actor=None):
    """Dashboard notification to each user once; the person who acted is not notified."""
    seen = {getattr(actor, "pk", None)}
    rows = []
    for u in users:
        if u.pk not in seen and u.is_active:
            seen.add(u.pk)
            rows.append(Notification(user=u, text=text[:300], url=url, project=project))
    Notification.objects.bulk_create(rows)


def form_changes(form):
    """{field: [old, new]} for an edited ModelForm, as strings, for the activity log."""
    return {
        name: [str(form.initial.get(name, "")), str(form.cleaned_data.get(name, ""))]
        for name in form.changed_data
    }
