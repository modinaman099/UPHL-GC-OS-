from django.db import migrations

SERVICES = [
    ("Tender finding", "New tenders that suit the firm, found from the details you give.", "1"),
    ("Tender analysis", "A deep analysis of a tender you tell us about.", "2"),
    ("Drawings and interior design", "Drawings and interior designs from any CAD file, drawing or requirement.", "3"),
    ("Material list", "From drawings to a complete list of material and quantity.", "3"),
    ("Complete BOQ", "A full BOQ based on your vendors, location and other factors.", "4"),
    ("Procurement help", "Vendor options for each material, contacts and a price comparison.", "4,6"),
    ("Tender filing", "The documents your tender asks for, collected, and the tender filled in.", "5"),
    ("Phase division", "Sequence of work, materials per phase and order dates.", "6,7"),
    ("Handoff and client care support", "Help with the handoff report, warranty and maintenance follow-up.", "8"),
]


def add(apps, schema_editor):
    Service = apps.get_model("workrequests", "Service")
    for name, desc, phases in SERVICES:
        Service.objects.get_or_create(name=name, defaults={"description": desc, "phases": phases})


class Migration(migrations.Migration):
    dependencies = [("workrequests", "0001_initial")]
    operations = [migrations.RunPython(add, migrations.RunPython.noop)]
