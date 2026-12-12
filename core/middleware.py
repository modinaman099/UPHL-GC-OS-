from django.shortcuts import redirect


class ProviderFenceMiddleware:
    """Provider logins may only reach their request pages, their files, alerts and their own account."""

    ALLOWED = ("/provider/", "/files/", "/accounts/", "/notifications/", "/static/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and user.is_provider and not request.path.startswith(self.ALLOWED):
            return redirect("provider_home")
        return self.get_response(request)


class PermissionMiddleware:
    """Refuses any URL whose area/action the person's positions do not tick, even if typed by hand."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        from django.core.exceptions import PermissionDenied

        from .access import required_perm

        user = request.user
        if not user.is_authenticated or user.is_provider or user.is_firm_admin:
            return None
        perm = required_perm(getattr(request.resolver_match, "url_name", None), request.method)
        if perm and perm not in user.perms:
            raise PermissionDenied
        return None


class FirstRunMiddleware:
    """An empty system (no logins yet) sends every visitor to the one-time setup page."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.shortcuts import redirect

        from .models import User

        if not request.path.startswith(("/setup/", "/static/")) and not User.objects.exists():
            return redirect("setup")
        return self.get_response(request)
