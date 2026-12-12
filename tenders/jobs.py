from core.perms import holders
from django.utils import timezone

from core.activity import notify
from core.constants import Role
from core.models import User
from core.registries import job

from .models import VaultDocument


@job("vault_expiry", every_seconds=6 * 3600)
def vault_expiry():
    """Tell bid officers once when a vault document expires within 30 days."""
    soon = timezone.localdate() + timezone.timedelta(days=30)
    docs = list(VaultDocument.objects.filter(expiry_date__lte=soon, expiry_notified__isnull=True))
    officers = holders(Role.BID_OFFICER)
    for d in docs:
        notify(officers, f"Vault document expires {d.expiry_date:%d/%m/%Y}: {d}", d.get_absolute_url())
    VaultDocument.objects.filter(pk__in=[d.pk for d in docs]).update(expiry_notified=timezone.localdate())
    return f"{len(docs)} expiry notice(s)"
