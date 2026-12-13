"""Static rules, part 1: fixture apps, row level security, secrets, the small readers.

fixtures/flawed is a tiny app with one example of each flaw, fixtures/clean is
the same app done correctly. They are written for these tests and differ in
shape from the sample app, so a rule that only works on the sample app's file
names fails here. The inline cases pin down the edges of each rule.
"""

import os
import unittest

import helpers
from helpers import run_rule
from fresh_eyes import sqlmodel
from fresh_eyes.inventory import take_inventory
from fresh_eyes.rules import RULES, Context, run_rules
from fresh_eyes.runlog import RunLog
from fresh_eyes.source import Source, blank, resolve_import, url_of_route

EXPECTED_IN_FLAWED = {
    "rls-policy-always-true": ("supabase/migrations/001_schema.sql", "likely"),
    "rls-not-enabled": ("supabase/migrations/001_schema.sql", "likely"),
    "rls-update-without-check": ("supabase/migrations/001_schema.sql", "likely"),
    "service-key-in-client": ("lib/db/admin.ts", "confirmed"),
    "secrets-committed": (".env", "confirmed"),
    "webhook-no-signature": ("app/api/hooks/stripe/route.ts", "likely"),
    "webhook-not-idempotent": ("app/api/hooks/stripe/route.ts", "likely"),
    "route-admin-client-no-org-check": ("app/api/notes/[id]/route.ts", "likely"),
    "role-from-request-body": ("app/api/admin/promote/route.ts", "likely"),
    "cron-no-secret": ("app/api/cron/digest/route.ts", "likely"),
    "unbounded-loop-no-timeout": ("app/api/cron/digest/route.ts", "likely"),
    "assistant-tool-not-scoped": ("lib/ai/tools.ts", "likely"),
    "no-rate-limit": ("app/api/chat/route.ts", "likely"),
    "float-money": ("lib/pricing.ts", "confirmed"),
    "stack-trace-in-response": ("app/api/export/route.ts", "confirmed"),
}


def hits_for(folder):
    log = RunLog()
    ctx = Context(take_inventory(os.path.join(helpers.FIXTURES, folder), log))
    hits = run_rules(ctx, log)
    errors = [e for e in log.entries if '"event":"error"' in e["body"]]
    return hits, errors


class FixtureApps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.flawed, cls.flawed_errors = hits_for("flawed")
        cls.clean, cls.clean_errors = hits_for("clean")

    def test_the_rules_are_the_fifteen_from_the_spec_in_order(self):
        self.assertEqual([rule for rule, _ in RULES], list(EXPECTED_IN_FLAWED))

    def test_no_rule_raised(self):
        self.assertEqual(self.flawed_errors, [])
        self.assertEqual(self.clean_errors, [])

    def test_each_rule_fires_exactly_once_on_the_flawed_app(self):
        for rule, (file, status) in EXPECTED_IN_FLAWED.items():
            with self.subTest(rule=rule):
                found = [h for h in self.flawed if h.rule == rule]
                self.assertEqual([(h.file, h.status) for h in found], [(file, status)])

    def test_no_rule_fires_on_the_clean_app(self):
        self.assertEqual([(h.rule, h.file, h.line) for h in self.clean], [])

    def test_hits_point_at_real_lines_and_explain_themselves(self):
        root = os.path.join(helpers.FIXTURES, "flawed")
        for hit in self.flawed:
            with open(os.path.join(root, hit.file), encoding="utf-8") as handle:
                count = len(handle.read().split("\n"))
            self.assertTrue(1 <= hit.line <= hit.end_line <= count, hit.rule)
            self.assertTrue(hit.how.endswith("."), hit.rule)


SCHEMA = """
create table members (org_id uuid, user_id uuid);
create table docs (id uuid primary key, org_id uuid not null, title text);
alter table members enable row level security;
alter table docs enable row level security;
"""
SCOPED = "org_id in (select org_id from members where user_id = auth.uid())"


def sql(policies, schema=SCHEMA):
    return {"db/001.sql": schema, "db/002.sql": policies}


