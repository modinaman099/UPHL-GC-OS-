from django.urls import path

from . import views as v

urlpatterns = [
    path("requests/", v.request_list, name="request_list"),
    path("requests/new/", v.request_new, name="request_new"),
    path("requests/<int:pk>/", v.request_detail, name="request_detail"),
    path("requests/<int:pk>/update/", v.request_update, name="request_update"),
    path("projects/<int:pk>/requests/", v.project_requests, name="project_requests"),
    path("provider/", v.provider_home, name="provider_home"),
    path("provider/requests/<int:pk>/", v.provider_request, name="provider_request"),
    path("provider/requests/<int:pk>/update/", v.request_update, name="provider_request_update"),
    path("settings/provider-logins/", v.provider_logins, name="provider_logins"),
]
