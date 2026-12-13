"""Static rules, part 2: routes, webhooks, the assistant, money and error handling.

Each class holds at least one case that must fire and one that must not.
"""

import math
import unittest

import helpers  # noqa: F401  (sets up the import path)
from helpers import run_rule
from fresh_eyes.rules.money import find_example

ADMIN = ('import { createClient } from "@supabase/supabase-js";\n'
         "export const admin = createClient(process.env.URL!, process.env.SUPABASE_SERVICE_ROLE_KEY!);\n")


def webhook(body, imports=""):
    return {"app/api/pay/route.ts": imports + "export async function POST(req: Request) {\n" + body + "\n}\n"}


class WebhookNoSignature(unittest.TestCase):
    RULE = "webhook-no-signature"
    ACT = ('  if (event.type === "checkout.session.completed") { await db.from("payments").insert({ a: 1 }); }\n'
           "  return Response.json({ ok: true });")
    VIA_HELPER = ('  const raw = await req.text();\n'
                  '  if (!verifySignature(raw, req.headers.get("stripe-signature"))) return new Response("no", { status: 400 });\n'
                  "  const event = JSON.parse(raw);\n")

    def test_fires_when_the_body_is_parsed_and_used(self):
        hits = run_rule(self.RULE, webhook("  const event = await req.json();\n" + self.ACT))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].status, "likely")
        self.assertEqual(hits[0].highlight, [2])

    def test_fires_when_the_header_is_read_but_never_verified(self):
        body = ('  const sig = req.headers.get("stripe-signature");\n'
                '  if (!sig) return new Response("no", { status: 400 });\n'
                "  const event = await req.json();\n" + self.ACT)
        hits = run_rule(self.RULE, webhook(body))
        self.assertEqual(len(hits), 1)
        self.assertIn("never checks it", hits[0].how)

    def test_fires_when_verification_is_only_in_a_comment(self):
        body = "  // TODO: stripe.webhooks.constructEvent(body, sig, secret)\n  const event = await req.json();\n" + self.ACT
        self.assertEqual(len(run_rule(self.RULE, webhook(body))), 1)

    def test_fires_when_the_local_helper_does_not_verify_anything(self):
        files = webhook(self.VIA_HELPER + self.ACT, 'import { verifySignature } from "@/lib/sig";\n')
        files["lib/sig.ts"] = "export function verifySignature(raw: string, header: string | null) { return Boolean(header); }\n"
        self.assertEqual(len(run_rule(self.RULE, files)), 1)

    def test_silent_with_construct_event(self):
        body = ('  const event = stripe.webhooks.constructEvent(await req.text(), '
                'req.headers.get("stripe-signature")!, process.env.WH!);\n' + self.ACT)
        self.assertEqual(run_rule(self.RULE, webhook(body)), [])

    def test_silent_with_own_hmac_comparison(self):
        body = ('  const raw = await req.text();\n'
                '  const mac = createHmac("sha256", process.env.WH!).update(raw).digest("hex");\n'
                '  if (!timingSafeEqual(Buffer.from(mac), Buffer.from(req.headers.get("stripe-signature") ?? ""))) '
                'return new Response("no", { status: 400 });\n'
                "  const event = JSON.parse(raw);\n" + self.ACT)
        self.assertEqual(run_rule(self.RULE, webhook(body)), [])

    def test_silent_with_a_local_helper_that_really_verifies(self):
        files = webhook(self.VIA_HELPER + self.ACT, 'import { verifySignature } from "@/lib/sig";\n')
        files["lib/sig.ts"] = ('import { createHmac, timingSafeEqual } from "node:crypto";\n'
                               "export function verifySignature(raw: string, header: string | null) {\n"
                               '  return timingSafeEqual(Buffer.from(createHmac("sha256", "k").update(raw).digest("hex")), Buffer.from(header ?? ""));\n}\n')
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_silent_on_a_public_route_that_is_not_a_payment_webhook(self):
        files = {"app/api/health/route.ts": '// Public on purpose.\nexport async function POST() {\n  return Response.json({ status: "ok" });\n}\n'}
        self.assertEqual(run_rule(self.RULE, files), [])