class RlsPolicyAlwaysTrue(unittest.TestCase):
    RULE = "rls-policy-always-true"

    def test_fires_on_using_true(self):
        hits = run_rule(self.RULE, sql("create policy p on docs for select using (true);"))
        self.assertEqual(len(hits), 1)
        self.assertEqual((hits[0].file, hits[0].line, hits[0].status), ("db/002.sql", 1, "likely"))
        self.assertEqual(hits[0].params["table"], "docs")

    def test_fires_on_nested_parentheses_and_upper_case(self):
        text = 'CREATE POLICY "Read All" ON public.docs FOR SELECT TO authenticated USING ( ( TRUE ) );'
        self.assertEqual(len(run_rule(self.RULE, sql(text))), 1)

    def test_fires_on_signed_in_only_checks(self):
        text = "create policy p on docs for all using (auth.uid() is not null);"
        self.assertEqual(len(run_rule(self.RULE, sql(text))), 1)

    def test_fires_on_insert_with_check_true(self):
        self.assertEqual(len(run_rule(self.RULE, sql("create policy p on docs for insert with check (true);"))), 1)

    def test_silent_on_membership_condition(self):
        self.assertEqual(run_rule(self.RULE, sql(f"create policy p on docs for select using ({SCOPED});")), [])

    def test_silent_when_true_is_only_part_of_the_condition(self):
        text = f"create policy p on docs for select using (true and {SCOPED});"
        self.assertEqual(run_rule(self.RULE, sql(text)), [])

    def test_silent_on_a_table_without_an_organisation_column(self):
        schema = SCHEMA + "create table plans (id text, label text);\nalter table plans enable row level security;\n"
        self.assertEqual(run_rule(self.RULE, sql("create policy p on plans for select using (true);", schema)), [])

    def test_silent_when_the_policy_is_dropped_or_altered_later(self):
        dropped = "create policy p on docs for select using (true);\ndrop policy p on docs;"
        altered = f"create policy p on docs for select using (true);\nalter policy p on docs using ({SCOPED});"
        self.assertEqual(run_rule(self.RULE, sql(dropped)), [])
        self.assertEqual(run_rule(self.RULE, sql(altered)), [])

    def test_silent_on_commented_out_policy_and_true_inside_a_string(self):
        text = (f"-- create policy p on docs for select using (true);\n/* using (true) */\n"
                f"create policy q on docs for select using (title <> 'using (true)' and {SCOPED});")
        self.assertEqual(run_rule(self.RULE, sql(text)), [])


class RlsNotEnabled(unittest.TestCase):
    RULE = "rls-not-enabled"

    def test_fires_on_table_without_enable(self):
        hits = run_rule(self.RULE, {"db/001.sql": SCHEMA + "create table ledger (id uuid, org_id uuid);\n"})
        self.assertEqual([h.params["table"] for h in hits], ["ledger"])
        self.assertEqual(hits[0].status, "likely")

    def test_fires_when_rls_is_disabled_again(self):
        text = SCHEMA + "alter table docs disable row level security;\n"
        self.assertEqual([h.params["table"] for h in run_rule(self.RULE, {"db/001.sql": text})], ["docs"])

    def test_fires_when_the_enable_line_is_only_a_comment(self):
        text = SCHEMA + "create table ledger (id uuid, org_id uuid);\n-- alter table ledger enable row level security;\n"
        self.assertEqual(len(run_rule(self.RULE, {"db/001.sql": text})), 1)

    def test_silent_when_enabled_in_a_later_file_with_schema_prefix_and_quotes(self):
        files = {"db/001.sql": SCHEMA + 'create table public."ledger" (id uuid, org_id uuid);\n',
                 "db/009.sql": "ALTER TABLE ONLY public.ledger\n  ENABLE ROW LEVEL SECURITY;\n"}
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_silent_on_dropped_table(self):
        text = SCHEMA + "create table tmp (id uuid);\ndrop table tmp;\n"
        self.assertEqual(run_rule(self.RULE, {"db/001.sql": text}), [])


