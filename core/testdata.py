"""Fake firm, people and projects for the TEST SUITE only. Nothing here runs in the real app.

Two projects: the BKC office (pricing stage, BOQ waiting for approval) and the Pune store (execution).
Every user's password is demo1234.
"""
import datetime
from datetime import timedelta
from decimal import Decimal as D

from django.urls import reverse
from django.utils import timezone

from core.activity import log, notify
from core.constants import Role
from core.models import Employee, Firm, LoginRequest, Position, Project, ProjectAssignment, User
from core.people import grant
from core.validators import gstin_checksum
from core.workflow import record_approval, set_phases

PASSWORD = "demo1234"

USERS = [
    ("admin", "Anita", "Rao", [Role.ADMIN]),
    ("scout", "Sameer", "Khan", [Role.BID_SCOUT]),
    ("bidofficer", "Meera", "Iyer", [Role.BID_OFFICER]),
    ("pm", "Rahul", "Verma", [Role.PROJECT_MANAGER]),
    ("architect", "Kavya", "Nair", [Role.ARCHITECT]),
    ("designer", "Arjun", "Mehta", [Role.INTERIOR_DESIGNER]),
    ("estimator", "Neha", "Joshi", [Role.MATERIAL_ESTIMATION]),
    ("priya", "Priya", "Shah", [Role.PROCUREMENT, Role.FINANCE]),  # one person, two roles
    ("execution", "Vikram", "Singh", [Role.EXECUTION]),
    ("closeout", "Fatima", "Sheikh", [Role.CLOSEOUT]),
]


def gstin(state, pan):
    first14 = f"{state}{pan}1Z"
    return first14 + gstin_checksum(first14)


def load(no_files=False):
    """Fill an empty TEST database. Only the test suite calls this; the real app starts empty."""
    u, office, store = base_data()
    if no_files:
        return
    module_data(u, office, store)
    try:
        from files import storage

        storage.ensure_bucket()
        sample_files(u, office, store)
    except Exception:  # storage not running: everything else still works
        pass


def base_data():
    Firm.objects.update_or_create(pk=1, defaults=dict(
        name="Demo Interiors", legal_name="Demo Interiors Private Limited", state="27",
        pan="AAACD1234E", gstin=gstin("27", "AAACD1234E"),
        address="4th Floor, Lotus House, Andheri East, Mumbai 400069",
        phone="+91 22 4000 1234", email="office@demointeriors.example",
    ))
    u = {}
    for username, first, last, roles in USERS:
        user = User(username=username, first_name=first, last_name=last, email=f"{username}@demointeriors.example")
        user.set_password(PASSWORD)
        user.save()
        grant(user, [Position.default_for(r) for r in roles])
        u[username] = user
    admin = u["admin"]
    for username, first, last, roles in USERS:  # every login is also an employee record
        e = Employee.objects.create(name=f"{first} {last}", email=u[username].email, user=u[username],
                                    designation=Role(roles[0]).label, team_owner=admin, team_role=roles[0])
        e.positions.set([Position.default_for(r) for r in roles])

    office = Project(
        name="Corporate office fit-out, BKC", client_name="Acme Finserv Ltd", state="27",
        client_pan="AABCA1234F", client_gstin=gstin("27", "AABCA1234F"), client_contact="Mr. Kulkarni, +91 98200 00001",
        site_address="Level 9, One BKC, Bandra Kurla Complex, Mumbai", created_by=admin,
        description="22,000 sq ft office: workstations, cabins, cafeteria, two boardrooms.",
    )
    office.save()
    office.init_phases(3)
    store = Project(
        name="Retail store interiors, Pune", client_name="Bloom Retail Pvt Ltd", state="27",
        client_pan="AACCB5678K", client_gstin=gstin("27", "AACCB5678K"),
        site_address="Shop 12, Phoenix Marketcity, Viman Nagar, Pune", created_by=admin,
    )
    store.save()
    store.init_phases(7)
    for p in (office, store):
        log(admin, "created project", p)

    team = {
        office: [("pm", Role.PROJECT_MANAGER), ("bidofficer", Role.BID_OFFICER), ("architect", Role.ARCHITECT),
                 ("designer", Role.INTERIOR_DESIGNER), ("estimator", Role.MATERIAL_ESTIMATION), ("priya", Role.PROCUREMENT),
                 ("priya", Role.FINANCE), ("execution", Role.EXECUTION), ("closeout", Role.CLOSEOUT)],
        # Priya is only procurement here, not finance: roles are per project.
        store: [("pm", Role.PROJECT_MANAGER), ("priya", Role.PROCUREMENT), ("execution", Role.EXECUTION),
                ("closeout", Role.CLOSEOUT)],
    }
    for p, rows in team.items():
        for username, role in rows:
            a = ProjectAssignment.objects.create(project=p, user=u[username], role=role, assigned_by=admin,
                                                 start_date=timezone.localdate() - timedelta(days=60))
            log(admin, f"assigned {a.user} as {a.get_role_display()}", a)
            notify([a.user], f"You were added to {p} as {a.get_role_display()}.", p.get_absolute_url(), p, admin)

    ex = u["execution"]
    Employee.objects.create(name="Ramesh Patil", phone="+91 98111 11111", designation="On-site manager",
                            team_owner=ex, team_role=Role.EXECUTION, on_site=True)
    Employee.objects.create(name="Suresh Gawde", phone="+91 98111 22222", designation="Carpenter",
                            team_owner=ex, team_role=Role.EXECUTION, on_site=True)
    deepak = Employee.objects.create(name="Deepak Rao", phone="+91 98111 33333", email="deepak@demointeriors.example",
                                     designation="Procurement executive", team_owner=u["priya"], team_role=Role.PROCUREMENT)
    deepak.positions.set([Position.default_for(Role.PROCUREMENT)])
    lr = LoginRequest.objects.create(employee=deepak, requested_by=u["priya"], roles=[Role.PROCUREMENT],
                                     note="Will handle vendor follow-ups for the Pune store.")
    notify([admin], f"{u['priya']} requested a login for {deepak}.", reverse("login_request_decide", args=[lr.pk]))
    return u, office, store


