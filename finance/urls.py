from django.urls import path

from . import views as v

urlpatterns = [
    path("projects/<int:pk>/bills/", v.bills, name="bills"),
    path("projects/<int:project_pk>/bills/new/", v.bill_form, name="bill_create"),
    path("bills/<int:pk>/", v.bill_detail, name="bill_detail"),
    path("bills/<int:pk>/edit/", v.bill_form, name="bill_edit"),
    path("bills/<int:pk>/action/", v.bill_action, name="bill_action"),
    path("bills/<int:pk>/pay/", v.bill_pay, name="bill_pay"),
    path("projects/<int:project_pk>/client-payments/new/", v.client_payment_form, name="client_payment_create"),
    path("client-payments/<int:pk>/", v.client_payment_form, name="client_payment_edit"),
    path("ledger/", v.ledger, name="ledger"),
]
