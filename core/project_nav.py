"""Tabs shown on every project page. Modules add their tab here in order."""
from django.urls import NoReverseMatch, reverse

TABS = [
    ("overview", "Overview", "project_detail"),
    ("design", "Design", "design"),
    ("materials", "Materials", "materials"),
    ("pricing", "Pricing & BOQ", "pricing"),
    ("orders", "Orders & deliveries", "orders"),
    ("finance", "Bills & payments", "bills"),
    ("execution", "Execution", "execution"),
    ("handoff", "Handoff & care", "handoff"),
    ("snags", "Snags", "snags"),
    ("requests", "Requests", "project_requests"),
    ("tasks", "Tasks", "project_tasks"),
]


def tabs_for(project, user=None):
    from finance.rules import can_see_money

    from .access import required_perm

    out = []
    for key, label, name in TABS:
        if key == "finance" and user is not None and not can_see_money(user, project):
            continue
        perm = required_perm(name, "GET")
        if user is not None and perm and perm not in user.perms:
            continue  # the page would refuse them anyway
        try:
            out.append((key, label, reverse(name, args=[project.pk])))
        except NoReverseMatch:
            pass  # module not built yet
    return out
