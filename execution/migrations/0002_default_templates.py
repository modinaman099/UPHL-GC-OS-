import datetime

from django.db import migrations

TASKS = [
    # name, description, role, phase, frequency, weekday, due, kind, requires_proof
    ("Upload site photos", "Photos of today's work from the on-site managers.", "execution", 7, "daily", 0,
     datetime.time(19, 0), "site_photos", False),
    ("Upload the weekly progress video", "A short walk-through video of the site.", "execution", 7, "weekly", 5,
     datetime.time(19, 0), "weekly_video", False),
    ("Upload proof of material received", "Photos of the material that was due today.", "execution", 7, "daily", 0,
     datetime.time(20, 0), "material_proof", False),
    ("Confirm client payment", "Check with the financial manager and the client that the payment has arrived. "
     "Attach proof such as the bank statement.", "closeout", 8, "weekly", 0, datetime.time(18, 0), "client_payment", True),
    ("Verify the handoff report", "Check the handoff report against the site and the records.", "closeout", 8,
     "weekly", 2, datetime.time(18, 0), "verify_handoff", False),
    ("Review open client care items", "Warranty, maintenance, payment catch-ups and changes.", "closeout", 8,
     "weekly", 4, datetime.time(18, 0), "care_review", False),
]


def add(apps, schema_editor):
    TaskTemplate = apps.get_model("execution", "TaskTemplate")
    for name, desc, role, phase, freq, wd, due, kind, proof in TASKS:
        TaskTemplate.objects.get_or_create(name=name, defaults=dict(
            description=desc, role=role, project_phase=phase, frequency=freq, weekday=wd, due_time=due, kind=kind,
            requires_proof=proof))
    apps.get_model("execution", "WorkPhaseTemplate").objects.get_or_create(name="Office fit-out (6 phases)", defaults={
        "phases": "Site preparation and demolition | 2\nCivil work and services first fix | 4\n"
                  "Ceilings and partitions | 3\nFlooring and finishes | 3\nFurniture and fixtures | 3\n"
                  "Snagging and cleaning | 1"})


class Migration(migrations.Migration):
    dependencies = [("execution", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
