from django.urls import path

from . import views as v

urlpatterns = [
    path("reports/", v.report_index, name="reports"),
    path("reports/<slug:slug>/", v.report_view, name="report"),
    path("export/", v.data_export, name="data_export"),
]
