# Developer-only screens at /django-admin/. Firm users work in the app itself.
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from . import models


@admin.register(models.User)
class FirmUserAdmin(UserAdmin):
    def has_delete_permission(self, request, obj=None):
        return False  # logins are disabled, never deleted, so their history stays


for m in [
    models.Firm, models.Position, models.UserRole, models.Employee, models.LoginRequest, models.Approval,
    models.Project, models.ProjectPhase, models.ProjectAssignment, models.ActivityLog,
    models.Notification, models.LoginEvent,
]:
    admin.site.register(m)