class RlsUpdateWithoutCheck(unittest.TestCase):
    RULE = "rls-update-without-check"

    def test_fires_on_with_check_true(self):
        hits = run_rule(self.RULE, sql(f"create policy p on docs for update using ({SCOPED}) with check (true);"))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].status, "likely")

    def test_fires_when_the_check_drops_the_organisation_column(self):
        text = f"create policy p on docs for update using ({SCOPED}) with check (title is not null);"
        self.assertEqual(len(run_rule(self.RULE, sql(text))), 1)

    def test_fires_on_for_all_policies_too(self):
        text = f"create policy p on docs for all using ({SCOPED}) with check (true);"
        self.assertEqual(len(run_rule(self.RULE, sql(text))), 1)

    def test_silent_when_with_check_is_missing_because_postgres_reuses_using(self):
        self.assertEqual(run_rule(self.RULE, sql(f"create policy p on docs for update using ({SCOPED});")), [])

    def test_silent_on_a_proper_with_check(self):
        text = f"create policy p on docs for update\n using ({SCOPED})\n with check ({SCOPED});"
        self.assertEqual(run_rule(self.RULE, sql(text)), [])

    def test_silent_on_select_and_insert_policies(self):
        text = (f"create policy a on docs for select using ({SCOPED});\n"
                f"create policy b on docs for insert with check ({SCOPED});")
        self.assertEqual(run_rule(self.RULE, sql(text)), [])


ADMIN = ('import { createClient } from "@supabase/supabase-js";\n'
         "export const admin = createClient(process.env.URL!, process.env.SUPABASE_SERVICE_ROLE_KEY!);\n")


class ServiceKeyInClient(unittest.TestCase):
    RULE = "service-key-in-client"

    def test_fires_on_next_public_variable_alone(self):
        files = {"lib/admin.ts": ADMIN.replace("SUPABASE_SERVICE_ROLE_KEY", "NEXT_PUBLIC_SERVICE_ROLE_KEY")}
        hits = run_rule(self.RULE, files)
        self.assertEqual([(h.file, h.line, h.status) for h in hits], [("lib/admin.ts", 2, "confirmed")])

    def test_fires_when_a_client_component_reaches_the_admin_module_through_another_file(self):
        files = {"lib/admin.ts": ADMIN,
                 "lib/team.ts": 'import { admin } from "./admin";\nexport const team = () => admin.from("m").select();\n',
                 "app/page.tsx": '"use client";\nimport { team } from "@/lib/team";\nexport default function P() { return null; }\n'}
        hits = run_rule(self.RULE, files)
        self.assertEqual(len(hits), 1)
        self.assertIn("app/page.tsx", hits[0].how)

    def test_silent_when_only_server_code_imports_it(self):
        files = {"lib/admin.ts": ADMIN,
                 "app/page.tsx": 'import { admin } from "@/lib/admin";\nexport default async function P() { return null; }\n',
                 "app/widget.tsx": '"use client";\nimport { useState } from "react";\nexport function W() { return null; }\n'}
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_silent_on_public_anon_key_in_client_code(self):
        files = {"lib/browser.ts": '"use client";\nexport const key = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;\n'}
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_use_client_in_a_comment_or_later_in_the_file_does_not_count(self):
        files = {"lib/admin.ts": ADMIN,
                 "app/page.tsx": '// "use client" was removed\nimport { admin } from "@/lib/admin";\nconst label = "use client";\n'}
        self.assertEqual(run_rule(self.RULE, files), [])


class SecretsCommitted(unittest.TestCase):
    RULE = "secrets-committed"

    def test_fires_on_env_file_and_masks_values(self):
        files = {".env.local": "A_URL=https://x.invalid\nSTRIPE_SECRET_KEY=sk_test_FAKE_0000000000\nMAIL_API_KEY=abcdef123456\n"}
        hits = run_rule(self.RULE, files)
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].highlight, [2, 3])
        self.assertEqual(hits[0].status, "confirmed")
        self.assertNotIn("0000000000", " ".join(hits[0].masked.values()))
        self.assertIn("STRIPE_SECRET_KEY", hits[0].how)

    def test_fires_on_a_key_written_in_source_code(self):
        files = {"lib/pay.ts": 'const stripe = new Stripe("sk_live_FAKE_FAKE_FAKE_1234");\n'}
        hits = run_rule(self.RULE, files)
        self.assertEqual([(h.file, h.line) for h in hits], [("lib/pay.ts", 1)])
        self.assertNotIn("FAKEFAKEFAKE1234", " ".join(hits[0].masked.values()))

    def test_silent_on_example_files_placeholders_and_public_keys(self):
        files = {".env.example": "STRIPE_SECRET_KEY=sk_test_xxx\n",
                 ".env": ("STRIPE_SECRET_KEY=\nAPI_TOKEN=your-token-here\nDB_PASSWORD=<ask the team>\n"
                          "NEXT_PUBLIC_SUPABASE_ANON_KEY=abc123abc123\nNEXT_PUBLIC_STRIPE_PUBLISHABLE_KEY=pk_test_123456789\n")}
        self.assertEqual(run_rule(self.RULE, files), [])

    def test_silent_on_env_reads_in_code(self):
        files = {"lib/pay.ts": "const stripe = new Stripe(process.env.STRIPE_SECRET_KEY!);\n"}
        self.assertEqual(run_rule(self.RULE, files), [])