class WebhookNotIdempotent(unittest.TestCase):
    RULE = "webhook-not-idempotent"
    HEAD = '  const event = stripe.webhooks.constructEvent(await req.text(), req.headers.get("stripe-signature")!, "s");\n'
    RPC = HEAD + '  await db.rpc("record_payment", { p_event: event.id });\n  return Response.json({});'

    def test_fires_on_plain_insert_even_when_the_event_id_is_stored(self):
        body = self.HEAD + ('  await db.from("payments").insert({ invoice_id: event.data.object.id, stripe_event_id: event.id });\n'
                            "  return Response.json({});")
        files = webhook(body)
        files["db/001.sql"] = "create table payments (id uuid primary key, invoice_id text, stripe_event_id text);\n"
        hits = run_rule(self.RULE, files)
        self.assertEqual(len(hits), 1)
        self.assertIn("not unique", hits[0].how)

    def test_fires_when_the_sql_function_behind_an_rpc_has_no_guard(self):
        files = webhook(self.RPC)
        files["db/001.sql"] = ("create function record_payment(p_event text) returns text language plpgsql as $$\nbegin\n"
                               "  insert into payments (event) values (p_event);\n  return 'ok';\nend;\n$$;\n")
        self.assertEqual(len(run_rule(self.RULE, files)), 1)

    def test_silent_when_the_sql_function_behind_an_rpc_refuses_repeats(self):
        files = webhook(self.RPC)
        files["db/001.sql"] = ("create function record_payment(p_event text) returns text language plpgsql as $$\nbegin\n"
                               "  insert into events (id) values (p_event) on conflict (id) do nothing;\n"
                               "  if not found then return 'duplicate'; end if;\n  return 'ok';\nend;\n$$;\n")
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_silent_with_lookup_by_event_id(self):
        body = self.HEAD + ('  const { data: seen } = await db.from("payments").select("id").eq("stripe_event_id", event.id).maybeSingle();\n'
                            "  if (seen) return Response.json({});\n"
                            '  await db.from("payments").insert({ stripe_event_id: event.id });\n  return Response.json({});')
        self.assertEqual(run_rule(self.RULE, webhook(body)), [])

    def test_silent_with_upsert_on_conflict(self):
        body = self.HEAD + ('  await db.from("payments").upsert({ stripe_event_id: event.id }, { onConflict: "stripe_event_id" });\n'
                            "  return Response.json({});")
        self.assertEqual(run_rule(self.RULE, webhook(body)), [])

    def test_silent_when_the_column_is_unique_and_the_error_is_checked(self):
        body = self.HEAD + ('  const { error } = await db.from("payments").insert({ stripe_event_id: event.id });\n'
                            "  if (error) return Response.json({ duplicate: true });\n  return Response.json({});")
        files = webhook(body)
        files["db/001.sql"] = "create table payments (id uuid primary key, stripe_event_id text unique);\n"
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_silent_on_a_webhook_that_writes_nothing(self):
        body = self.HEAD + "  console.log(event.type);\n  return Response.json({});"
        self.assertEqual(run_rule(self.RULE, webhook(body)), [])


def route(path, body):
    return {"lib/admin.ts": ADMIN,
            "lib/session.ts": "export async function getSession() { return { orgId: 'o', role: 'staff' }; }\n",
            path: 'import { admin } from "@/lib/admin";\nimport { getSession } from "@/lib/session";\n' + body}


