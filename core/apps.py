from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "core"

    def ready(self):
        from django.urls import reverse

        from .models import CustomField, LoginRequest
        from .registries import approval_source, settings_model

        @approval_source
        def login_requests(user):
            if not user.is_firm_admin:
                return []
            return [{"kind": "Login request", "title": f"{lr.employee} ({', '.join(lr.role_labels())})",
                     "url": reverse("login_request_decide", args=[lr.pk]), "project": None, "by": lr.requested_by, "since": lr.created_at}
                    for lr in LoginRequest.objects.filter(status="pending").select_related("employee", "requested_by")]

        from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed

        from .models import LoginEvent, User

        def record(user, kind, request):
            meta = getattr(request, "META", {}) or {}
            LoginEvent.objects.create(user=user, kind=kind, ip=meta.get("REMOTE_ADDR"),
                                      user_agent=(meta.get("HTTP_USER_AGENT") or "")[:300])

        def on_login(sender, request, user, **kw):
            record(user, LoginEvent.Kind.LOGIN, request)

        def on_logout(sender, request, user, **kw):
            if user is not None:
                record(user, LoginEvent.Kind.LOGOUT, request)

        def on_failed(sender, credentials, request=None, **kw):
            if u := User.objects.filter(username__iexact=credentials.get("username", "")).first():
                record(u, LoginEvent.Kind.FAILED, request)

        user_logged_in.connect(on_login, dispatch_uid="login_history_in")
        user_logged_out.connect(on_logout, dispatch_uid="login_history_out")
        user_login_failed.connect(on_failed, dispatch_uid="login_history_failed")

        settings_model("custom-fields", CustomField,
                       ["entity", "label", "key", "field_type", "choices", "required", "order", "active"],
                       "Custom form fields",
                       "Extra fields on the tender, vendor and material item forms.",
                       ["entity", "label", "field_type", "required", "active"])
