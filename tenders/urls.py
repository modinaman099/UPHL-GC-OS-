from django.urls import path

from . import views as v

urlpatterns = [
    path("", v.tender_list, name="tender_list"),
    path("new/", v.tender_form, name="tender_create"),
    path("<int:pk>/", v.tender_detail, name="tender_detail"),
    path("<int:pk>/edit/", v.tender_form, name="tender_edit"),
    path("<int:pk>/send/", v.tender_send, name="tender_send"),
    path("<int:pk>/analysis/", v.tender_analysis, name="tender_analysis"),
    path("<int:pk>/decide/", v.tender_decide, name="tender_decide"),
    path("<int:pk>/checklist/", v.checklist_add, name="checklist_add"),
    path("<int:pk>/checklist/<int:item_id>/", v.checklist_update, name="checklist_update"),
    path("<int:pk>/submit/", v.tender_submit, name="tender_submit"),
    path("<int:pk>/outcome/", v.tender_outcome, name="tender_outcome"),
    path("vault/", v.vault_list, name="vault_list"),
    path("vault/new/", v.vault_form, name="vault_create"),
    path("vault/<int:pk>/", v.vault_detail, name="vault_detail"),
    path("vault/<int:pk>/edit/", v.vault_form, name="vault_edit"),
]