class RouteAdminClientNoOrgCheck(unittest.TestCase):
    RULE = "route-admin-client-no-org-check"
    PATH = "app/api/docs/[id]/route.ts"
    SCOPED_GET = ('export async function GET(req: Request, { params }: any) {\n  const s = await getSession();\n'
                  '  const { data } = await admin.from("docs").select("*").eq("id", params.id).eq("org_id", s.orgId).single();\n'
                  "  return Response.json(data);\n}\n")

    def test_fires_when_signed_in_is_the_only_check(self):
        body = ('export async function GET(req: Request, { params }: any) {\n  const session = await getSession();\n'
                '  if (!session) return new Response("", { status: 401 });\n'
                '  const { data } = await admin.from("docs").select("*").eq("id", params.id).single();\n'
                "  return Response.json(data);\n}\n")
        hits = run_rule(self.RULE, route(self.PATH, body))
        self.assertEqual([(h.file, h.line, h.status) for h in hits], [(self.PATH, 6, "likely")])
        self.assertIn("signed in", hits[0].how)

    def test_fires_only_for_the_handler_that_lacks_the_check(self):
        body = self.SCOPED_GET + ('export async function DELETE(req: Request, { params }: any) {\n'
                                  '  await admin.from("docs").delete().eq("id", params.id);\n  return Response.json({});\n}\n')
        hits = run_rule(self.RULE, route(self.PATH, body))
        self.assertEqual([h.data["method"] for h in hits], ["DELETE"])

    def test_silent_with_org_filter_in_the_query(self):
        self.assertEqual(run_rule(self.RULE, route(self.PATH, self.SCOPED_GET)), [])

    def test_silent_when_the_row_is_compared_after_loading(self):
        body = ('export async function GET(req: Request, { params }: any) {\n  const s = await getSession();\n'
                '  const { data } = await admin.from("docs").select("*").eq("id", params.id).single();\n'
                '  if (!data || data.org_id !== s.orgId) return new Response("", { status: 404 });\n'
                "  return Response.json(data);\n}\n")
        self.assertEqual(run_rule(self.RULE, route(self.PATH, body)), [])

    def test_silent_when_the_route_uses_the_user_scoped_client(self):
        files = {"lib/server.ts": "export const db = () => createClient(process.env.URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!);\n",
                 self.PATH: ('import { db } from "@/lib/server";\nexport async function GET(req: Request, { params }: any) {\n'
                             '  const { data } = await db().from("docs").select("*").eq("id", params.id).single();\n'
                             "  return Response.json(data);\n}\n")}
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_silent_on_webhook_and_cron_routes_which_have_no_signed_in_user(self):
        hook = ('export async function POST(req: Request) {\n'
                '  const event = stripe.webhooks.constructEvent(await req.text(), req.headers.get("stripe-signature")!, "s");\n'
                '  await admin.from("payments").insert({ id: event.id });\n  return Response.json({});\n}\n')
        cron = 'export async function GET() {\n  await admin.from("docs").select("id").limit(5);\n  return Response.json({});\n}\n'
        self.assertEqual(run_rule(self.RULE, route("app/api/stripe/route.ts", hook)), [])
        self.assertEqual(run_rule(self.RULE, route("app/api/cron/tidy/route.ts", cron)), [])


class RoleFromRequestBody(unittest.TestCase):
    RULE = "role-from-request-body"
    PATH = "app/api/refunds/route.ts"

    def run_body(self, body):
        return run_rule(self.RULE, {self.PATH: "export async function POST(req: Request) {\n" + body + "\n}\n"})

    def test_fires_on_destructured_role(self):
        hits = self.run_body('  const { amount, role } = await req.json();\n'
                             '  if (role !== "owner") return new Response("", { status: 403 });\n'
                             "  return Response.json({ amount });")
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0].line, hits[0].end_line, hits[0].status), (2, 3, "likely"))

    def test_fires_through_a_schema_parse_and_a_fallback(self):
        hits = self.run_body("  let json: unknown;\n  json = await req.json();\n  const parsed = schema.safeParse(json);\n"
                             "  const body = parsed.data;\n  const role = body.role ?? session.role;\n"
                             '  if (role !== "owner") return new Response("", { status: 403 });\n  return Response.json({});')
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].highlight, [6, 7])

    def test_fires_on_direct_property_comparison(self):
        hits = self.run_body("  const body = await req.json();\n  if (body.isAdmin === true) { await wipe(); }\n  return Response.json({});")
        self.assertEqual(len(hits), 1)

    def test_silent_when_the_role_comes_from_the_session(self):
        hits = self.run_body("  const body = await req.json();\n  const session = await getSession();\n"
                             '  if (session.role !== "owner") return new Response("", { status: 403 });\n'
                             "  return Response.json({ a: body.amount });")
        self.assertEqual(hits, [])

    def test_silent_when_the_body_role_is_data_and_not_a_decision(self):
        hits = self.run_body("  const { userId, role } = await req.json();\n  const me = await getMember();\n"
                             '  if (me.role !== "owner") return new Response("", { status: 403 });\n'
                             '  await db.from("members").update({ role: role }).eq("user_id", userId);\n  return Response.json({});')
        self.assertEqual(hits, [])

    def test_silent_when_a_database_row_looked_up_with_the_body_has_a_role(self):
        hits = self.run_body("  const body = await req.json();\n"
                             '  const { data: member } = await db.from("members").select("role").eq("user_id", body.userId).single();\n'
                             '  if (member.role !== "owner") return new Response("", { status: 403 });\n  return Response.json({});')
        self.assertEqual(hits, [])


