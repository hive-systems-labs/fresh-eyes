"""Seed data for the stand-in. Every name and number is invented.

The same rows as sample-app/supabase/seed.sql, with the demo bearer tokens that
stand in for signed-in sessions.
"""

ANON_KEY = "anon_demo_key"
CRON_SECRET = "cron_demo_secret"
WEBHOOK_SECRET = "whsec_demo"
SIGNATURE_TOLERANCE_SECONDS = 300

# The reminder job compares due dates with this fixed date instead of today,
# so the result of a probe does not change from one day to the next.
REFERENCE_DATE = "2026-12-01"
REFERENCE_TIMESTAMP = "2026-12-01T00:00:00Z"

ORGS = {
    "org_a": "Quillbrook Plumbing",
    "org_b": "Fennmoor Electrical",
}

# token -> (user, org, role)
TOKENS = {
    "tok_owner_a": ("owner_a", "org_a", "owner"),
    "tok_staff_a": ("staff_a", "org_a", "staff"),
    "tok_owner_b": ("owner_b", "org_b", "owner"),
}

COLUMNS = {
    "customers": ["id", "org_id", "name", "email", "phone"],
    "jobs": ["id", "org_id", "customer_id", "title", "status", "scheduled_for", "assigned_to"],
    "invoices": [
        "id", "org_id", "customer_id", "job_id", "number",
        "subtotal_cents", "tax_cents", "total_cents", "status", "due_date", "paid_at",
    ],
    "payments": ["id", "org_id", "invoice_id", "amount_cents", "stripe_event_id", "created_at"],
    "refunds": ["id", "org_id", "invoice_id", "amount_cents", "created_by"],
    "stripe_events": ["id"],
    "reminders": ["invoice_id"],
}

INTEGER_COLUMNS = {"subtotal_cents", "tax_cents", "total_cents", "amount_cents"}

ROWS = {
    "customers": [
        ("cus_a_1", "org_a", "Elm Street Cafe", "accounts@elm-street-cafe.test", "+44 20 7946 0101"),
        ("cus_a_2", "org_a", "Millbrook Dental", "office@millbrook-dental.test", "+44 20 7946 0102"),
        ("cus_a_3", "org_a", "Quarry Lane Nursery", "hello@quarry-lane-nursery.test", "+44 20 7946 0103"),
        ("cus_b_1", "org_b", "Saltmarsh Bakery", "orders@saltmarsh-bakery.test", "+44 20 7946 0201"),
        ("cus_b_2", "org_b", "Pier View Flats", "manager@pier-view-flats.test", "+44 20 7946 0202"),
        ("cus_b_3", "org_b", "Tidewater Gym", "frontdesk@tidewater-gym.test", "+44 20 7946 0203"),
    ],
    "jobs": [
        ("job_a_1", "org_a", "cus_a_1", "Replace kitchen mixer tap", "done", "2026-09-28", "staff_a"),
        ("job_a_2", "org_a", "cus_a_2", "Install water softener", "done", "2026-11-30", "staff_a"),
        ("job_a_3", "org_a", "cus_a_3", "Fix leaking radiator valve", "done", "2026-10-20", "owner_a"),
        ("job_a_4", "org_a", "cus_a_1", "Annual boiler service", "scheduled", "2027-01-12", "staff_a"),
        ("job_b_1", "org_b", "cus_b_1", "Rewire oven circuit", "done", "2026-10-02", "owner_b"),
        ("job_b_2", "org_b", "cus_b_2", "Stairwell emergency lighting test", "done", "2026-12-01", "owner_b"),
        ("job_b_3", "org_b", "cus_b_3", "Replace distribution board", "done", "2026-10-15", "owner_b"),
        ("job_b_4", "org_b", "cus_b_1", "Fit extractor fan", "scheduled", "2027-01-19", "owner_b"),
    ],
    "invoices": [
        ("inv_a_1", "org_a", "cus_a_1", "job_a_1", "QB-0001", 20000, 4200, 24200, "paid", "2026-10-15", "2026-10-09T10:15:00Z"),
        ("inv_a_2", "org_a", "cus_a_2", "job_a_2", "QB-0002", 40000, 8400, 48400, "sent", "2027-01-15", None),
        ("inv_a_3", "org_a", "cus_a_3", "job_a_3", "QB-0003", 12500, 2625, 15125, "sent", "2026-11-10", None),
        ("inv_b_1", "org_b", "cus_b_1", "job_b_1", "FM-0001", 30000, 6300, 36300, "paid", "2026-10-20", "2026-10-12T14:40:00Z"),
        ("inv_b_2", "org_b", "cus_b_2", "job_b_2", "FM-0002", 8000, 1680, 9680, "sent", "2027-01-20", None),
        ("inv_b_3", "org_b", "cus_b_3", "job_b_3", "FM-0003", 50000, 10500, 60500, "sent", "2026-11-05", None),
    ],
    "payments": [
        ("pay_a_1", "org_a", "inv_a_1", 24200, "evt_seed_a_1", "2026-10-09T10:15:00Z"),
        ("pay_b_1", "org_b", "inv_b_1", 36300, "evt_seed_b_1", "2026-10-12T14:40:00Z"),
    ],
    "refunds": [],
    "stripe_events": [("evt_seed_a_1",), ("evt_seed_b_1",)],
    "reminders": [],
}
