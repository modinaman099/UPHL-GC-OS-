from .models import Firm, LoginRequest

PAGE_TITLES = {
    "dashboard": "Dashboard", "project_list": "Projects", "project_create": "New project",
    "project_detail": "Project", "project_tasks": "Project tasks", "task_assign": "Assign a task", "project_edit": "Edit project", "employee_list": "My team",
    "employee_create": "Add employee", "employee_edit": "Edit employee",
    "employee_request_login": "Request login", "login_request_list": "Login requests",
    "login_request_decide": "Login request", "user_list": "Users", "user_create": "Add user",
    "user_detail": "User", "user_edit": "Edit user", "user_reset_password": "Password reset",
    "activity_list": "Activity log", "notifications": "Alerts", "firm_settings": "Firm settings",
    "search": "Search", "approvals": "Approvals", "my_tasks": "My tasks", "task_detail": "Task",
    "issues": "Issue flags", "my_snags": "Snags", "snag_detail": "Snag", "request_list": "Requested work",
    "request_new": "Request work", "request_detail": "Request", "provider_home": "Requests", "provider_request": "Request",
    "provider_logins": "Provider logins", "reports": "Reports", "report": "Report", "data_export": "Export", "vendor_list": "Vendors", "vendor_create": "Vendors",
    "vendor_detail": "Vendor", "vendor_edit": "Vendors", "ledger": "Transactions", "password_change": "Change password", "file_detail": "File",
    "settings_index": "Settings", "settings_list": "Settings", "settings_add": "Settings", "settings_edit": "Settings",
    "tender_list": "Tenders", "tender_create": "Add tender", "tender_detail": "Tender", "tender_edit": "Edit tender",
    "vault_list": "Document vault", "vault_create": "Document vault", "vault_detail": "Document vault",
    "vault_edit": "Document vault", "overview": "Overview", "area": "Area",
    "position_list": "Positions and access", "position_create": "New position", "position_edit": "Edit position",
    "position_deactivate": "Deactivate position", "access_log": "Access log", "employee_create_login": "Create login",
    "user_reset_password": "New password",
}


# breadcrumb section = the sidebar group a page belongs to; first matching url-name fragment wins
SECTIONS = [("overview", "Areas"), ("area", "Areas"), ("position", "Admin"), ("access_log", "Admin"),
            ("tender", "Tenders"), ("vault", "Tenders"), ("vendor", "Purchasing"), ("ledger", "Purchasing"),
            ("employee", "Team"), ("provider_logins", "Admin"), ("provider", "Provider"), ("user_", "Admin"),
            ("login_request", "Admin"), ("issues", "Admin"), ("activity", "Admin"), ("settings", "Admin"),
            ("firm_settings", "Admin"), ("data_export", "Admin"), ("report", "Reports"), ("password", "Account"),
            ("file_detail", "Files")]
MAIN = {"dashboard", "project_list", "project_create", "notifications", "my_tasks", "task_detail", "my_snags",
        "snag_detail", "request_list", "request_new", "request_detail", "approvals", "search"}


def section_for(name):
    if not name:
        return ""
    if name == "employee_list":
        return "Areas"
    if name in MAIN:
        return "Main"
    return next((label for frag, label in SECTIONS if frag in name), "Projects")


def globals(request):
    name = getattr(request.resolver_match, "url_name", "")
    ctx = {"firm": Firm.get(), "page_title": PAGE_TITLES.get(name, "Project" if name else ""),
           "page_section": section_for(name)}
    user = request.user
    if user.is_authenticated:
        ctx["open_task_count"] = user.tasks.filter(status="open").count()
        ctx["unread_count"] = user.notifications.filter(is_read=False).count()
        if user.is_firm_admin:
            from .areas import AREAS

            ctx["admin_areas"] = AREAS
        ctx["can_view_vendors"] = user.is_firm_admin or (bool(user.roles & {"procurement", "finance", "project_manager"}) and "vendors.view" in user.perms)
        ctx["show_vendors"] = ctx["can_view_vendors"] and "vendors.view" in user.perms
        ctx["show_ledger"] = user.is_firm_admin or (
            bool(user.roles & {"finance", "project_manager"}) and "bills.view" in user.perms)
        if user.is_firm_admin:
            ctx["pending_login_count"] = LoginRequest.objects.filter(status=LoginRequest.Status.PENDING).count()
    return ctx