class CronNoSecret(unittest.TestCase):
    RULE = "cron-no-secret"
    PATH = "app/api/cron/tidy/route.ts"
    OPEN = "export async function GET() {\n  await tidy();\n  return Response.json({});\n}\n"

    def test_fires_without_any_check(self):
        hits = run_rule(self.RULE, {self.PATH: self.OPEN})
        self.assertEqual([(h.line, h.status) for h in hits], [(1, "likely")])

    def test_fires_on_a_route_named_in_vercel_json(self):
        files = {"vercel.json": '{ "crons": [{ "path": "/api/nightly", "schedule": "0 3 * * *" }] }\n',
                 "app/api/nightly/route.ts": self.OPEN}
        self.assertEqual(len(run_rule(self.RULE, files)), 1)

    def test_fires_when_the_header_is_read_but_compared_with_nothing(self):
        text = ('export async function GET(req: Request) {\n  console.log(req.headers.get("authorization"));\n'
                "  await tidy();\n  return Response.json({});\n}\n")
        self.assertEqual(len(run_rule(self.RULE, {self.PATH: text})), 1)

    def test_silent_with_inline_secret_check(self):
        text = ('export async function GET(req: Request) {\n'
                '  if (req.headers.get("authorization") !== `Bearer ${process.env.CRON_SECRET}`) return new Response("", { status: 401 });\n'
                "  await tidy();\n  return Response.json({});\n}\n")
        self.assertEqual(run_rule(self.RULE, {self.PATH: text}), [])

    def test_silent_with_check_in_a_helper_function(self):
        text = ('function allowed(req: Request) {\n  const secret = process.env.CRON_SECRET;\n'
                '  return Boolean(secret) && req.headers.get("authorization") === "Bearer " + secret;\n}\n'
                'export async function GET(req: Request) {\n  if (!allowed(req)) return new Response("", { status: 401 });\n'
                "  await tidy();\n  return Response.json({});\n}\n")
        self.assertEqual(run_rule(self.RULE, {self.PATH: text}), [])

    def test_silent_on_routes_that_are_not_scheduled_jobs(self):
        files = {"app/api/health/route.ts": "export async function GET() {\n  return Response.json({ status: 'ok' });\n}\n"}
        self.assertEqual(run_rule(self.RULE, files), [])


class UnboundedLoopNoTimeout(unittest.TestCase):
    RULE = "unbounded-loop-no-timeout"
    PATH = "app/api/cron/remind/route.ts"
    LOOP = "  for (const invoice of invoices ?? []) {\n    await send(invoice);\n  }\n  return Response.json({});\n}\n"

    def test_fires_on_for_of_with_await_over_an_unlimited_query(self):
        text = ('export async function GET() {\n  const { data: invoices } = await db\n    .from("invoices")\n'
                '    .select("id")\n    .eq("status", "sent");\n' + self.LOOP)
        hits = run_rule(self.RULE, {self.PATH: text})
        self.assertEqual([(h.line, h.end_line, h.status) for h in hits], [(2, 6, "likely")])

    def test_fires_on_promise_all_map(self):
        text = ('export async function GET() {\n  const { data } = await db.from("contacts").select("email");\n'
                "  await Promise.all((data ?? []).map(async (c) => { await send(c); }));\n  return Response.json({});\n}\n")
        self.assertEqual(len(run_rule(self.RULE, {self.PATH: text})), 1)

    def test_silent_with_limit(self):
        text = 'export async function GET() {\n  const { data: invoices } = await db.from("invoices").select("id").limit(50);\n' + self.LOOP
        self.assertEqual(run_rule(self.RULE, {self.PATH: text}), [])

    def test_silent_with_a_time_budget(self):
        text = ('export const maxDuration = 60;\nexport async function GET() {\n'
                '  const { data: invoices } = await db.from("invoices").select("id");\n' + self.LOOP)
        self.assertEqual(run_rule(self.RULE, {self.PATH: text}), [])

    def test_silent_when_the_query_is_limited_to_one_organisation(self):
        text = ('export async function load(orgId: string) {\n'
                '  const { data: invoices } = await db.from("invoices").select("id").eq("org_id", orgId);\n' + self.LOOP)
        self.assertEqual(run_rule(self.RULE, {"lib/team.ts": text}), [])

    def test_silent_when_the_loop_does_no_slow_work(self):
        text = ('export async function GET() {\n  const { data: invoices } = await db.from("invoices").select("id");\n'
                "  for (const invoice of invoices ?? []) {\n    total += invoice.total;\n  }\n  return Response.json({});\n}\n")
        self.assertEqual(run_rule(self.RULE, {self.PATH: text}), [])