class Readers(unittest.TestCase):
    def test_blank_keeps_offsets_and_line_breaks(self):
        text = 'const a = "x // not a comment"; // real\n/* block\n   two */ const b = `t ${a}`;\n'
        self.assertEqual(len(blank(text)), len(text))
        self.assertEqual(blank(text).count("\n"), text.count("\n"))
        self.assertIn("not a comment", blank(text))
        self.assertNotIn("real", blank(text))
        self.assertNotIn("not a comment", blank(text, strings=True))

    def test_handlers_are_found_for_both_export_styles(self):
        src = Source("app/api/x/route.ts",
                     "export async function GET(req: Request) {\n  return 1;\n}\n"
                     "export const POST = async (req: Request) => {\n  return 2;\n};\n")
        self.assertEqual([h[0] for h in src.handlers()], ["GET", "POST"])

    def test_imports_resolve_aliases_and_relative_paths(self):
        paths = ["lib/a.ts", "lib/b/index.ts", "app/page.tsx", "src/lib/c.ts"]
        self.assertEqual(resolve_import("@/lib/a", "app/page.tsx", paths), "lib/a.ts")
        self.assertEqual(resolve_import("../lib/b", "app/page.tsx", paths), "lib/b/index.ts")
        self.assertEqual(resolve_import("@/lib/c", "app/page.tsx", paths), "src/lib/c.ts")
        self.assertIsNone(resolve_import("react", "app/page.tsx", paths))

    def test_type_only_imports_are_not_followed(self):
        src = Source("a.ts", 'import type { Role } from "./session";\nimport { admin } from "./admin";\n')
        self.assertEqual([spec for spec, _, _ in src.imports()], ["./admin"])

    def test_route_urls_drop_route_groups(self):
        self.assertEqual(url_of_route("app/(admin)/api/cron/x/route.ts"), "/api/cron/x")

    def test_sql_statements_split_outside_strings_and_dollar_quotes(self):
        text = ("create table a (x text default ';');\n"
                "create function f() returns void as $$ begin perform 1; end; $$ language plpgsql;\n"
                "create table b (y int);\n")
        model = sqlmodel.load([("s.sql", text)])
        self.assertEqual(sorted(model.tables), ["a", "b"])
        self.assertIn("f", model.functions)

    def test_policy_parts_are_read(self):
        text = SCHEMA + ('create policy "My Policy" on public.docs as permissive for update to authenticated, service_role\n'
                         "  using (org_id = (select 1))\n  with check ((org_id = (select 1)));\n")
        policy = sqlmodel.load([("s.sql", text)]).policies[0]
        self.assertEqual((policy.name, policy.table, policy.command), ("My Policy", "docs", "update"))
        self.assertEqual(policy.roles, ["authenticated", "service_role"])
        self.assertEqual(sqlmodel.normalise_expr(policy.check), "org_id = (select 1)")
        self.assertEqual((policy.line, policy.using_line, policy.check_line), (6, 7, 8))

    def test_unique_columns_are_recognised(self):
        text = "create table p (id uuid primary key, ev text unique, other text);\ncreate unique index on p (other);\n"
        model = sqlmodel.load([("s.sql", text)])
        self.assertTrue(sqlmodel.has_unique(model, "p", "ev"))
        self.assertTrue(sqlmodel.has_unique(model, "p", "id"))
        self.assertTrue(sqlmodel.has_unique(model, "p", "other"))
        self.assertFalse(sqlmodel.has_unique(model, "p", "missing"))


if __name__ == "__main__":
    unittest.main()
