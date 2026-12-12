from django.urls import path

from . import views as v

urlpatterns = [
    path("vendors/", v.vendor_list, name="vendor_list"),
    path("vendors/new/", v.vendor_form, name="vendor_create"),
    path("vendors/<int:pk>/", v.vendor_detail, name="vendor_detail"),
    path("vendors/<int:pk>/edit/", v.vendor_form, name="vendor_edit"),
    path("projects/<int:pk>/pricing/", v.pricing, name="pricing"),
    path("items/<int:pk>/", v.item_detail, name="item_detail"),
    path("quotes/<int:pk>/select/", v.quote_select, name="quote_select"),
    path("quotes/<int:pk>/delete/", v.quote_delete, name="quote_delete"),
    path("projects/<int:pk>/boq/build/", v.boq_build, name="boq_build"),
    path("boq/<int:pk>/", v.boq_detail, name="boq_detail"),
    path("boq/<int:pk>/submit/", v.boq_submit, name="boq_submit"),
    path("boq/<int:pk>/decide/", v.boq_decide, name="boq_decide"),
    path("boq/<int:pk>/export.xlsx", v.boq_export, name="boq_export"),
    path("projects/<int:pk>/orders/", v.orders, name="orders"),
    path("projects/<int:project_pk>/orders/new/", v.po_create, name="po_create"),
    path("orders/<int:pk>/", v.po_detail, name="po_detail"),
    path("orders/<int:pk>/status/", v.po_status, name="po_status"),
    path("projects/<int:project_pk>/material-requests/new/", v.mreq_form, name="mreq_create"),
    path("material-requests/<int:pk>/", v.mreq_detail, name="mreq_detail"),
    path("material-requests/<int:pk>/update/", v.mreq_update, name="mreq_update"),
]