class AssistantToolNotScoped(unittest.TestCase):
    RULE = "assistant-tool-not-scoped"
    SQL = {"db/001.sql": "create table invoices (id text, org_id text);\ncreate table plans (id text, label text);\n"}

    def files(self, body):
        text = ('export const toolDefinitions = [{ name: "lookup_invoice", description: "x", parameters: {} }];\n'
                "async function lookupInvoice(ctx: Ctx, args: { id: string }) {\n" + body + "\n}\n"
                "export async function runTool(ctx: Ctx, name: string, args: any) {\n  switch (name) {\n"
                '    case "lookup_invoice":\n      return lookupInvoice(ctx, args);\n  }\n}\n')
        return dict(self.SQL, **{"lib/assistant/tools.ts": text})

    def test_fires_on_lookup_by_id_only_and_names_the_declared_tool(self):
        hits = run_rule(self.RULE, self.files('  const { data } = await db\n    .from("invoices")\n    .select("*")\n'
                                              '    .eq("id", args.id)\n    .maybeSingle();\n  return data;'))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].data["tool"], "lookup_invoice")
        self.assertEqual((hits[0].line, hits[0].end_line, hits[0].status), (4, 7, "likely"))

    def test_silent_with_org_filter(self):
        body = '  const { data } = await db.from("invoices").select("*").eq("id", args.id).eq("org_id", ctx.orgId).maybeSingle();\n  return data;'
        self.assertEqual(run_rule(self.RULE, self.files(body)), [])

    def test_silent_when_the_row_is_compared_before_returning(self):
        body = ('  const { data } = await db.from("invoices").select("*").eq("id", args.id).maybeSingle();\n'
                "  if (!data || data.org_id !== ctx.orgId) return null;\n  return data;")
        self.assertEqual(run_rule(self.RULE, self.files(body)), [])

    def test_silent_on_a_table_without_an_organisation_column(self):
        body = '  const { data } = await db.from("plans").select("*").eq("id", args.id).maybeSingle();\n  return data;'
        self.assertEqual(run_rule(self.RULE, self.files(body)), [])

    def test_silent_on_files_that_are_not_assistant_tools(self):
        files = dict(self.SQL, **{"lib/reports.ts": ('export async function all() {\n'
                                                      '  const { data } = await db.from("invoices").select("*");\n  return data;\n}\n')})
        self.assertEqual(run_rule(self.RULE, files), [])


class NoRateLimit(unittest.TestCase):
    RULE = "no-rate-limit"
    RUN = ('export async function run(messages: any[]) {\n'
           '  const r = await fetch(process.env.MODEL_URL!, { method: "POST", body: JSON.stringify({ messages, tools: [] }) });\n'
           "  return r.json();\n}\n")
    ROUTE = ('import { run } from "@/lib/assistant/run";\nexport async function POST(req: Request) {\n'
             "  const { message } = await req.json();\n  return Response.json(await run([message]));\n}\n")

    def test_fires_when_the_model_is_called_through_an_imported_module(self):
        hits = run_rule(self.RULE, {"lib/assistant/run.ts": self.RUN, "app/api/assistant/route.ts": self.ROUTE})
        self.assertEqual([(h.file, h.line, h.status) for h in hits], [("app/api/assistant/route.ts", 2, "likely")])

    def test_a_comment_about_rate_limits_is_not_a_limiter(self):
        text = "// TODO: add a rate limit here\n" + self.ROUTE
        self.assertEqual(len(run_rule(self.RULE, {"lib/assistant/run.ts": self.RUN, "app/api/assistant/route.ts": text})), 1)

    def test_silent_with_a_limiter_in_the_route(self):
        text = self.ROUTE.replace("  const { message }",
                                  '  if (!(await ratelimit.limit(ip)).success) return new Response("", { status: 429 });\n  const { message }')
        self.assertEqual(run_rule(self.RULE, {"lib/assistant/run.ts": self.RUN, "app/api/assistant/route.ts": text}), [])

    def test_silent_with_a_limiter_in_middleware(self):
        files = {"lib/assistant/run.ts": self.RUN, "app/api/assistant/route.ts": self.ROUTE,
                 "middleware.ts": 'import { Ratelimit } from "@upstash/ratelimit";\nexport async function middleware() {}\n'}
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_silent_on_routes_that_do_not_call_a_model(self):
        files = {"app/api/jobs/route.ts": "export async function GET() {\n  return Response.json([]);\n}\n"}
        self.assertEqual(run_rule(self.RULE, files), [])