def module_data(u, office, store):
    from execution.models import DeliveryScheduleItem, MaterialReceipt, Task, WorkPhase, WorkPhaseTemplate
    from execution.services import generate_tasks
    from finance.models import BillLine, ClientPayment, Payment, VendorBill
    from planning.models import Drawing, MaterialItem, MaterialList
    from procurement.models import BOQ, BOQLine, MaterialRequest, POLine, PurchaseOrder, Quote, Vendor
    from snags.models import Snag, SnagEvent
    from tenders.models import ChecklistTemplate, Tender, TenderChecklistItem, TenderSearchProfile, VaultDocument
    from workrequests.models import Provider, ProviderUser, Service, WorkRequest, WorkRequestEvent

    today = timezone.localdate()
    now = timezone.now()
    admin, pm, priya, exe = u["admin"], u["pm"], u["priya"], u["execution"]

    # ---------- tenders, vault, checklist ----------
    TenderSearchProfile.objects.create(
        name="Maharashtra interiors", states="Maharashtra, Goa, Gujarat", min_value=D("5000000"), max_value=D("80000000"),
        max_security_deposit=D("2500000"), deadline_requirements="At least 10 days before closing",
        project_duration="3 to 9 months", preferred_organisations="Banks, PSUs, courts, universities",
        eligibility_limit="Turnover up to ₹25 Cr; 3 similar works of ₹1 Cr", tender_preference="Interior fit-out, refurbishment",
        exclude="Pure civil works, road works")
    tpl = ChecklistTemplate.objects.create(name="Standard government tender", items=(
        "GST registration certificate\nPAN card\nAudited financial statements (last 3 years)\n"
        "Work completion certificates\nEMD payment proof\nTechnical bid form\n*ISO 9001 certificate"))
    bo = u["bidofficer"]
    vault = {
        "gst": VaultDocument.objects.create(title="GST registration certificate", category="Registration", year="2019",
                                            tags="gst, gstin", created_by=bo),
        "pan": VaultDocument.objects.create(title="Company PAN card", category="Registration", tags="pan", created_by=bo),
        "fin": VaultDocument.objects.create(title="Audited financial statements", category="Financials", year="2024-25",
                                            tags="balance sheet, profit and loss, turnover", created_by=bo),
        "iso": VaultDocument.objects.create(title="ISO 9001:2015 certificate", category="Certificates", year="2023",
                                            expiry_date=today + timedelta(days=20), tags="quality, iso", created_by=bo),
        "wcc": VaultDocument.objects.create(title="Work completion certificates (bank branches)", category="Experience",
                                            tags="experience, completion, similar work", created_by=bo),
    }
    mk = dict(state="27", created_by=u["scout"])
    Tender.objects.create(title="Interior fit-out of district court annexe, Nagpur", organisation="PWD Maharashtra",
                          reference_no="PWD/NGP/2026/411", estimated_value=D("34500000"), tender_fee=D("5900"),
                          emd=D("345000"), security_deposit=D("1725000"), closing_at=now + timedelta(days=12),
                          scope="Courtrooms, judges' chambers, record room furniture", duration="6 months",
                          eligibility="Class A contractor, 3 similar works", link="https://mahatenders.gov.in/",
                          why_suits="Similar to our 2024 court work; within value range.", location="Nagpur", **mk)
    Tender.objects.create(title="Refurbishment of bank branch, Nashik", organisation="Union Bank of India",
                          estimated_value=D("8200000"), emd=D("82000"), closing_at=now + timedelta(days=6),
                          status="in_review", sent_for_review_at=now - timedelta(days=1), location="Nashik",
                          scope="Branch interiors, strong room partitions, ATM lobby", **mk)
    t_office = Tender.objects.create(title="Corporate office fit-out, BKC", organisation="Acme Finserv Ltd",
                                     estimated_value=D("52000000"), emd=D("520000"), closing_at=now + timedelta(days=18),
                                     status="filing", project=office, analysis="Good margin, client known. Approve.",
                                     sent_for_review_at=now - timedelta(days=25), location="Mumbai", **mk)
    record_approval(t_office, bo, True, "Within our range; we have the references.")
    set_phases(office, done=(1, 2))
    links = {"GST registration certificate": "gst", "PAN card": "pan", "Audited financial statements (last 3 years)": "fin"}
    for n, (name, required) in enumerate(tpl.lines()):
        item = TenderChecklistItem.objects.create(tender=t_office, name=name, required=required, order=n)
        if name in links:
            item.vault_document, item.ticked_by, item.ticked_at = vault[links[name]], bo, now - timedelta(days=2)
            item.save()
    t_store = Tender.objects.create(title="Retail store interiors, Pune", organisation="Bloom Retail Pvt Ltd",
                                    estimated_value=D("18500000"), emd=D("185000"), closing_at=now - timedelta(days=50),
                                    status="won", project=store, submitted_at=now - timedelta(days=52),
                                    submission_ref="BRPL/RFQ/22", loa_date=today - timedelta(days=40), location="Pune", **mk)
    record_approval(t_store, bo, True, "")
    Tender.objects.create(title="Hostel furniture, university campus, Aurangabad", organisation="State University",
                          estimated_value=D("12500000"), closing_at=now - timedelta(days=30), status="lost",
                          lost_reason="L2 by 3.5%; L1 quoted below our material cost.", location="Aurangabad", **mk)

    # ---------- vendors ----------
    V = {}
    for key, name, vtype, state, pan, supplies, status in [
        ("ply", "Shree Plywood Traders", "dealer", "27", "AAKFS1234P", "Plywood, laminates, veneers", "active"),
        ("tiles", "Kajaria Tiles Depot Pune", "dealer", "27", "AAHFK5678Q", "Vitrified and ceramic tiles", "active"),
        ("lights", "Bengaluru LED Systems", "manufacturer", "29", "AAJCB2345L", "LED panels, downlights, drivers", "active"),
        ("glass", "ClearView Glass Works", "contractor", "27", "AALFC6789G", "Toughened glass partitions, doors", "active"),
        ("sofa", "Comfort Seating Studio", "manufacturer", "27", "AAMFC3456S", "Custom sofas, lounge seating", "new"),
    ]:
        V[key] = Vendor.objects.create(name=name, vendor_type=vtype, state=state, pan=pan, gstin=gstin(state, pan),
                                       supplies=supplies, status=status, phone=f"+91 98200 1{len(V):04d}",
                                       city="Bengaluru" if state == "29" else "Mumbai", found_by=priya,
                                       found_on=today - timedelta(days=200 - 10 * len(V)))

    # ---------- store (execution stage): items, approved BOQ, orders, bills ----------
    store_items = [
        ("FL-01", "Flooring", "Vitrified tiles 600x600 glossy", "sq ft", D("2400"), "standard", "tiles", D("62"), "C"),
        ("CP-01", "Carpentry", "Plywood 18mm BWP", "sheet", D("180"), "standard", "ply", D("2350"), "B"),
        ("EL-01", "Electrical", "LED panel light 2x2 36W", "nos", D("140"), "standard", "lights", D("1450"), "B"),
        ("GL-01", "Glass", "Toughened glass partition 12mm", "sq ft", D("650"), "variable", "glass", D("480"), "C"),
    ]
    MaterialList.objects.create(project=store, status="submitted", submitted_by=u["estimator"], submitted_at=now - timedelta(days=55))
    boq = BOQ.objects.create(project=store, status="approved", created_by=priya, submitted_by=priya,
                             submitted_at=now - timedelta(days=48))
    items = {}
    for n, (code, cat, desc, unit, qty, kind, vk, rate, wp) in enumerate(store_items):
        it = MaterialItem.objects.create(project=store, code=code, category=cat, description=desc, unit=unit,
                                         quantity=qty, kind=kind, work_phase=wp, hsn="6907" if cat == "Flooring" else "")
        Quote.objects.create(item=it, vendor=V[vk], unit_price=rate, gst_rate=18, selected=True, created_by=priya,
                             quoted_on=today - timedelta(days=50))
        BOQLine.objects.create(boq=boq, item=it, vendor=V[vk], description=desc, unit=unit, quantity=qty,
                               rate=rate, gst_rate=18, order=n)
        items[code] = it
    record_approval(boq, pm, True, "Approved for the client offer.")

    def po(vendor, lines, status, days_ago, expected):
        o = PurchaseOrder.objects.create(project=store, vendor=V[vendor], status=status, created_by=priya,
                                         order_date=today - timedelta(days=days_ago), expected_date=today + timedelta(days=expected))
        return o, [POLine.objects.create(po=o, item=items[c], description=items[c].description, unit=items[c].unit,
                                         quantity=q, rate=r, gst_rate=18) for c, q, r in lines]

    po_ply, (l_ply,) = po("ply", [("CP-01", D("180"), D("2350"))], "delivered", 35, -20)
    po_lights, (l_lights,) = po("lights", [("EL-01", D("140"), D("1450"))], "part_delivered", 25, -2)
    _po_tiles, (l_tiles,) = po("tiles", [("FL-01", D("2400"), D("62"))], "confirmed", 10, 4)

    def bill(vendor, number, po_obj, lines, days_ago, status):
        b = VendorBill.objects.create(project=store, vendor=V[vendor], po=po_obj, bill_number=number,
                                      bill_date=today - timedelta(days=days_ago), place_of_supply="27",
                                      status=status, created_by=priya, verified_by=priya)
        for desc, hsn, qty, rate in lines:
            BillLine.objects.create(bill=b, description=desc, hsn_sac=hsn, quantity=qty, unit="nos", rate=rate, gst_rate=18)
        return b

    b1 = bill("ply", "SPT/2026/0871", po_ply, [("Plywood 18mm BWP", "4412", D("180"), D("2350"))], 18, "paid")
    Payment.objects.create(bill=b1, amount=b1.totals()["total"], mode="neft", reference="UTIBN26111800123",
                           paid_on=today - timedelta(days=12), recorded_by=priya)
    b2 = bill("lights", "BLS/INV/3312", po_lights, [("LED panel light 2x2 36W", "9405", D("90"), D("1450"))], 6, "part_paid")
    Payment.objects.create(bill=b2, amount=D("80000"), mode="rtgs", reference="HDFCR52026110700881",
                           paid_on=today - timedelta(days=3), recorded_by=priya)
    bill("glass", "CVG-114", None, [("Toughened glass partition 12mm (advance)", "7007", D("1"), D("150000"))], 2,
         "payment_requested")
    ClientPayment.objects.create(project=store, description="Mobilisation advance (20%)", invoice_number="DI/25-26/041",
                                 amount=D("3700000"), due_date=today - timedelta(days=38), received_amount=D("3700000"),
                                 received_on=today - timedelta(days=36), mode="rtgs", reference="ICIC0000987654",
                                 recorded_by=priya)
    ClientPayment.objects.create(project=store, description="Running bill 1 (40%)", invoice_number="DI/25-26/077",
                                 amount=D("7400000"), due_date=today + timedelta(days=10), recorded_by=priya)

    # ---------- store: execution ----------
    start = today - timedelta(weeks=5)
    phases = {}
    for letter, (name, weeks) in zip("ABCDEF", WorkPhaseTemplate.objects.first().lines()):
        end = start + timedelta(weeks=weeks) - timedelta(days=1)
        status, progress = ("done", 100) if end < today else ("in_progress", 60) if start <= today else ("planned", 0)
        phases[letter] = WorkPhase.objects.create(
            project=store, letter=letter, name=name, planned_start=start, planned_end=end, status=status, progress=progress,
            actual_start=start if status != "planned" else None, actual_end=end if status == "done" else None,
            weekly_target="Finish the ceiling grid in the sales area" if status == "in_progress" else "")
        start = end + timedelta(days=1)
    s_ply = DeliveryScheduleItem.objects.create(project=store, work_phase=phases["B"], item=items["CP-01"], po_line=l_ply,
                                                description="Plywood 18mm BWP", quantity=D("180"), unit="sheet",
                                                due_date=today - timedelta(days=20), created_by=priya)
    s_led = DeliveryScheduleItem.objects.create(project=store, work_phase=phases["B"], item=items["EL-01"], po_line=l_lights,
                                                description="LED panel light 2x2 36W", quantity=D("140"), unit="nos",
                                                due_date=today - timedelta(days=2), created_by=priya)
    DeliveryScheduleItem.objects.create(project=store, work_phase=phases["C"], item=items["FL-01"], po_line=l_tiles,
                                        description="Vitrified tiles 600x600 glossy", quantity=D("2400"), unit="sq ft",
                                        due_date=today + timedelta(days=4), created_by=priya)
    DeliveryScheduleItem.objects.create(project=store, work_phase=phases["C"], item=items["GL-01"],
                                        description="Toughened glass partition 12mm", quantity=D("650"), unit="sq ft",
                                        due_date=today + timedelta(days=12), fabrication=True, created_by=priya,
                                        notes="Custom size: vendor needs 10 days to fabricate.")
    ramesh = Employee.objects.get(name="Ramesh Patil")
    MaterialReceipt.objects.create(project=store, schedule_item=s_ply, po_line=l_ply, description="Plywood 18mm BWP",
                                   quantity=D("180"), received_on=today - timedelta(days=21), reported_by=ramesh,
                                   confirmed=True, logged_by=exe)
    MaterialReceipt.objects.create(project=store, schedule_item=s_led, po_line=l_lights, description="LED panel light 2x2 36W",
                                   quantity=D("90"), received_on=today - timedelta(days=3), condition="short",
                                   reported_by=ramesh, confirmed=True, logged_by=exe, notes="50 still to come.")
    MaterialRequest.objects.create(project=store, item=items["FL-01"], description="Vitrified tiles 600x600 glossy (broken in unloading)",
                                   quantity=D("40"), unit="sq ft", reason="broken", needed_by=today + timedelta(days=5),
                                   status="accepted", raised_by=exe, response="Vendor will send them with the main lot.")
    generate_tasks()
    photos = Task.objects.filter(project=store, kind="site_photos").first()
    if photos:
        yday = today - timedelta(days=1)
        late = Task.objects.create(template=photos.template, project=store, assignee=exe, role=photos.role, kind=photos.kind,
                                   title=f"{photos.template.name} ({yday:%d/%m})", period_key=yday.isoformat(),
                                   due_at=now - timedelta(hours=14), flagged=True, flagged_at=now - timedelta(hours=13))
        notify([admin, pm], f"Issue: {store.code} task not done on time: {late.title} ({exe})", late.get_absolute_url(), store)

    # ---------- office (pricing stage): drawings, list, quotes, BOQ waiting for approval ----------
    Drawing.objects.create(project=office, kind="architectural", title="Level 9 floor plan", number="A-101",
                           status="issued", issued_at=now - timedelta(days=12), created_by=u["architect"])
    Drawing.objects.create(project=office, kind="interior", title="Reception and lounge elevations", number="ID-201",
                           status="draft", created_by=u["designer"])
    MaterialList.objects.create(project=office, status="submitted", submitted_by=u["estimator"], submitted_at=now - timedelta(days=6))
    set_phases(office, done=(3,), active=(4,))
    office_items = [
        ("FL-01", "Flooring", "Vitrified tiles 600x600 matt", "sq ft", D("9000"), "standard", [("tiles", D("64")), (None, D("59"))]),
        ("CP-01", "Carpentry", "Plywood 18mm BWP", "sheet", D("520"), "standard", [("ply", D("2390"))]),
        ("EL-01", "Electrical", "LED panel light 2x2 36W", "nos", D("420"), "standard", [("lights", D("1420"))]),
        ("FU-01", "Furniture", "Three-seater lounge sofa, fabric", "nos", D("6"), "variable", [("sofa", D("68000"))]),
        ("FU-02", "Furniture", "Reception desk, Corian top, 3.2 m", "nos", D("1"), "variable", []),
    ]
    obq = BOQ.objects.create(project=office, status="pending_approval", created_by=priya, submitted_by=priya,
                             submitted_at=now - timedelta(hours=20), markup_percent=D("8"))
    for n, (code, cat, desc, unit, qty, kind, quotes) in enumerate(office_items):
        it = MaterialItem.objects.create(project=office, code=code, category=cat, description=desc, unit=unit, quantity=qty, kind=kind)
        chosen = None
        for vk, price in quotes:
            q = Quote.objects.create(item=it, vendor=V[vk] if vk else None, seller_name="" if vk else "BuildMart online",
                                     source="vendor" if vk else "online", unit_price=price, gst_rate=18,
                                     delivery_charge=0 if vk else D("4500"), created_by=priya, quoted_on=today - timedelta(days=3))
            chosen = chosen or q
        if code == "FU-01":
            V["sofa"].found_for = it
            V["sofa"].save(update_fields=["found_for"])
        if chosen:
            chosen.selected = True
            chosen.save(update_fields=["selected"])
        rate = (chosen.unit_price_ex_gst * D("1.08")).quantize(D("0.01")) if chosen else D("185000")
        BOQLine.objects.create(boq=obq, item=it, vendor=chosen.vendor if chosen else None, description=desc, unit=unit,
                               quantity=qty, rate=rate, gst_rate=18, order=n)
    notify([pm, admin], f"{office.code}: BOQ revision 1 needs your approval.", obq.get_absolute_url(), office, priya)

    # ---------- snags ----------
    def snag(title, assignee, status, due_days, priority="medium"):
        s = Snag.objects.create(project=store, title=title, priority=priority, due_date=today + timedelta(days=due_days),
                                raised_by=pm, assigned_to=assignee, status=status)
        SnagEvent.objects.create(snag=s, actor=pm, to_status="raised", text="Snag raised")
        if status != "raised":
            SnagEvent.objects.create(snag=s, actor=assignee, from_status="raised", to_status=status)
        return s

    snag("Gap between skirting and floor near trial room", exe, "fixed", 2)
    snag("Signage light flickering at entrance", exe, "in_progress", -2, "high")
    snag("Glass partition quote missing door hardware", priya, "acknowledged", 4)
    done = snag("Paint patch on column C4", exe, "closed", -10, "low")
    SnagEvent.objects.create(snag=done, actor=pm, from_status="verified", to_status="closed", text="Looks good.")

    # ---------- request work: our company as the provider ----------
    us = Provider.objects.create(name="AI-Native Construction Services", contact_person="Service desk",
                                 email="desk@provider.example")
    pu = User(username="provider", first_name="Service", last_name="Desk", email="desk@provider.example")
    pu.set_password(PASSWORD)
    pu.save()
    ProviderUser.objects.create(user=pu, provider=us)

    def req(project, phase, service, title, by, role, status, deadline_days):
        r = WorkRequest.objects.create(project=project, phase=phase, service=Service.objects.get(name=service), provider=us,
                                       title=title, deadline=today + timedelta(days=deadline_days), status=status,
                                       requested_by=by, requested_role=role,
                                       details="Please use the attached drawings and our usual vendor list.")
        WorkRequestEvent.objects.create(request=r, actor=by, to_status="sent", text="Request sent")
        if status != "sent":
            WorkRequestEvent.objects.create(request=r, actor=pu, to_status=status)
        return r

    req(office, 4, "Complete BOQ", "Second-opinion BOQ for BKC office", priya, Role.PROCUREMENT, "delivered", 3)
    req(store, 7, "Phase division", "Re-plan phases D to F after the glass delay", pm, Role.PROJECT_MANAGER, "in_progress", 5)
    req(None, 1, "Tender finding", "Find interior tenders in Pune and Mumbai, ₹1-5 Cr", u["scout"], Role.BID_SCOUT, "sent", 10)


