import datetime

from core.testdata import load
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.template import Context, Template
from django.test import TestCase
from django.urls import reverse

from .constants import Role
from .formatting import inr, inr_short
from .models import (
    ActivityLog, Approval, Employee, Firm, LoginRequest, Notification, Position, Project,
    ProjectAssignment, User,
)
from .validators import gstin_checksum, validate_gstin


class FormatTests(TestCase):
    def test_inr(self):
        self.assertEqual(inr(1234567.5), "₹12,34,567.50")
        self.assertEqual(inr(999), "₹999.00")
        self.assertEqual(inr(-100000), "-₹1,00,000.00")
        self.assertEqual(inr(123456789012), "₹1,23,45,67,89,012.00")
        self.assertEqual(inr_short(12345678), "₹1.23 Cr")
        self.assertEqual(inr_short(450000), "₹4.50 L")
        self.assertEqual(inr_short(5000), "₹5,000.00")

    def test_date_format(self):
        out = Template("{{ d|date }}").render(Context({"d": datetime.date(2026, 3, 5)}))
        self.assertEqual(out, "05/03/2026")

    def test_gstin(self):
        self.assertEqual(gstin_checksum("27AAPFU0939F1Z"), "V")
        validate_gstin("27AAPFU0939F1ZV")
        for bad in ["27AAPFU0939F1ZX", "99AAPFU0939F1ZV", "27AAPFU0939F1V"]:
            with self.assertRaises(ValidationError):
                validate_gstin(bad)

    def test_firm_gstin_must_contain_pan_and_state(self):
        firm = Firm(name="X", gstin="27AAPFU0939F1ZV", pan="AAAAA1111A", state="29")
        with self.assertRaises(ValidationError) as cm:
            firm.full_clean()
        self.assertIn("pan", cm.exception.message_dict)
        self.assertIn("state", cm.exception.message_dict)


class AccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.office = Project.objects.get(name__startswith="Corporate")
        cls.store = Project.objects.get(name__startswith="Retail")

    def login(self, username):
        self.client.force_login(User.objects.get(username=username))

    def test_manager_sees_only_assigned_projects(self):
        self.login("architect")  # only on the office project
        self.assertEqual(self.client.get(self.office.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.get(self.store.get_absolute_url()).status_code, 404)
        listing = self.client.get(reverse("project_list")).content.decode()
        self.assertIn(self.office.code, listing)
        self.assertNotIn(self.store.code, listing)

    def test_admin_sees_all(self):
        self.login("admin")
        for p in (self.office, self.store):
            self.assertEqual(self.client.get(p.get_absolute_url()).status_code, 200)

    def test_two_roles_two_dashboard_sections(self):
        self.login("priya")
        html = self.client.get(reverse("dashboard")).content.decode()
        self.assertIn("Procurement manager", html)
        self.assertIn("Financial manager", html)
        self.assertNotIn("Bid officer", html)

    def test_dashboard_filters_survive_bad_input_and_hide_others_projects(self):
        url = reverse("dashboard") + f"?from=garbage&to=2026-13-99&project={self.store.pk}"
        self.login("admin")
        html = self.client.get(url).content.decode()
        self.assertIn("Money in and out by day", html)
        self.assertIn(f"{self.store.code}", html)
        self.login("architect")  # only on the office project, no money role
        html = self.client.get(url).content.decode()
        self.assertNotIn(self.store.code, html)
        self.assertNotIn("Money in and out by day", html)
        self.assertIn("Projects by stage", html)

    def test_money_chart_one_day(self):
        from decimal import Decimal

        from .views import _money_chart

        d = datetime.date(2026, 11, 5)
        c = _money_chart(d, d, {d: Decimal("1000")}, {})
        self.assertFalse(c["empty"])
        self.assertEqual(c["in_line"], "0.0,10.0 1000.0,10.0")  # one day draws a flat line at the top
        self.assertEqual(c["in_total"], "₹1,000.00")

    def test_admin_can_act_in_every_role(self):
        from .workflow import can_approve

        self.login("admin")
        admin = User.objects.get(username="admin")
        for url in (reverse("tender_create"), reverse("bill_create", args=[self.store.pk]),
                    reverse("pricing", args=[self.store.pk]),
                    reverse("drawing_create", args=[self.office.pk, "architectural"])):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertTrue(can_approve(admin, self.store, admin))  # even their own submission
        self.login("architect")  # other roles stay fenced
        self.assertEqual(self.client.get(reverse("bill_create", args=[self.office.pk])).status_code, 403)

    def test_cannot_assign_role_person_does_not_hold(self):
        self.login("admin")
        architect = User.objects.get(username="architect")
        self.client.post(reverse("project_assign", args=[self.store.pk]),
                         {"role": Role.PROCUREMENT, "user": architect.pk})
        self.assertFalse(ProjectAssignment.objects.filter(project=self.store, user=architect).exists())

    def test_pm_assigns_team_but_not_pm_and_notifies(self):
        self.login("pm")
        designer = User.objects.get(username="designer")
        url = reverse("project_assign", args=[self.store.pk])
        self.client.post(url, {"role": Role.INTERIOR_DESIGNER, "user": designer.pk})
        self.assertTrue(ProjectAssignment.objects.filter(project=self.store, user=designer).exists())
        self.assertTrue(Notification.objects.filter(user=designer, project=self.store).exists())
        self.assertTrue(ActivityLog.objects.filter(project=self.store, verb__contains="assigned").exists())
        other_pm = User.objects.get(username="architect")
        other_pm.user_roles.create(role=Role.PROJECT_MANAGER)
        self.client.post(url, {"role": Role.PROJECT_MANAGER, "user": other_pm.pk})
        self.assertFalse(ProjectAssignment.objects.filter(project=self.store, user=other_pm).exists())

    def test_non_pm_cannot_assign(self):
        self.login("architect")
        r = self.client.post(reverse("project_assign", args=[self.office.pk]),
                             {"role": Role.ARCHITECT, "user": User.objects.get(username="designer").pk})
        self.assertEqual(r.status_code, 403)

    def test_removed_from_project_loses_access(self):
        self.login("pm")
        a = ProjectAssignment.objects.get(project=self.office, user__username="architect")
        self.client.post(reverse("assignment_end", args=[a.pk]))
        self.login("architect")
        self.assertEqual(self.client.get(self.office.get_absolute_url()).status_code, 404)

    def test_removing_role_ends_assignments(self):
        self.login("admin")
        priya = User.objects.get(username="priya")
        self.client.post(reverse("user_edit", args=[priya.pk]), {
            "first_name": "Priya", "last_name": "Shah", "email": priya.email, "phone": "",
            "is_active": "on", "positions": [Position.default_for(Role.PROCUREMENT).pk],
        })
        self.assertFalse(ProjectAssignment.objects.filter(
            user=priya, role=Role.FINANCE, end_date__isnull=True).exists())
        self.assertTrue(ProjectAssignment.objects.filter(
            user=priya, role=Role.PROCUREMENT, end_date__isnull=True).exists())

    def test_admin_cannot_remove_own_admin_role(self):
        self.login("admin")
        me = User.objects.get(username="admin")
        self.client.post(reverse("user_edit", args=[me.pk]), {
            "first_name": "Anita", "last_name": "Rao", "email": me.email, "is_active": "on", "positions": [],
        })
        self.assertTrue(me.user_roles.filter(role=Role.ADMIN).exists())

    def test_admin_pages_blocked_for_managers(self):
        self.login("pm")
        for name in ["user_list", "login_request_list", "activity_list", "firm_settings", "project_create"]:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403, name)


class LoginRequestTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)

    def test_approve_creates_login_with_the_password_the_admin_typed(self):
        lr = LoginRequest.objects.get(employee__name="Deepak Rao")
        self.client.force_login(User.objects.get(username="admin"))
        r = self.client.post(reverse("login_request_decide", args=[lr.pk]),
                             {"action": "approve", "username": "deepak", "password": "deepak1",
                              "positions": [Position.default_for(Role.PROCUREMENT).pk]})
        self.assertRedirects(r, reverse("login_request_list"))
        new = User.objects.get(username="deepak")
        self.assertEqual(new.roles, {Role.PROCUREMENT})
        self.assertTrue(new.check_password("deepak1"))
        self.assertTrue(self.client.login(username="deepak", password="deepak1"))  # works straight away, no forced change
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.client.force_login(User.objects.get(username="admin"))
        self.assertEqual(Employee.objects.get(name="Deepak Rao").user, new)
        ap = Approval.for_object(lr).get()
        self.assertEqual((ap.decision, ap.by.username), ("approved", "admin"))
        self.assertTrue(Notification.objects.filter(user__username="priya", text__contains="approved").exists())
        # second submit does nothing
        self.client.post(reverse("login_request_decide", args=[lr.pk]),
                         {"action": "approve", "username": "deepak2", "password": "deepak2x",
                          "positions": [Position.default_for(Role.PROCUREMENT).pk]})
        self.assertFalse(User.objects.filter(username="deepak2").exists())

    def test_reject_needs_reason_and_records_it(self):
        lr = LoginRequest.objects.get(employee__name="Deepak Rao")
        self.client.force_login(User.objects.get(username="admin"))
        url = reverse("login_request_decide", args=[lr.pk])
        self.client.post(url, {"action": "reject", "reason": ""})
        lr.refresh_from_db()
        self.assertEqual(lr.status, "pending")
        self.client.post(url, {"action": "reject", "reason": "Use the shared account for now"})
        lr.refresh_from_db()
        self.assertEqual(lr.status, "rejected")
        self.assertEqual(Approval.for_object(lr).get().comment, "Use the shared account for now")

    def test_non_admin_cannot_decide(self):
        lr = LoginRequest.objects.get(employee__name="Deepak Rao")
        self.client.force_login(User.objects.get(username="pm"))
        self.assertEqual(self.client.get(reverse("login_request_decide", args=[lr.pk])).status_code, 403)

    def test_on_site_staff_cannot_get_login(self):
        emp = Employee.objects.get(name="Ramesh Patil")
        self.client.force_login(emp.team_owner)
        self.client.post(reverse("employee_request_login", args=[emp.pk]), {"roles": [Role.EXECUTION]})
        self.assertFalse(LoginRequest.objects.filter(employee=emp).exists())

    def test_manager_only_manages_own_team(self):
        emp = Employee.objects.get(name="Ramesh Patil")  # execution manager's team
        self.client.force_login(User.objects.get(username="priya"))
        self.assertEqual(self.client.get(reverse("employee_edit", args=[emp.pk])).status_code, 403)
        self.assertNotContains(self.client.get(reverse("employee_list")), "Ramesh Patil")