class FloatMoney(unittest.TestCase):
    RULE = "float-money"

    def test_fires_with_a_computed_example_that_really_differs(self):
        text = ("function round2(v: number) { return Math.round(v * 100) / 100; }\n"
                "export function total(amount: number) {\n  return round2(amount * 1.21);\n}\n")
        hits = run_rule(self.RULE, {"lib/totals.ts": text})
        self.assertEqual([(h.line, h.status) for h in hits], [(3, "confirmed")])
        example = hits[0].data["example"]
        cents = example["cents"]
        # Recomputed here independently: the float path the code takes, and exact integer arithmetic.
        float_cents = math.floor((cents / 100) * 1.21 * 100 + 0.5)
        exact_cents = (cents * 121 * 2 + 100) // 200
        self.assertEqual(float_cents, example["float_cents"])
        self.assertEqual(exact_cents, example["exact_cents"])
        self.assertEqual(abs(float_cents - exact_cents), 1)
        self.assertIn(f"{cents // 100}.{cents % 100:02d}", hits[0].how)
        self.assertIn("Computed for this report", hits[0].how)
        self.assertEqual(hits[0].notes, [], "the computation is in the how text; repeating it as a note doubles it")

    def test_known_example_for_1_21(self):
        example = find_example("1.21", in_cents=False, mode="round100")
        self.assertEqual((example["cents"], example["float_cents"], example["exact_cents"]), (350, 423, 424))
        self.assertEqual(example["product"], repr(3.5 * 1.21))
        self.assertEqual(example["product"], "4.234999999999999")

    def test_fires_with_named_rate_and_to_fixed(self):
        text = "const VAT = 0.07;\nexport const gross = (price: number) => (price * (1 + VAT)).toFixed(2);\n"
        hits = run_rule(self.RULE, {"lib/p.ts": text})
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].params["multiplier"], "1.07")

    def test_silent_when_no_amount_can_round_differently(self):
        # 20% of whole cents never lands on half a cent, and doubling is exact.
        self.assertIsNone(find_example("1.2", in_cents=False))
        text = ("export const a = (price: number) => (price * 1.2).toFixed(2);\n"
                "export const b = (amount: number) => amount * 2.0;\n")
        self.assertEqual(run_rule(self.RULE, {"lib/p.ts": text}), [])

    def test_silent_on_integer_cent_arithmetic(self):
        text = ("export function taxCents(subtotalCents: number) {\n"
                "  return Math.floor((2 * subtotalCents * 2100 + 10000) / 20000);\n}\n")
        self.assertEqual(run_rule(self.RULE, {"lib/p.ts": text}), [])

    def test_silent_on_multiplications_that_are_not_money(self):
        text = "export const w = (width: number) => width * 1.21;\nconst opacity = ratio * 0.5;\n"
        self.assertEqual(run_rule(self.RULE, {"lib/ui.ts": text}), [])


class StackTraceInResponse(unittest.TestCase):
    RULE = "stack-trace-in-response"

    def test_fires_on_stack_in_json_response(self):
        text = ("export async function GET() {\n  try { await f(); } catch (e: any) {\n"
                "    return NextResponse.json({ error: e.message, stack: e.stack }, { status: 500 });\n  }\n}\n")
        hits = run_rule(self.RULE, {"app/api/x/route.ts": text})
        self.assertEqual([(h.line, h.status) for h in hits], [(3, "confirmed")])

    def test_fires_on_multi_line_response_call(self):
        text = ("export async function GET() {\n  try { await f(); } catch (err: any) {\n    return new Response(\n"
                "      JSON.stringify({\n        trace: err?.stack,\n      }),\n    );\n  }\n}\n")
        self.assertEqual([h.line for h in run_rule(self.RULE, {"app/api/x/route.ts": text})], [5])

    def test_silent_when_the_stack_is_only_logged(self):
        text = ("export async function GET() {\n  try { await f(); } catch (e: any) {\n    console.error(e.stack);\n"
                "    logger.error({ stack: e.stack });\n"
                "    return NextResponse.json({ error: 'Something went wrong' }, { status: 500 });\n  }\n}\n")
        self.assertEqual(run_rule(self.RULE, {"app/api/x/route.ts": text}), [])

    def test_silent_on_the_word_stack_in_text_or_comments(self):
        text = ("export async function GET() {\n  // never return e.stack\n"
                "  return NextResponse.json({ hint: 'check the e.stack value', stack: 'next' });\n}\n")
        self.assertEqual(run_rule(self.RULE, {"app/api/x/route.ts": text}), [])


if __name__ == "__main__":
    unittest.main()
