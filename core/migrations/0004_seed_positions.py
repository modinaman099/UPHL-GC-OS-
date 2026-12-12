from django.db import migrations


def seed(apps, schema_editor):
    from core.access import SEED_POSITIONS

    Position = apps.get_model("core", "Position")
    UserRole = apps.get_model("core", "UserRole")
    Employee = apps.get_model("core", "Employee")
    by_role = {}
    for name, role, scope, desc, perms in SEED_POSITIONS:
        pos, _ = Position.objects.get_or_create(name=name, defaults=dict(
            role=role, scope=scope, description=desc, permissions=list(perms), is_system=(role == "admin")))
        by_role.setdefault(role, pos)
    for row in UserRole.objects.filter(position__isnull=True):
        row.position = by_role.get(row.role)
        row.save()
    for e in Employee.objects.all():
        if e.user_id:
            e.positions.set([r.position for r in UserRole.objects.filter(user_id=e.user_id) if r.position])
        elif e.team_role in by_role and e.team_role != "admin":
            e.positions.set([by_role[e.team_role]])


class Migration(migrations.Migration):
    dependencies = [("core", "0003_positions")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
