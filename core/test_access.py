"""Positions, permissions on every URL, employees and logins, admin area tabs, two-step login."""
import io
from core.testdata import load
from datetime import timedelta

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from execution.models import Task
from snags.models import Snag

from .access import URL_PERMS, required_perm
from .constants import Role
from .models import ActivityLog, Employee, LoginEvent, LoginRequest, Position, Project, User


def U(name):
    return User.objects.get(username=name)


# Pages that take no argument or one project id, used to check every person against every area.
PLAIN = ["tender_list", "vault_list", "vendor_list", "ledger", "reports", "my_snags", "request_list"]
PROJECT = ["design", "materials", "pricing", "orders", "bills", "execution", "handoff", "snags", "project_requests"]
ADMIN_ONLY = ["position_list", "position_create", "access_log", "overview", "user_list", "login_request_list"]


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.office = Project.objects.get(name__startswith="Corporate")  # everyone is on this one

    def as_(self, name):
        self.client.force_login(U(name))


class UrlAccessTests(Base):
    def test_each_position_only_reaches_ticked_areas(self):
        people = ["scout", "bidofficer", "pm", "architect", "designer", "estimator", "priya", "execution", "closeout"]
        for name in people:
            user = U(name)
            self.as_(name)
            for url_name in PLAIN + PROJECT:
                url = reverse(url_name, args=[self.office.pk] if url_name in PROJECT else [])
                code = self.client.get(url).status_code
                if required_perm(url_name, "GET") not in user.perms:
                    self.assertEqual(code, 403, f"{name} should not open {url_name}")
                else:
                    self.assertNotEqual(code, 500, f"{name} {url_name}")
            for url_name in ADMIN_ONLY:
                self.assertEqual(self.client.get(reverse(url_name)).status_code, 403, f"{name} {url_name}")
            self.assertEqual(self.client.get(reverse("area", args=["finance"])).status_code, 403)

    def test_two_positions_add_up(self):
        priya = U("priya")  # procurement + finance
        self.assertEqual({p.name for p in priya.positions}, {"Procurement manager", "Financial manager"})
        self.assertTrue({"vendors.create", "bills.approve", "boq.create"} <= priya.perms)
        self.assertNotIn("tenders.view", priya.perms)
        self.as_("priya")
        self.assertEqual(self.client.get(reverse("tender_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("vendor_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("ledger")).status_code, 200)
        page = self.client.get(reverse("dashboard")).content.decode()
        self.assertNotIn(reverse("tender_list"), page)  # menu matches what the server allows

    def test_post_needs_edit_tick(self):
        self.as_("architect")  # drawings yes, vendors no
        self.assertEqual(self.client.post(reverse("vendor_create"), {"name": "X"}).status_code, 403)

    def test_every_mapped_url_exists(self):
        from django.urls import get_resolver

        names = {k for k in get_resolver().reverse_dict if isinstance(k, str)}
        self.assertFalse(set(URL_PERMS) - names, "URL_PERMS lists a URL that does not exist")

    def test_scope_all_projects(self):
        pos = Position.objects.create(name="Regional PM", role=Role.PROJECT_MANAGER, scope="all",
                                      permissions=Position.default_for(Role.PROJECT_MANAGER).permissions)
        u = User.objects.create(username="regional")
        u.user_roles.create(position=pos, role=pos.role)
        store = Project.objects.get(name__startswith="Retail")
        self.client.force_login(u)
        self.assertEqual(self.client.get(store.get_absolute_url()).status_code, 200)  # not assigned, still sees it


class PositionTests(Base):
    def test_create_edit_deactivate_with_people(self):
        self.as_("admin")
        r = self.client.post(reverse("position_create"), {
            "name": "Site QA", "description": "Checks finishes", "scope": "assigned", "role": Role.EXECUTION,
            "perm": ["snags.view", "snags.create", "files.view", "nope.bad"]})
        self.assertRedirects(r, reverse("position_list"))
        qa = Position.objects.get(name="Site QA")
        self.assertEqual(qa.permissions, ["snags.view", "snags.create", "files.view"])
        self.client.post(reverse("position_edit", args=[qa.pk]), {
            "name": "Site QA", "description": "", "scope": "own", "role": Role.EXECUTION, "perm": ["snags.view"]})
        qa.refresh_from_db()
        self.assertEqual((qa.scope, qa.permissions), ("own", ["snags.view"]))
        self.assertTrue(ActivityLog.objects.filter(category="access", verb="edited position").exists())
        # give it to someone, then deactivate: must move them first
        arj = U("designer")
        self.client.post(reverse("user_edit", args=[arj.pk]), {
            "first_name": "Arjun", "last_name": "Mehta", "email": arj.email, "is_active": "on",
            "positions": [qa.pk, Position.default_for(Role.INTERIOR_DESIGNER).pk]})
        self.assertIn(qa, U("designer").positions)
        page = self.client.get(reverse("position_deactivate", args=[qa.pk]))
        self.assertContains(page, "Arjun Mehta")
        self.client.post(reverse("position_deactivate", args=[qa.pk]), {})
        qa.refresh_from_db()
        self.assertTrue(qa.is_active)  # no target chosen
        arch = Position.default_for(Role.ARCHITECT)
        self.client.post(reverse("position_deactivate", args=[qa.pk]), {"move_to": arch.pk})
        qa.refresh_from_db()
        self.assertFalse(qa.is_active)
        names = {p.name for p in U("designer").positions}
        self.assertEqual(names, {"Interior designer", "Architect"})

    def test_admin_card_is_fixed(self):
        self.as_("admin")
        adm = Position.objects.get(is_system=True)
        self.assertEqual(self.client.get(reverse("position_edit", args=[adm.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("position_deactivate", args=[adm.pk])).status_code, 403)
        # the form cannot make a second admin-like position
        self.client.post(reverse("position_create"), {"name": "Sneaky", "scope": "all", "role": Role.ADMIN})
        self.assertFalse(Position.objects.filter(name="Sneaky").exists())

    def test_always_one_active_admin(self):
        self.as_("admin")
        me = U("admin")
        emp = Employee.objects.get(user=me)
        r = self.client.post(reverse("employee_login_toggle", args=[emp.pk]), follow=True)
        self.assertContains(r, "cannot disable your own login")
        other = U("pm")
        self.client.post(reverse("user_edit", args=[other.pk]), {
            "first_name": "Rahul", "last_name": "Verma", "email": other.email, "is_active": "on",
            "positions": [Position.objects.get(is_system=True).pk]})
        self.client.force_login(U("pm"))  # now an admin too
        self.client.post(reverse("employee_login_toggle", args=[emp.pk]))
        self.assertFalse(U("admin").is_active)  # allowed: pm is still an admin
        pm_emp = Employee.objects.get(user=other)
        r = self.client.post(reverse("employee_edit", args=[pm_emp.pk]), {
            "name": "Rahul Verma", "team_role": Role.PROJECT_MANAGER, "is_active": "on",
            "positions": [Position.default_for(Role.PROJECT_MANAGER).pk]})
        self.assertContains(r, "at least one active admin")
        self.assertTrue(U("pm").is_firm_admin)


class EmployeeLoginTests(Base):
    def test_add_employee_give_login_disable(self):
        self.as_("admin")
        arch = Position.default_for(Role.ARCHITECT)
        self.client.post(reverse("employee_create"), {"name": "Riya Kapoor", "team_role": Role.ARCHITECT,
                                                      "positions": [arch.pk], "is_active": "on"})
        emp = Employee.objects.get(name="Riya Kapoor")
        self.assertEqual(list(emp.positions.all()), [arch])
        r = self.client.post(reverse("employee_create_login", args=[emp.pk]), {"username": "riya", "positions": [arch.pk], "password": "riya123"})
        self.assertRedirects(r, reverse("employee_list"))
        riya = U("riya")
        self.assertTrue(riya.check_password("riya123"))
        self.assertEqual(riya.roles, {Role.ARCHITECT})
        # too short a password is refused
        emp2 = Employee.objects.create(name="Sam Roy", team_owner=U("admin"), team_role=Role.ARCHITECT)
        self.client.post(reverse("employee_create_login", args=[emp2.pk]), {"username": "sam", "positions": [arch.pk], "password": "abc"})
        self.assertFalse(User.objects.filter(username="sam").exists())
        # the person is logged in and working; the admin disables the login and their next click is refused
        person = self.client.__class__()
        self.assertTrue(person.login(username="riya", password="riya123"))
        self.assertEqual(person.get(reverse("dashboard")).status_code, 200)
        self.client.post(reverse("employee_login_toggle", args=[emp.pk]))
        riya.refresh_from_db()
        self.assertFalse(riya.is_active)  # disabled, not deleted
        self.assertTrue(ActivityLog.objects.filter(category="access", verb="disabled login").exists())
        self.assertTrue(ActivityLog.objects.filter(category="access", verb__startswith="created login riya").exists())
        self.assertContains(self.client.get(reverse("access_log")), "Disabled login")
        r = person.get(reverse("dashboard"))  # same open window, no new login
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse("login"), r["Location"])
        self.assertFalse(self.client.login(username="riya", password="riya123"))
        # enabling it again brings the same password back
        self.client.post(reverse("employee_login_toggle", args=[emp.pk]))
        self.assertTrue(self.client.login(username="riya", password="riya123"))

    def test_on_site_never_gets_login(self):
        self.as_("admin")
        emp = Employee.objects.get(name="Ramesh Patil")
        self.client.post(reverse("employee_create_login", args=[emp.pk]), {"username": "ramesh", "positions": []})
        self.assertFalse(User.objects.filter(username="ramesh").exists())

    def test_manager_request_then_admin_approves_in_employees(self):
        self.as_("execution")
        self.client.post(reverse("employee_create"), {"name": "Kiran Desai", "team_role": Role.EXECUTION, "is_active": "on",
                                                      "positions": [Position.objects.get(is_system=True).pk]})
        emp = Employee.objects.get(name="Kiran Desai")
        self.assertFalse(emp.positions.exists())  # only the admin gives positions
        self.assertIsNone(emp.user)
        self.client.post(reverse("employee_request_login", args=[emp.pk]), {"roles": [Role.EXECUTION]})
        lr = LoginRequest.objects.get(employee=emp)
        self.as_("admin")
        self.assertContains(self.client.get(reverse("employee_list")), "Kiran Desai")
        exe = Position.default_for(Role.EXECUTION)
        self.client.post(reverse("employee_create_login", args=[emp.pk]), {"username": "kiran", "positions": [exe.pk], "password": "kiran123"})
        lr.refresh_from_db()
        self.assertEqual((lr.status, lr.created_user.username), ("approved", "kiran"))

    def test_login_history_and_no_idle_signout(self):
        self.assertTrue(self.client.login(username="pm", password="demo1234"))
        self.client.login(username="pm", password="wrong")
        kinds = list(LoginEvent.objects.filter(user=U("pm")).values_list("kind", flat=True))
        self.assertIn("login", kinds)
        self.assertIn("failed", kinds)
        self.assertFalse(hasattr(settings, "IDLE_LOGOUT_MINUTES"))
        self.assertGreater(settings.SESSION_COOKIE_AGE, 24 * 3600)  # no short idle timeout

    def test_admin_sets_a_new_password(self):
        self.as_("admin")
        pm = U("pm")
        url = reverse("user_reset_password", args=[pm.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url, {"password": "no"})  # too short
        self.assertTrue(U("pm").check_password("demo1234"))
        self.client.post(url, {"password": "newpass1"})
        self.assertTrue(U("pm").check_password("newpass1"))
        self.assertTrue(ActivityLog.objects.filter(category="access", verb="set a new password").exists())
        self.as_("pm")  # only the admin can do this
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.login(username="pm", password="newpass1")
        self.assertRedirects(self.client.post(reverse("password_change"), {
            "old_password": "newpass1", "new_password1": "mine456", "new_password2": "mine456"}), reverse("dashboard"))
        self.assertTrue(U("pm").check_password("mine456"))


class FirstRunTests(TestCase):
    def test_empty_system_goes_to_setup_once(self):
        self.assertRedirects(self.client.get("/"), reverse("setup"))
        self.assertEqual(self.client.get(reverse("setup")).status_code, 200)
        r = self.client.post(reverse("setup"), {"firm_name": "Studio Nine", "first_name": "Asha", "last_name": "Bose",
                                                "username": "asha", "password": "asha1234"})
        self.assertRedirects(r, reverse("dashboard"), fetch_redirect_response=False)
        asha = User.objects.get(username="asha")
        self.assertTrue(asha.is_firm_admin)
        self.assertEqual(Employee.objects.get(user=asha).designation, "Admin")
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.assertContains(self.client.get(reverse("dashboard")), "Studio Nine")
        self.client.logout()
        self.assertEqual(self.client.get(reverse("setup")).status_code, 404)  # works once only
        self.assertFalse(User.objects.filter(username="evil").exists())
        self.client.post(reverse("setup"), {"firm_name": "X", "first_name": "E", "username": "evil", "password": "evil1234"})
        self.assertFalse(User.objects.filter(username="evil").exists())


class OnSiteTests(Base):
    def test_on_site_staff_have_no_access_and_data_goes_through_the_execution_manager(self):
        ramesh = Employee.objects.get(name="Ramesh Patil")
        self.assertTrue(ramesh.on_site)
        self.assertIsNone(ramesh.user)
        self.as_("admin")
        self.client.post(reverse("employee_create_login", args=[ramesh.pk]),
                         {"username": "ramesh", "positions": [Position.default_for(Role.EXECUTION).pk], "password": "ramesh12"})
        self.assertFalse(User.objects.filter(username="ramesh").exists())
        self.as_("execution")
        self.client.post(reverse("employee_request_login", args=[ramesh.pk]), {"roles": [Role.EXECUTION]})
        self.assertFalse(LoginRequest.objects.filter(employee=ramesh).exists())
        ramesh.team_owner  # the execution manager owns this record and enters his photos and measurements
        self.assertEqual(ramesh.team_owner.username, "execution")

    def test_employee_filters(self):
        self.as_("admin")
        r = self.client.get(reverse("employee_list"), {"position": Position.default_for(Role.FINANCE).pk})
        self.assertContains(r, "Priya Shah")
        self.assertNotContains(r, "Kavya Nair")
        r = self.client.get(reverse("employee_list"), {"status": "on_site"})
        self.assertEqual({e.name for e in r.context["employees"]}, {"Ramesh Patil", "Suresh Gawde"})


class AreaTests(Base):
    def test_overview_areas_and_person_page(self):
        due = timezone.localdate() - timedelta(days=2)
        s = Snag.objects.create(project=self.office, title="Cracked tile", due_date=due, raised_by=U("pm"),
                                assigned_to=U("execution"))
        t = Task.objects.create(project=self.office, assignee=U("priya"), role=Role.PROCUREMENT, title="Chase quotes",
                                due_at=timezone.now() - timedelta(hours=3))
        self.as_("admin")
        r = self.client.get(reverse("overview"))
        self.assertContains(r, "Cracked tile")
        self.assertContains(r, "Chase quotes")
        from .areas import AREAS
        for slug, *_ in AREAS:
            self.assertEqual(self.client.get(reverse("area", args=[slug])).status_code, 200, slug)
        r = self.client.get(reverse("area", args=["snags"]), {"state": "overdue", "project": self.office.pk})
        self.assertContains(r, s.get_absolute_url())
        self.assertEqual(r.context["counts"]["overdue"], Snag.objects.filter(due_date__lt=timezone.localdate()).count())
        r = self.client.get(reverse("area", args=["procurement"]))
        self.assertContains(r, t.get_absolute_url())
        self.assertContains(r, "Priya Shah")  # people in the area
        r = self.client.get(reverse("user_detail", args=[U("priya").pk]))
        self.assertContains(r, "Chase quotes")
        self.assertEqual(r.context["work_counts"]["overdue"], 1)
        # date filter drops it
        r = self.client.get(reverse("area", args=["procurement"]), {"date_to": "2000-01-01"})
        self.assertNotContains(r, t.get_absolute_url())

    def test_project_tabs_have_urls(self):
        self.as_("pm")
        r = self.client.get(self.office.get_absolute_url(), {"tab": "team"})
        self.assertContains(r, 'href="?tab=team" aria-current="page"')
