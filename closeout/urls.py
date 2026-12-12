from django.urls import path

from . import views as v

urlpatterns = [
    path("projects/<int:pk>/handoff/", v.handoff, name="handoff"),
    path("projects/<int:pk>/handoff/start/", v.handoff_start, name="handoff_start"),
    path("projects/<int:pk>/handoff/action/", v.handoff_action, name="handoff_action"),
    path("projects/<int:pk>/handoff/print/", v.handoff_print, name="handoff_print"),
    path("projects/<int:pk>/handoff/report.xlsx", v.handoff_excel, name="handoff_excel"),
    path("projects/<int:pk>/close/", v.project_close, name="project_close"),
    path("projects/<int:pk>/maintenance/", v.maintenance, name="maintenance"),
    path("projects/<int:project_pk>/care/new/", v.care_form, name="care_create"),
    path("care/<int:pk>/", v.care_form, name="care_edit"),
]
