from django.db.models import Count
from django.urls import reverse
from django.utils import timezone

from core.constants import Role
from core.registries import admin_kpi, dashboard_section

from .models import Tender, VaultDocument

S = Tender.Status


@dashboard_section(Role.BID_SCOUT)
def scout_section(request):
    counts = dict(Tender.objects.filter(created_by=request.user).values_list("status").annotate(n=Count("id")))
    return {"template": "tenders/_dash_scout.html", "counts": counts, "statuses": S.choices,
            "drafts": Tender.objects.filter(created_by=request.user, status=S.FOUND)[:5]}


@dashboard_section(Role.BID_OFFICER)
def officer_section(request):
    soon = timezone.localdate() + timezone.timedelta(days=30)
    return {"template": "tenders/_dash_officer.html",
            "review": Tender.objects.filter(status=S.IN_REVIEW)[:6],
            "filing": Tender.objects.filter(status__in=[S.APPROVED, S.FILING])[:6],
            "expiring": VaultDocument.objects.filter(expiry_date__lte=soon).count()}


@admin_kpi
def tenders_kpi(request):
    n = Tender.objects.filter(status__in=[S.FOUND, S.IN_REVIEW, S.APPROVED, S.FILING, S.SUBMITTED]).count()
    return {"label": "Tender pipeline", "value": n, "sub": f"{Tender.objects.filter(status=S.IN_REVIEW).count()} in review",
            "url": reverse("tender_list")}