def sample_files(u, office, store):
    """Real files in storage: photos on site updates and deliveries, the LOA, project documents."""
    import tempfile
    from pathlib import Path

    import ezdxf
    import openpyxl
    from PIL import Image, ImageDraw

    from execution.models import MaterialReceipt, SiteUpdate
    from files.services import attach_generated, process_next_preview
    from tenders.models import Tender
    from workrequests.models import WorkRequest

    exe = u["execution"]
    ramesh = Employee.objects.get(name="Ramesh Patil")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        def picture(name, colour, label):
            img = Image.new("RGB", (1200, 800), colour)
            d = ImageDraw.Draw(img)
            d.rectangle((120, 120, 1080, 680), outline="#1d3a2e", width=14)
            d.text((160, 160), label, fill="#1d3a2e")
            img.save(tmp / name)
            return tmp / name

        current = store.work_phases.filter(status="in_progress").first()
        for days, colour in ((2, "#dfe9e2"), (1, "#e9e4da")):
            up = SiteUpdate.objects.create(project=store, kind="daily_photos", work_phase=current, reported_by=ramesh,
                                           notes="Ceiling grid and partitions in the sales area.", submitted=True, created_by=exe)
            SiteUpdate.objects.filter(pk=up.pk).update(created_at=timezone.now() - timedelta(days=days))
            for k in range(2):
                attach_generated(up, picture(f"site-{days}-{k}.jpg", colour, f"Site, {days} day(s) ago, photo {k + 1}"),
                                 f"Site photo {k + 1}.jpg", exe)
        for r in MaterialReceipt.objects.filter(project=store):
            attach_generated(r, picture(f"rcpt-{r.pk}.jpg", "#e3e7ee", f"Delivery: {r.description}"), "Delivery photo.jpg", exe)

        loa = tmp / "loa.pdf"
        page = Image.new("RGB", (1240, 1754), "white")
        ImageDraw.Draw(page).text((120, 120), "LETTER OF APPOINTMENT - Bloom Retail Pvt Ltd", fill="black")
        page.save(loa)
        attach_generated(Tender.objects.get(project=store), loa, "LOA - Bloom Retail.pdf", u["bidofficer"], tag="loa")

        delivered = WorkRequest.objects.filter(status="delivered").first()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Materials"
        ws.append(["Item", "Unit", "Qty", "Needed by"])
        for row in [("Plywood 18mm BWP", "sheet", 520, datetime.date(2026, 12, 1)),
                    ("Vitrified tiles 600x600 matt", "sq ft", 9000, datetime.date(2026, 12, 10))]:
            ws.append(row)
        wb.save(tmp / "list-of-quantity.xlsx")
        if delivered:
            attach_generated(delivered, tmp / "list-of-quantity.xlsx", "BOQ second opinion.xlsx",
                             User.objects.get(username="provider"), tag="delivery")
        (tmp / "vendor-contacts.csv").write_text("Vendor,City,Phone\nShree Plywood Traders,Mumbai,+91 98200 10000\n")
        doc = ezdxf.new()
        msp = doc.modelspace()
        msp.add_lwpolyline([(0, 0), (12000, 0), (12000, 8000), (0, 8000)], close=True)
        msp.add_lwpolyline([(0, 4000), (5000, 4000), (5000, 8000)])
        msp.add_circle((8500, 4000), 900)
        msp.add_text("BOARDROOM", height=300).set_placement((7600, 2200))
        doc.saveas(tmp / "floor-plan.dxf")
        for name in ("list-of-quantity.xlsx", "vendor-contacts.csv", "floor-plan.dxf"):
            attach_generated(office, tmp / name, name, u["pm"])
        attach_generated(office, picture("site-visit.jpg", "#e9efe9", "Site visit, Level 9"), "Site visit photo.jpg", u["pm"])
    while process_next_preview():
        pass
