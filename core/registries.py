"""Places where feature modules plug into shared screens without core importing them."""
from collections import defaultdict

DASHBOARD_SECTIONS = defaultdict(list)  # role -> [fn(request) -> {"template": ..., ...} | None]
ADMIN_KPIS = []  # [fn(request) -> dict(label, value, sub, style, url) | None]
DASHBOARD_MONEY = []  # [fn(user, projects, start, end) -> ({day: money in}, {day: money out}) | None]
DASHBOARD_STATUS = []  # [fn(projects, start, end) -> [(label, count)]]
SETTINGS = {}  # slug -> dict(model, fields, title, help, list_fields)


def dashboard_section(role):
    def deco(fn):
        DASHBOARD_SECTIONS[role].append(fn)
        return fn
    return deco


def admin_kpi(fn):
    ADMIN_KPIS.append(fn)
    return fn


def settings_model(slug, model, fields, title, help="", list_fields=None):
    SETTINGS[slug] = {"model": model, "fields": fields, "title": title, "help": help,
                      "list_fields": list_fields or fields[:3], "slug": slug}

JOBS = []  # [(name, every_seconds, fn() -> str)]


def job(name, every_seconds):
    def deco(fn):
        JOBS.append((name, every_seconds, fn))
        return fn
    return deco

APPROVAL_SOURCES = []  # [fn(user) -> [dict(kind, title, url, project, by, since)]]


def approval_source(fn):
    APPROVAL_SOURCES.append(fn)
    return fn

ORDERS_EXTRAS = []  # [fn(request, project) -> {"template": ...} | None]  (deliveries schedule plugs in here)

TASK_CONDITIONS = {}  # task kind -> fn(project) -> bool: keep creating this kind of task for the project?

HANDOFF_EXTRAS = []  # [fn(project) -> (key, data)] extra sections in the handoff report (e.g. snags)
