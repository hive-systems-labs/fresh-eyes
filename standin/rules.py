"""The access rules of the stand-in, one entry per rule, for both variants.

Each entry says which file and line of the sample app it mirrors. "found" is
the behaviour of sample-app/, "fixed" is the behaviour of sample-app-fixed/.
Line numbers refer to sample-app/ (the variant as found).

Every rule is read on its own by server.py, so a test can flip a single rule
with make_server(variant, overrides={"<rule name>": <value>}) and watch only
the matching probes change.

These rules were written by reading the SQL and the route handlers of the
sample app. They are a model of that reading, not a database: a probe against
the stand-in shows what the model does, not what Postgres does.

Value vocabulary

  select scope   "public"         no row level security: anyone the table is granted to reads all rows
                 "authenticated"  any signed-in user reads all rows
                 "org_member"     a signed-in user reads the rows of their own organisation
  update using   "org_member"     the existing row must belong to the caller's organisation
  update check   "true"           the policy accepts any new row
                 "org_member"     the new row must belong to the caller's organisation
                 None             the policy has no "with check"; Postgres applies "using" to the new row
  role source    "body"           the role in the request body wins over the membership
                 "session"        the role comes from the caller's membership only
  booleans and integers as named

How an UPDATE is decided (server.py, _rest_patch): the existing row must pass
"using"; the new row must pass "with check" (or "using" when there is none);
and, because the statement reads the row, the new row must also pass the SELECT
policy of the same table.
"""

RULES = {
    # P02 (first half). supabase/migrations/0001_init.sql:133-134
    #   grant all on all tables in schema public to anon, authenticated, service_role;
    # With the grant, anon reaches every table and only row level security stands in the way.
    # Fixed: nothing is granted to anon; the Data API answers 401 with code 42501.
    "rest.anon.table_grants": {"found": True, "fixed": False},

    # P01. supabase/migrations/0002_policies.sql:63-66
    #   create policy "Invoices are viewable by authenticated users" ... using (true);
    # Fixed: using (org_id in (select org_id from memberships where user_id = auth.uid())).
    "rest.invoices.select": {"found": "authenticated", "fixed": "org_member"},

    # P02 (second half). supabase/migrations/0001_init.sql:98-106
    #   create table public.payments (...) with no "enable row level security" after it,
    #   and no payments policy in 0002_policies.sql.
    # Fixed: row level security enabled and an org-scoped select policy.
    "rest.payments.select": {"found": "public", "fixed": "org_member"},

    # Control. supabase/migrations/0002_policies.sql:18-21 (customers select, org-scoped).
    "rest.customers.select": {"found": "org_member", "fixed": "org_member"},

    # Control. supabase/migrations/0002_policies.sql:46-49 (jobs select, org-scoped).
    "rest.jobs.select": {"found": "org_member", "fixed": "org_member"},

    # Control. supabase/migrations/0002_policies.sql:28-32
    #   customers update policy: org-scoped "using" and the same scope in "with check".
    "rest.customers.update.using": {"found": "org_member", "fixed": "org_member"},
    "rest.customers.update.check": {"found": "org_member", "fixed": "org_member"},

    # supabase/migrations/0002_policies.sql:73-76
    #   invoices update policy, "using" clause: org-scoped in both variants.
    "rest.invoices.update.using": {"found": "org_member", "fixed": "org_member"},

    # P03. supabase/migrations/0002_policies.sql:77
    #   the same policy ends with: with check (true);
    # The move to another organisation succeeds only because the invoices SELECT policy
    # is open as well (P01): with a scoped SELECT policy Postgres refuses the new row.
    # Fixed: with check (<the same org scope as using>).
    "rest.invoices.update.check": {"found": "true", "fixed": "org_member"},

    # P08. app/api/invoices/[id]/route.ts:17-23
    #   the admin client loads the invoice by id; the caller's organisation is never compared.
    # Fixed: the route reads through the session client and filters by the session's org.
    "api.invoice.org_check": {"found": False, "fixed": True},

    # P09. app/api/refunds/route.ts:47
    #   const role = body.role ?? session.role;
    # Fixed: the role comes from the membership of the session only.
    "api.refunds.role_source": {"found": "body", "fixed": "session"},

    # P06. app/api/stripe/webhook/route.ts:12
    #   event = (await request.json()) as Stripe.Event;  (no Stripe-Signature check)
    # Fixed: stripe.webhooks.constructEvent on the raw body: HMAC-SHA256 over
    # "<t>.<raw body>" with a 300 second tolerance.
    "api.webhook.verify_signature": {"found": False, "fixed": True},

    # P07. app/api/stripe/webhook/route.ts:41
    #   await admin.from("payments").insert({...}) runs on every delivery of the same event id.
    # Fixed: record_payment stores the event id first; a second delivery changes nothing.
    "api.webhook.idempotent": {"found": False, "fixed": True},

    # Not planted, listed in the answer key. app/api/stripe/webhook/route.ts:21-48
    #   the found handler never reads session.payment_status and never compares
    #   session.amount_total with the invoice total.
    # Fixed: only payment_status "paid" is recorded, the amount must equal the invoice
    # total (400 otherwise), and checkout.session.async_payment_succeeded is handled too.
    "api.webhook.require_paid": {"found": False, "fixed": True},
    "api.webhook.check_amount": {"found": False, "fixed": True},
    "api.webhook.async_events": {"found": False, "fixed": True},

    # P10. app/api/cron/reminders/route.ts:9
    #   export async function GET() {  (no request argument, no secret compared)
    # Fixed: Authorization: Bearer <CRON_SECRET> is required.
    "api.cron.require_secret": {"found": False, "fixed": True},

    # P11. app/api/cron/reminders/route.ts:13-25
    #   the query has no limit and the loop awaits one email per invoice.
    # Fixed: at most 50 invoices per run. With six seed invoices a probe cannot see
    # the difference, which is why P11 stays "likely" in the report.
    "api.cron.batch_limit": {"found": None, "fixed": 50},

    # Part of the P11 fix, no line in sample-app/ (the found route keeps no record).
    # Fixed: sample-app-fixed/app/api/cron/reminders/route.ts leaves out customers with
    # no email address and writes last_reminder_attempt_at for every invoice it tries,
    # sent or not, then skips those for seven days. The stand-in has no clock, so in
    # "fixed" an invoice is tried once until /__reset.
    "api.cron.record_attempts": {"found": False, "fixed": True},

    # Control. app/api/health/route.ts:5 (public on purpose, returns no data).
    "api.health.public": {"found": True, "fixed": True},
}

VARIANTS = ("found", "fixed")


def resolve(variant, overrides=None):
    """Return {rule name: value} for one variant, with optional single-rule overrides."""
    if variant not in VARIANTS:
        raise ValueError("variant must be one of: " + ", ".join(VARIANTS))
    resolved = {name: entry[variant] for name, entry in RULES.items()}
    for name, value in (overrides or {}).items():
        if name not in resolved:
            raise KeyError("unknown rule: " + name)
        resolved[name] = value
    return resolved
