"""One generic editor for every 'settings as data' model (templates, catalogues, custom fields)."""
from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from .activity import form_changes, log
from .forms import BootstrapMixin, DateInput
from .perms import admin_required
from .registries import SETTINGS


def _cfg(slug):
    if slug not in SETTINGS:
        raise Http404
    return SETTINGS[slug]


@admin_required
def settings_index(request):
    return render(request, "core/settings_index.html", {"items": sorted(SETTINGS.values(), key=lambda c: c["title"])})


@admin_required
def settings_list(request, slug):
    cfg = _cfg(slug)
    model = cfg["model"]
    heads = [model._meta.get_field(f).verbose_name for f in cfg["list_fields"]]
    rows = []
    for obj in model.objects.all():
        cells = []
        for f in cfg["list_fields"]:
            disp = getattr(obj, f"get_{f}_display", None)
            cells.append(disp() if disp else getattr(obj, f))
        rows.append((obj, cells))
    return render(request, "core/settings_list.html", {"cfg": cfg, "heads": heads, "rows": rows})


@admin_required
def settings_form(request, slug, pk=None):
    cfg = _cfg(slug)
    model = cfg["model"]
    obj = get_object_or_404(model, pk=pk) if pk else None
    Form = forms.modelform_factory(
        model, form=type("F", (BootstrapMixin, forms.ModelForm), {}), fields=cfg["fields"],
        formfield_callback=lambda f, **kw: f.formfield(widget=DateInput(), **kw) if f.get_internal_type() == "DateField" else f.formfield(**kw),
    )
    form = Form(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        log(request.user, f"{'edited' if obj else 'added'} setting: {cfg['title']}", saved,
            changes=form_changes(form) if obj else None)
        messages.success(request, "Saved.")
        return redirect("settings_list", slug=slug)
    return render(request, "core/form_page.html", {
        "form": form, "title": f"{'Edit' if obj else 'Add'}: {cfg['title']}", "submit": "Save",
        "cancel_url": reverse("settings_list", args=[slug]), "intro": cfg["help"],
    })
