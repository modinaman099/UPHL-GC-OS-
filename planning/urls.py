from django.urls import path

from . import views as v

urlpatterns = [
    path("projects/<int:pk>/design/", v.design, name="design"),
    path("projects/<int:pk>/design/from-tender/", v.drawings_from_tender, name="drawings_from_tender"),
    path("projects/<int:project_pk>/drawings/new/<slug:kind>/", v.drawing_form, name="drawing_create"),
    path("drawings/<int:pk>/", v.drawing_detail, name="drawing_detail"),
    path("drawings/<int:pk>/edit/", v.drawing_form, name="drawing_edit"),
    path("drawings/<int:pk>/issue/", v.drawing_issue, name="drawing_issue"),
    path("projects/<int:pk>/materials/", v.materials, name="materials"),
    path("projects/<int:project_pk>/materials/new/", v.item_form, name="item_create"),
    path("projects/<int:pk>/materials/template.xlsx", v.import_template, name="materials_template"),
    path("projects/<int:pk>/materials/import/", v.import_items, name="materials_import"),
    path("projects/<int:pk>/materials/submit/", v.list_submit, name="materials_submit"),
    path("projects/<int:pk>/materials/reopen/", v.list_reopen, name="materials_reopen"),
    path("materials/<int:pk>/edit/", v.item_form, name="item_edit"),
    path("materials/<int:pk>/delete/", v.item_delete, name="item_delete"),
    path("materials/<int:pk>/kind/", v.item_kind, name="item_kind"),
]
