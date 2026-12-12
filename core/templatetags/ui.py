from django import template
from django.urls import reverse
from django.utils.html import format_html

register = template.Library()


@register.simple_tag(takes_context=True)
def navlink(context, url_name, icon, label, match="", count=0, arg=None):
    """Sidebar link; active when the current view name starts with `match` (default: url_name).

    With `arg` (e.g. an area slug) the link is active only on that exact page."""
    request = context["request"]
    current = getattr(request.resolver_match, "url_name", "") or ""
    if arg is not None:
        href = reverse(url_name, args=[arg])
        active = request.path == href
    else:
        href = reverse(url_name)
        active = current.startswith(match or url_name)
    badge = format_html('<span class="count">{}</span>', count) if count else ""
    return format_html(
        '<a class="side-link{}" href="{}"{}><i class="bi bi-{}" aria-hidden="true"></i><span>{}</span>{}</a>',
        " active" if active else "", href,
        format_html(' aria-current="page"') if active else "", icon, label, badge,
    )


_GREEN = {"approved", "done", "paid", "closed", "delivered", "received", "won", "verified", "ready", "active",
          "issued", "confirmed", "resolved", "final", "accepted"}
_AMBER = {"pending", "in_review", "submitted", "payment_requested", "part_paid", "in_progress", "acknowledged",
          "sent", "change_requested", "filing", "raised", "open", "found", "part_delivered", "pending_approval",
          "draft", "planned", "fixed", "returned", "on_hold", "partly"}
_RED = {"rejected", "lost", "overdue", "failed", "cancelled", "disputed", "blocked", "critical", "high"}


@register.simple_tag
def status(value, label=None):
    """Coloured status pill. Usage: {% status obj.status obj.get_status_display %}"""
    tone = "green" if value in _GREEN else "amber" if value in _AMBER else "red" if value in _RED else "grey"
    return format_html('<span class="st st-{}">{}</span>', tone, label or str(value).replace("_", " ").capitalize())


@register.filter
def get_item(d, key):
    return d.get(key) if hasattr(d, "get") else None


@register.inclusion_tag("core/_project_head.html", takes_context=True)
def project_head(context, p, nav):
    from core.project_nav import tabs_for

    return {"p": p, "nav": nav, "project_nav": tabs_for(p, context["request"].user)}


@register.filter
def allowed(url, user):
    """True if the person's positions let them open this URL. {% if some_url|allowed:user %}<a ...>{% endif %}"""
    from django.urls import Resolver404, resolve

    from core.access import required_perm

    if not url or user.is_firm_admin:
        return bool(url)
    try:
        perm = required_perm(resolve(str(url).split("?")[0]).url_name, "GET")
    except Resolver404:
        return False
    return perm is None or perm in user.perms
