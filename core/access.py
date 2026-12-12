"""Positions and permissions: the tick list, the seeded positions, and which permission each URL needs.

Two layers decide access, both on the server:
1. PermissionMiddleware (below): the position's ticks for the area of the URL (view / create / edit / approve).
2. The view's own workflow rule (e.g. only the project's PM may approve its BOQ).
Both must pass. Hiding menu items is only for tidiness.
"""
from .constants import Role

AREAS = [
    ("tenders", "Tenders"),
    ("vault", "Document vault"),
    ("drawings", "Drawings"),
    ("materials", "Material list"),
    ("vendors", "Vendors and quotes"),
    ("boq", "BOQ"),
    ("bills", "Bills, orders and payments"),
    ("execution", "Execution and handoff"),
    ("snags", "Snags"),
    ("requests", "Requests"),
    ("files", "Files"),
    ("reports", "Reports"),
]
ACTIONS = [("view", "View"), ("create", "Create"), ("edit", "Edit"), ("approve", "Approve")]
ALL_PERMS = [f"{a}.{x}" for a, _ in AREAS for x, _ in ACTIONS]
AREA_LABELS = dict(AREAS)


def _p(spec):
    """'tenders:vce files:vc' -> ['tenders.view', 'tenders.create', 'tenders.edit', 'files.view', 'files.create']"""
    letters = {"v": "view", "c": "create", "e": "edit", "a": "approve"}
    return [f"{area}.{letters[ch]}" for part in spec.split() for area, acts in [part.split(":")] for ch in acts]


# Seeded positions. name, role (dashboard), scope, description, permissions.
SEED_POSITIONS = [
    ("Admin", Role.ADMIN, "all", "Runs the firm's setup: people, positions, settings. Sees every project.", ALL_PERMS),
    ("Bid scouts", Role.BID_SCOUT, "assigned", "Find tenders that match the firm and send them for review.",
     _p("tenders:vce files:vc requests:vce reports:v")),
    ("Bid officer", Role.BID_OFFICER, "assigned", "Reviews found tenders, approves or rejects them, files the bid.",
     _p("tenders:vcea vault:vcea files:vce requests:vce reports:v")),
    ("Project manager", Role.PROJECT_MANAGER, "assigned",
     "Runs a project from award to handoff; approves the BOQ and the handoff report.",
     _p("tenders:v drawings:v materials:vea vendors:v boq:va bills:vce execution:vcea snags:vcea requests:vce files:vce reports:v")),
    ("Architect", Role.ARCHITECT, "assigned", "Prepares and issues architectural drawings.",
     _p("drawings:vce materials:v snags:ve requests:vce files:vce reports:v")),
    ("Interior designer", Role.INTERIOR_DESIGNER, "assigned", "Prepares and issues interior design drawings.",
     _p("drawings:vce materials:v snags:ve requests:vce files:vce reports:v")),
    ("Material estimation manager", Role.MATERIAL_ESTIMATION, "assigned",
     "Builds the list of materials and quantities from the drawings.",
     _p("drawings:v materials:vce snags:ve requests:vce files:vce reports:v")),
    ("Procurement manager", Role.PROCUREMENT, "assigned", "Prices materials, builds the BOQ, orders from vendors.",
     _p("materials:ve vendors:vce boq:vce bills:vce execution:ve snags:ve requests:vce files:vce reports:v")),
    ("Execution manager", Role.EXECUTION, "assigned", "Runs the site: work phases, deliveries, site updates.",
     _p("drawings:v materials:v execution:vce snags:vce requests:vce files:vce reports:v")),
    ("Closeout and client care manager", Role.CLOSEOUT, "assigned",
     "Verifies the handoff, follows up client payments, warranty and maintenance.",
     _p("bills:v execution:vcea snags:vcea requests:vce files:vce reports:v")),
    ("Financial manager", Role.FINANCE, "assigned", "Records and pays vendor bills, tracks client payments.",
     _p("vendors:v boq:v bills:vcea requests:vce files:vce reports:v")),
]

# url name -> (area, action). Action "view" becomes "edit" when the request is a POST.
# URLs not listed need no position tick (dashboard, alerts, own tasks, account pages); admin-only
# pages are guarded by @admin_required in the view itself.
URL_PERMS = {}


def _map(area, **groups):
    for action, names in groups.items():
        for n in names.split():
            URL_PERMS[n] = (area, action)


_map("tenders", view="tender_list tender_detail", create="tender_create",
     edit="tender_edit tender_analysis tender_send tender_submit tender_outcome checklist_add checklist_update",
     approve="tender_decide")
_map("vault", view="vault_list vault_detail", create="vault_create", edit="vault_edit")
_map("drawings", view="design drawing_detail", create="drawing_create", edit="drawing_edit drawing_issue drawings_from_tender")
_map("materials", view="materials materials_template", create="item_create materials_import",
     edit="item_edit item_delete item_kind materials_submit", approve="materials_reopen")
_map("vendors", view="vendor_list vendor_detail pricing item_detail", create="vendor_create",
     edit="vendor_edit quote_select quote_delete")
_map("boq", view="boq_detail boq_export", create="boq_build", edit="boq_submit", approve="boq_decide")
_map("bills", view="bills bill_detail orders po_detail ledger client_payment_edit",
     create="bill_create po_create client_payment_create schedule_create",
     edit="bill_edit bill_action po_status schedule_edit", approve="bill_pay")
_map("execution", view="execution receipt_detail update_detail mreq_detail handoff handoff_excel handoff_print",
     create="workphase_create receipt_create update_create mreq_create care_create handoff_start",
     edit="workphase_edit apply_phase_template mreq_update care_edit maintenance handoff_action",
     approve="project_close")
_map("snags", view="snags my_snags snag_detail", create="snag_create", edit="snag_update")
_map("requests", view="request_list request_detail project_requests", create="request_new", edit="request_update")
_map("files", view="file_detail version_open version_download",
     create="upload_start upload_sign upload_parts upload_complete upload_abort upload_resolve", edit="file_remove")
_map("reports", view="reports report")

def required_perm(url_name, method):
    rule = URL_PERMS.get(url_name)
    if not rule:
        return None
    area, action = rule
    if action == "view" and method == "POST":
        action = "edit"
    return f"{area}.{action}"


def grouped_perms(selected=()):
    """For the position form and card: [(area label, [(perm, label, ticked)])]."""
    return [(label, [(f"{a}.{x}", xl, f"{a}.{x}" in selected) for x, xl in ACTIONS]) for a, label in AREAS]
