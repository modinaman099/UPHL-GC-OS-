"""First-run setup: the app starts empty, so the first visit creates the firm and its admin. Works once."""
from django import forms
from django.contrib.auth import login
from django.db import transaction
from django.http import Http404
from django.shortcuts import redirect, render

from .activity import log
from .forms import BootstrapMixin, password_field
from .models import Employee, Firm, Position, User
from .people import ACCESS, grant


class SetupForm(BootstrapMixin, forms.Form):
    firm_name = forms.CharField(max_length=200, label="Firm name")
    first_name = forms.CharField(max_length=150, label="Your first name")
    last_name = forms.CharField(max_length=150, required=False, label="Your last name")
    username = forms.SlugField(max_length=150, help_text="What you type to log in. Letters, numbers, - and _ only.")
    password = password_field()


def setup(request):
    if User.objects.exists():
        raise Http404  # already set up; nobody can create a second first-admin
    form = SetupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        admin_pos = Position.objects.get(is_system=True)
        with transaction.atomic():
            Firm.objects.update_or_create(pk=1, defaults={"name": d["firm_name"]})
            user = User(username=d["username"].lower(), first_name=d["first_name"], last_name=d["last_name"])
            user.set_password(d["password"])
            user.save()
            grant(user, [admin_pos])
            emp = Employee.objects.create(name=str(user), user=user, team_owner=user, team_role=admin_pos.role,
                                          designation="Admin")
            emp.positions.set([admin_pos])
            log(user, "set up the firm and created the first admin login", user, category=ACCESS)
        login(request, user)
        return redirect("dashboard")
    return render(request, "registration/setup.html", {"form": form, "bare": True})
