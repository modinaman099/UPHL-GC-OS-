from django.db import models


class Role(models.TextChoices):
    ADMIN = "admin", "Admin"
    BID_SCOUT = "bid_scout", "Bid scout"
    BID_OFFICER = "bid_officer", "Bid officer"
    PROJECT_MANAGER = "project_manager", "Project manager"
    ARCHITECT = "architect", "Architect"
    INTERIOR_DESIGNER = "interior_designer", "Interior designer"
    MATERIAL_ESTIMATION = "material_estimation", "Material estimation manager"
    PROCUREMENT = "procurement", "Procurement manager"
    EXECUTION = "execution", "Execution manager"
    CLOSEOUT = "closeout", "Closeout and client care manager"
    FINANCE = "finance", "Financial manager"


ROLE_ORDER = [r.value for r in Role]

# Which project phases each role works in (shown on the dashboard).
ROLE_PHASES = {
    Role.ADMIN: "All phases",
    Role.BID_SCOUT: "Phases 1, 2",
    Role.BID_OFFICER: "Phases 2, 5",
    Role.PROJECT_MANAGER: "Phases 2 to 8",
    Role.ARCHITECT: "Phase 3",
    Role.INTERIOR_DESIGNER: "Phase 3",
    Role.MATERIAL_ESTIMATION: "Phase 3",
    Role.PROCUREMENT: "Phases 4, 6",
    Role.EXECUTION: "Phase 7",
    Role.CLOSEOUT: "Phase 8",
    Role.FINANCE: "Phases 4, 6, 8",
}

PHASES = [
    (1, "Tender discovery"),
    (2, "Tender analysis and review"),
    (3, "Design and planning"),
    (4, "Pricing and BOQ"),
    (5, "Tender filing"),
    (6, "Procurement and payments"),
    (7, "Execution"),
    (8, "Handoff and client care"),
]

# GST state codes: 28 states + 8 union territories. The code is what we store.
STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "11": "Sikkim", "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur",
    "15": "Mizoram", "16": "Tripura", "17": "Meghalaya", "18": "Assam", "19": "West Bengal",
    "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra", "29": "Karnataka",
    "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}
STATE_CHOICES = sorted(STATES.items(), key=lambda kv: kv[1])

ROLE_PHASE_NUMBERS = {
    Role.ADMIN: range(1, 9), Role.BID_SCOUT: (1, 2), Role.BID_OFFICER: (2, 5), Role.PROJECT_MANAGER: range(2, 9),
    Role.ARCHITECT: (3,), Role.INTERIOR_DESIGNER: (3,), Role.MATERIAL_ESTIMATION: (3,), Role.PROCUREMENT: (4, 6),
    Role.EXECUTION: (7,), Role.CLOSEOUT: (8,), Role.FINANCE: (4, 6, 8),
}
