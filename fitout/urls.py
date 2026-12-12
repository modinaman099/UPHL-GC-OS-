from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("files/", include("files.urls")),
    path("tenders/", include("tenders.urls")),
    path("", include("planning.urls")),
    path("", include("procurement.urls")),
    path("", include("finance.urls")),
    path("", include("execution.urls")),
    path("", include("closeout.urls")),
    path("", include("snags.urls")),
    path("", include("workrequests.urls")),
    path("", include("reports.urls")),
    path("", include("core.urls")),
]
