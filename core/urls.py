from django.contrib.auth import views as auth_views
from django.urls import path

from . import area_views as av
from . import position_views as pv
from . import settings_views as sv
from . import setup_views as setup_v
from . import views as v

urlpatterns = [
    path("", v.dashboard, name="dashboard"),
    path("setup/", setup_v.setup, name="setup"),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password/", v.OwnPasswordChangeView.as_view(), name="password_change"),
    path("projects/", v.project_list, name="project_list"),
    path("projects/new/", v.project_create, name="project_create"),
    path("projects/<int:pk>/", v.project_detail, name="project_detail"),
    path("projects/<int:pk>/edit/", v.project_edit, name="project_edit"),
    path("projects/<int:pk>/assign/", v.project_assign, name="project_assign"),
    path("projects/<int:pk>/phases/<int:number>/", v.phase_set, name="phase_set"),
    path("assignments/<int:pk>/end/", v.assignment_end, name="assignment_end"),
    path("employees/", v.employee_list, name="employee_list"),
    path("employees/new/", v.employee_form, name="employee_create"),
    path("employees/<int:pk>/edit/", v.employee_form, name="employee_edit"),
    path("employees/<int:pk>/request-login/", v.employee_request_login, name="employee_request_login"),
    path("employees/<int:pk>/create-login/", v.employee_create_login, name="employee_create_login"),
    path("employees/<int:pk>/login-toggle/", v.employee_login_toggle, name="employee_login_toggle"),
    path("login-requests/", v.login_request_list, name="login_request_list"),
    path("positions/", pv.position_list, name="position_list"),
    path("positions/new/", pv.position_form, name="position_create"),
    path("positions/<int:pk>/edit/", pv.position_form, name="position_edit"),
    path("positions/<int:pk>/deactivate/", pv.position_deactivate, name="position_deactivate"),
    path("positions/<int:pk>/activate/", pv.position_activate, name="position_activate"),
    path("access-log/", pv.access_log, name="access_log"),
    path("overview/", av.overview, name="overview"),
    path("areas/<slug:slug>/", av.area, name="area"),

    path("login-requests/<int:pk>/", v.login_request_decide, name="login_request_decide"),
    path("users/", v.user_list, name="user_list"),
    path("users/new/", v.user_create, name="user_create"),
    path("users/<int:pk>/", av.person, name="user_detail"),
    path("users/<int:pk>/edit/", v.user_edit, name="user_edit"),
    path("users/<int:pk>/reset-password/", v.user_reset_password, name="user_reset_password"),
    path("activity/", v.activity_list, name="activity_list"),
    path("notifications/", v.notification_list, name="notifications"),
    path("notifications/<int:pk>/", v.notification_go, name="notification_go"),
    path("settings/firm/", v.firm_settings, name="firm_settings"),
    path("search/", v.search, name="search"),
    path("approvals/", v.approvals, name="approvals"),
    path("settings/", sv.settings_index, name="settings_index"),
    path("settings/<slug:slug>/", sv.settings_list, name="settings_list"),
    path("settings/<slug:slug>/add/", sv.settings_form, name="settings_add"),
    path("settings/<slug:slug>/<int:pk>/", sv.settings_form, name="settings_edit"),
]
