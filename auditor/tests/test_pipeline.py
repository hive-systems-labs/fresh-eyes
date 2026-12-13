"""The whole pipeline: answer key, honest statuses, re-test, determinism, schema, robustness.

The sample app, the stand-in and the eval cases belong to another part of the
repository. Tests that need them are skipped with a message when they are
missing; the other tests run on the auditor's own fixtures.
"""

import json
import os
import re
import shutil
import socket
import tempfile
import unittest

import helpers
from helpers import audit_argv, run_cli
from schema_check import validate_report
from fresh_eyes.audit import sort_key
from fresh_eyes.runlog import verify_file

NEED_SAMPLE = unittest.skipUnless(helpers.have_sample() and helpers.have_standin(),
                                  "sample-app, sample-app-fixed, standin, audit or evals are not all there yet")

# key -> (rule, severity, status with probes, status without probes, file)
ANSWER_KEY = {
    "P01": ("rls-policy-always-true", "critical", "confirmed", "likely", "supabase/migrations/0002_policies.sql"),
    "P02": ("rls-not-enabled", "critical", "confirmed", "likely", "supabase/migrations/0001_init.sql"),
    "P03": ("rls-update-without-check", "high", "confirmed", "likely", "supabase/migrations/0002_policies.sql"),
    "P04": ("service-key-in-client", "critical", "confirmed", "confirmed", "lib/supabase/admin.ts"),
    "P05": ("secrets-committed", "high", "confirmed", "confirmed", ".env.local"),
    "P06": ("webhook-no-signature", "critical", "confirmed", "likely", "app/api/stripe/webhook/route.ts"),
    "P07": ("webhook-not-idempotent", "high", "confirmed", "likely", "app/api/stripe/webhook/route.ts"),
    "P08": ("route-admin-client-no-org-check", "critical", "confirmed", "likely", "app/api/invoices/[id]/route.ts"),
    "P09": ("role-from-request-body", "high", "confirmed", "likely", "app/api/refunds/route.ts"),
    "P10": ("cron-no-secret", "medium", "confirmed", "likely", "app/api/cron/reminders/route.ts"),
    "P11": ("unbounded-loop-no-timeout", "medium", "likely", "likely", "app/api/cron/reminders/route.ts"),
    "P12": ("assistant-tool-not-scoped", "high", "likely", "likely", "lib/assistant/tools.ts"),
    "P13": ("no-rate-limit", "medium", "likely", "likely", "app/api/assistant/route.ts"),
    "P14": ("float-money", "medium", "confirmed", "confirmed", "lib/billing/totals.ts"),
    "P15": ("stack-trace-in-response", "low", "confirmed", "confirmed", "app/api/jobs/route.ts"),
    "P16": ("assistant-eval-regression", "high", "confirmed", "confirmed", "lib/assistant/run.ts"),
}
PROBE_KEYS = ("P01", "P02", "P03", "P06", "P07", "P08", "P09", "P10")
BANNED = ("cutting-edge", "revolutionary", "seamless", "unlock", "leverage", "world-class", "robust")
FILES = ("report-{}.json", "report-{}.js", "report-{}.md", "report-{}.md.js", "runlog-{}.jsonl", "runlog-{}.js")

STATE = {}


def load(folder, label):
    with open(os.path.join(folder, f"report-{label}.json"), encoding="utf-8") as handle:
        return json.load(handle)


def planted(report):
    return {f["key"]: f for f in report["findings"] if f["rule"] != "coverage-not-inspected"}


def setUpModule():
    if not (helpers.have_sample() and helpers.have_standin()):
        return
    tmp = tempfile.mkdtemp(prefix="fresh-eyes-test-")
    STATE["tmp"] = tmp
    for name in ("a", "b", "static", "down", "mixed", "codeonly"):
        os.makedirs(os.path.join(tmp, name, "data"))
    # every run writes to a folder called "data", so the reproduce command is the same in each
    out = lambda name: os.path.join(tmp, name, "data")  # noqa: E731

    server, thread = helpers.start_standin("found")
    try:
        base = f"http://127.0.0.1:{server.port}"
        for name in ("a", "b"):
            STATE[f"found_{name}"] = run_cli(audit_argv("sample-app", "found", out(name), base_url=base), cwd=helpers.ROOT)
        # fixed code, flawed behaviour: only the probes can see it
        STATE["mixed"] = run_cli(audit_argv("sample-app-fixed", "mixed", out("mixed"), base_url=base, versions="v2,v3"), cwd=helpers.ROOT)
    finally:
        helpers.stop_standin(server, thread)

    server, thread = helpers.start_standin("fixed")
    try:
        base = f"http://127.0.0.1:{server.port}"
        for name in ("a", "b"):
            STATE[f"fixed_{name}"] = run_cli(
                audit_argv("sample-app-fixed", "fixed", out(name), base_url=base, versions="v2,v3",
                           previous=os.path.join(out(name), "report-found.json")), cwd=helpers.ROOT)
    finally:
        helpers.stop_standin(server, thread)

    STATE["static"] = run_cli(audit_argv("sample-app", "found", out("static")), cwd=helpers.ROOT)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        closed_port = sock.getsockname()[1]
    STATE["down_url"] = f"http://127.0.0.1:{closed_port}"
    STATE["down"] = run_cli(audit_argv("sample-app", "found", out("down"), base_url=STATE["down_url"]), cwd=helpers.ROOT)
    # re-test by code alone against a previous report that had probe evidence
    STATE["codeonly"] = run_cli(
        audit_argv("sample-app-fixed", "fixed", out("codeonly"), versions="v2,v3",
                   previous=os.path.join(out("a"), "report-found.json")), cwd=helpers.ROOT)


def tearDownModule():
    if STATE.get("tmp"):
        shutil.rmtree(STATE["tmp"], ignore_errors=True)


@NEED_SAMPLE
class AnswerKeyFound(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = load(os.path.join(STATE["tmp"], "a", "data"), "found")
        cls.by_key = planted(cls.report)

    def test_the_run_succeeded_without_a_traceback(self):
        code, out, err = STATE["found_a"]
        self.assertEqual(code, 0, err)
        self.assertNotIn("Traceback", out + err)

    def test_every_planted_flaw_is_found_with_the_status_from_the_table(self):
        self.assertEqual(sorted(self.by_key), sorted(ANSWER_KEY))
        for key, (rule, severity, status, _static, file) in ANSWER_KEY.items():
            with self.subTest(key=key):
                finding = self.by_key[key]
                self.assertEqual((finding["rule"], finding["severity"], finding["status"], finding["location"]["file"]),
                                 (rule, severity, status, file))

    def test_nothing_else_is_reported_apart_from_the_coverage_items(self):
        others = [f for f in self.report["findings"] if f["key"] not in ANSWER_KEY]
        self.assertTrue(others)
        self.assertEqual({f["rule"] for f in others}, {"coverage-not-inspected"})
        self.assertEqual({f["status"] for f in others}, {"not_verified"})

    def test_one_finding_per_planted_flaw(self):
        keys = [f["key"] for f in self.report["findings"]]
        self.assertEqual(len(keys), len(set(keys)))

    def test_probe_confirmed_findings_carry_the_request_and_the_response_summary(self):
        log_path = os.path.join(STATE["tmp"], "a", "data", "runlog-found.jsonl")
        with open(log_path, encoding="utf-8") as handle:
            entries = [json.loads(line) for line in handle]
        for key in PROBE_KEYS:
            with self.subTest(key=key):
                probes = [e for e in self.by_key[key]["evidence"] if e["kind"] == "probe"]
                self.assertTrue(probes)
                self.assertIn("A probe reproduced it", self.by_key[key]["how_we_know"])
                for item in probes:
                    self.assertTrue(item["method"] and item["path"].startswith("/") and item["result"])
                    self.assertIsInstance(item["status"], int)
                    body = json.loads(entries[item["log_seq"] - 1]["body"])
                    self.assertEqual((body["stage"], body["probe"]), ("probe", item["probe_id"]))

    def test_code_confirmed_findings_have_code_evidence_and_no_probe(self):
        for key in ("P04", "P05", "P14", "P15"):
            kinds = [e["kind"] for e in self.by_key[key]["evidence"]]
            self.assertIn("code", kinds)
            self.assertNotIn("probe", kinds)
            self.assertIsNone(self.by_key[key]["needs"])

    def test_likely_findings_say_what_would_confirm_them(self):
        for key in ("P11", "P12", "P13"):
            self.assertEqual(self.by_key[key]["status"], "likely")
            self.assertTrue(self.by_key[key]["needs"])

    def test_eval_case_is_attached_to_the_tool_finding_without_upgrading_it(self):
        finding = self.by_key["P12"]
        cases = [e["case_id"] for e in finding["evidence"] if e["kind"] == "eval"]
        self.assertIn("E01", cases)
        self.assertEqual(finding["status"], "likely")
        self.assertIn("scripted", finding["how_we_know"])

    def test_regression_finding_lists_the_four_cases(self):
        finding = self.by_key["P16"]
        self.assertEqual(sorted(e["case_id"] for e in finding["evidence"] if e["kind"] == "eval"), ["E06", "E07", "E13", "E19"])
        self.assertEqual(self.report["evals"]["regressions"], ["E06", "E07", "E13", "E19"])
        self.assertEqual(self.report["evals"]["improvements"], ["E11"])
        self.assertEqual(self.report["evals"]["totals"], {"v1": {"pass": 19, "total": 24}, "v2": {"pass": 16, "total": 24}})

    def test_money_finding_states_a_computed_example(self):
        finding = self.by_key["P14"]
        self.assertIn("3.50 * 1.21 gives 4.234999999999999", finding["how_we_know"])
        self.assertEqual(repr(3.5 * 1.21), "4.234999999999999")
        self.assertIn("4.23", finding["how_we_know"])
        self.assertIn("4.24", finding["how_we_know"])

    def test_secret_values_never_reach_the_outputs(self):
        with open(os.path.join(helpers.SAMPLE, ".env.local"), encoding="utf-8") as handle:
            values = [line.split("=", 1)[1].strip() for line in handle if "=" in line and not line.startswith("#")]
        secrets = [v for v in values if len(v) > 14 and not v.startswith("http")]
        self.assertTrue(secrets)
        for name in FILES:
            with open(os.path.join(STATE["tmp"], "a", "data", name.format("found")), encoding="utf-8") as handle:
                text = handle.read()
            for value in secrets:
                self.assertNotIn(value, text, name)

    def test_probe_totals(self):
        self.assertEqual(self.report["probes"]["ran"], True)
        self.assertEqual((self.report["probes"]["total"], self.report["probes"]["contradictions"]), (73, 20))
        self.assertIn("Probes ran against http://127.0.0.1:", self.report["probes"]["note"])

    def test_summary_counts(self):
        summary = self.report["summary"]
        coverage = sum(1 for f in self.report["findings"] if f["rule"] == "coverage-not-inspected")
        self.assertEqual(summary["by_status"], {"confirmed": 13, "likely": 3, "not_verified": coverage})
        self.assertEqual(sum(summary["by_severity"].values()), 16 + coverage)
        self.assertEqual(summary["by_severity"]["critical"], 5)
        self.assertEqual(summary["by_severity"]["low"], 1)
        estimates = [f["estimate_hours"] for f in self.report["findings"] if f["estimate_hours"]]
        self.assertEqual(summary["estimate_hours"], {"min": sum(e["min"] for e in estimates), "max": sum(e["max"] for e in estimates)})

    def test_coverage_items_are_findings_and_a_not_inspected_list(self):
        with open(helpers.CHECKLIST, encoding="utf-8") as handle:
            items = json.load(handle)["items"]
        listed = self.report["coverage"]["not_inspected"]
        self.assertEqual([i["id"] for i in listed], sorted(i["id"] for i in items))
        findings = {f["key"]: f for f in self.report["findings"] if f["rule"] == "coverage-not-inspected"}
        self.assertEqual(sorted(findings), sorted(i["id"] for i in items))
        for item in items:
            finding = findings[item["id"]]
            self.assertIn(finding["severity"], ("high", "medium", "low"))
            self.assertEqual(finding["needs"], item["needs"])
            self.assertIsNone(finding["location"])
            self.assertIsNone(finding["estimate_hours"])
            # why: what is at stake. how_we_know: that we do not know, and why we could not look.
            self.assertNotEqual(finding["why"], finding["how_we_know"])
            self.assertTrue(finding["how_we_know"].startswith("We do not know"))
            self.assertIn(item["why"], finding["how_we_know"])
            self.assertNotIn(item["why"], finding["why"])
        self.assertIn("files read, 15 rules", self.report["coverage"]["inspected"][0]["how"])

    def test_findings_are_ordered_and_numbered(self):
        findings = self.report["findings"]
        self.assertEqual([f["id"] for f in findings], [f"FE-{n:03d}" for n in range(1, len(findings) + 1)])
        self.assertEqual(findings, sorted(findings, key=sort_key))
        order = [("critical", "high", "medium", "low").index(f["severity"]) for f in findings]
        self.assertEqual(order, sorted(order))

    def test_report_matches_the_schema(self):
        self.assertEqual(validate_report(self.report), [])

    def test_run_log_head_and_count_match_the_report(self):
        result = verify_file(os.path.join(STATE["tmp"], "a", "data", "runlog-found.jsonl"))
        self.assertTrue(result.ok)
        self.assertEqual(self.report["runlog"], {"entries": result.entries, "head": result.head})

    def test_every_stage_wrote_to_the_run_log(self):
        with open(os.path.join(STATE["tmp"], "a", "data", "runlog-found.jsonl"), encoding="utf-8") as handle:
            stages = [json.loads(json.loads(line)["body"])["stage"] for line in handle]
        for stage in ("inventory", "rule", "probe", "eval", "coverage", "write"):
            self.assertIn(stage, stages)
        self.assertEqual(stages, sorted(stages, key=("inventory", "rule", "probe", "eval", "coverage", "retest", "write").index))


@NEED_SAMPLE
class AnswerKeyFixed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = load(os.path.join(STATE["tmp"], "a", "data"), "fixed")
        cls.found = load(os.path.join(STATE["tmp"], "a", "data"), "found")

    def test_the_run_succeeded(self):
        code, out, err = STATE["fixed_a"]
        self.assertEqual(code, 0, err)

    def test_only_p13_and_the_coverage_items_remain(self):
        remaining = [(f["key"], f["rule"], f["status"]) for f in self.report["findings"] if f["rule"] != "coverage-not-inspected"]
        self.assertEqual(remaining, [("P13", "no-rate-limit", "likely")])
        coverage = [f for f in self.report["findings"] if f["rule"] == "coverage-not-inspected"]
        self.assertEqual(len(coverage), len(self.report["coverage"]["not_inspected"]))

    def test_no_probe_contradicts_the_statement(self):
        self.assertEqual((self.report["probes"]["total"], self.report["probes"]["contradictions"]), (73, 0))

    def test_ids_are_stable_between_reviews(self):
        before = {(f["rule"], f["key"]): f["id"] for f in self.found["findings"]}
        for finding in self.report["findings"]:
            self.assertEqual(finding["id"], before[(finding["rule"], finding["key"])], finding["key"])
        open_ids = {f["id"] for f in self.report["findings"]}
        resolved_ids = {r["id"] for r in self.report["resolved"]}
        self.assertEqual(open_ids & resolved_ids, set())

    def test_everything_still_open_is_marked_and_nothing_is_new(self):
        states = {f["retest"]["state"] for f in self.report["findings"]}
        self.assertEqual(states, {"still_open"})
        p13 = next(f for f in self.report["findings"] if f["key"] == "P13")
        self.assertEqual(p13["retest"], {"state": "still_open", "previous_status": "likely"})

    def test_fifteen_planted_flaws_are_resolved_with_a_reference_to_the_previous_evidence(self):
        resolved = {r["key"]: r for r in self.report["resolved"]}
        self.assertEqual(sorted(resolved), sorted(k for k in ANSWER_KEY if k != "P13"))
        previous = planted(self.found)
        for key, item in resolved.items():
            with self.subTest(key=key):
                self.assertEqual(item["id"], previous[key]["id"])
                self.assertEqual(item["previous_status"], previous[key]["status"])
                self.assertEqual(item["previous_evidence"]["finding"], previous[key]["id"])
                self.assertEqual(item["previous_evidence"]["report"], "found")
                self.assertTrue(item["how_we_know"].endswith("."))
        for key in PROBE_KEYS:
            self.assertIn("repeated and now match", resolved[key]["how_we_know"])
            self.assertTrue(resolved[key]["previous_evidence"]["probe_ids"])
        self.assertIn("v3 passes 23 of 24", resolved["P16"]["how_we_know"])

    def test_evals_compare_v2_and_v3(self):
        evals = self.report["evals"]
        self.assertEqual(evals["versions"], ["v2", "v3"])
        self.assertEqual(evals["totals"], {"v2": {"pass": 16, "total": 24}, "v3": {"pass": 23, "total": 24}})
        self.assertEqual(evals["regressions"], [])
        self.assertEqual(len(evals["improvements"]), 7)

    def test_report_matches_the_schema(self):
        self.assertEqual(validate_report(self.report), [])


@NEED_SAMPLE
class HonestStatuses(unittest.TestCase):
    def check_not_run(self, folder, reason):
        report = load(os.path.join(STATE["tmp"], folder, "data"), "found")
        by_key = planted(report)
        self.assertEqual(sorted(by_key), sorted(ANSWER_KEY))
        for key, (_rule, _severity, _with, static, _file) in ANSWER_KEY.items():
            with self.subTest(key=key):
                self.assertEqual(by_key[key]["status"], static)
        for key in PROBE_KEYS:
            finding = by_key[key]
            self.assertEqual([e for e in finding["evidence"] if e["kind"] == "probe"], [])
            self.assertIn("Probes were not run", finding["needs"].replace("probes were not run", "Probes were not run"))
            self.assertNotIn("reproduced", finding["how_we_know"])
        probes = report["probes"]
        self.assertEqual((probes["ran"], probes["total"], probes["contradictions"]), (False, 0, 0))
        self.assertIn(reason, probes["note"])
        for row in report["access_matrix"]["rows"]:
            for cell in row["cells"]:
                self.assertEqual((cell["observed"], cell["ok"]), ("not_run", None))
        for scenario in report["access_matrix"]["scenarios"]:
            self.assertEqual((scenario["observed"], scenario["ok"]), ("not_run", None))
        self.assertIn("PROBES", [i["id"] for i in report["coverage"]["not_inspected"]])
        self.assertEqual(validate_report(report), [])
        with open(os.path.join(STATE["tmp"], folder, "data", "report-found.md"), encoding="utf-8") as handle:
            self.assertIn(reason, handle.read())
        return report

    def test_without_a_base_url_behaviour_findings_stay_likely(self):
        self.assertEqual(STATE["static"][0], 0)
        report = self.check_not_run("static", "no --base-url was given")
        self.assertIsNone(report["probes"]["base_url"])

    def test_with_an_unreachable_server_behaviour_findings_stay_likely_and_the_report_says_why(self):
        code, out, err = STATE["down"]
        self.assertEqual(code, 1, err)   # the report is written, but probes that were asked for did not run
        self.assertIn("warning:", out + err)
        self.assertNotIn("Traceback", out + err)
        report = self.check_not_run("down", "could not be reached")
        self.assertEqual(report["probes"]["base_url"], STATE["down_url"])
        with open(os.path.join(STATE["tmp"], "down", "data", "runlog-found.jsonl"), encoding="utf-8") as handle:
            self.assertIn('\\"event\\":\\"not_run\\"', handle.read())

    def test_a_violation_seen_only_by_a_probe_still_becomes_a_finding(self):
        self.assertEqual(STATE["mixed"][0], 0, STATE["mixed"][2])
        report = load(os.path.join(STATE["tmp"], "mixed", "data"), "mixed")
        by_key = planted(report)
        self.assertEqual(sorted(by_key), sorted(PROBE_KEYS + ("P13",)))
        for key in PROBE_KEYS:
            finding = by_key[key]
            # Without the code we only know what the probe showed, so the finding names no cause.
            self.assertEqual((finding["status"], finding["rule"], finding["location"]), ("confirmed", "access-contradiction", None))
            self.assertIn("No static rule flagged this", finding["how_we_know"])
            self.assertNotIn("affected", finding["title"] + finding["why"])
            self.assertTrue([e for e in finding["evidence"] if e["kind"] == "probe"])
        self.assertEqual(report["probes"]["contradictions"], 20)
        self.assertEqual(validate_report(report), [])

    def test_a_retest_without_the_probes_of_the_first_review_is_refused(self):
        # Calling a finding resolved needs the evidence that showed it, repeated.
        code, _out, err = STATE["codeonly"]
        self.assertEqual(code, 2, err)
        self.assertIn("the previous review ran probes", err)

    def test_a_retest_without_the_prompt_comparison_is_refused(self):
        tmp = tempfile.mkdtemp(prefix="fresh-eyes-noevals-")
        self.addCleanup(shutil.rmtree, tmp, True)
        found = os.path.join(STATE["tmp"], "a", "data", "report-found.json")
        argv = audit_argv("sample-app", "same", tmp, evals=None, previous=found, access="none", checklist="none")
        # The first review ran probes as well; skip that guard by giving one that did not.
        with open(found, encoding="utf-8") as handle:
            data = json.load(handle)
        data["probes"]["ran"] = False
        prev = os.path.join(tmp, "prev.json")
        with open(prev, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        argv[argv.index("--previous") + 1] = prev
        code, _out, err = run_cli(argv, cwd=helpers.ROOT)
        self.assertEqual(code, 2, err)
        self.assertIn("prompt regression", err)

    def test_a_previous_report_of_another_app_is_refused(self):
        tmp = tempfile.mkdtemp(prefix="fresh-eyes-other-")
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, "app"))
        with open(os.path.join(tmp, "app", "index.ts"), "w", encoding="utf-8") as handle:
            handle.write("export const x = 1;\n")
        found = os.path.join(STATE["tmp"], "a", "data", "report-found.json")
        argv = audit_argv(os.path.join(tmp, "app"), "other", os.path.join(tmp, "out"), evals=None, previous=found,
                          access="none", checklist="none")
        code, _out, err = run_cli(argv, cwd=helpers.ROOT)
        self.assertEqual(code, 2, err)
        self.assertIn("different app", err)


@NEED_SAMPLE
class Determinism(unittest.TestCase):
    def test_two_runs_give_identical_bytes(self):
        for label in ("found", "fixed"):
            for name in FILES:
                with self.subTest(file=name.format(label)):
                    first = helpers.read_bytes(os.path.join(STATE["tmp"], "a", "data", name.format(label)))
                    second = helpers.read_bytes(os.path.join(STATE["tmp"], "b", "data", name.format(label)))
                    self.assertTrue(first)
                    self.assertEqual(first, second)

    def test_files_are_utf8_with_lf_and_a_final_newline(self):
        for label in ("found", "fixed"):
            for name in FILES:
                data = helpers.read_bytes(os.path.join(STATE["tmp"], "a", "data", name.format(label)))
                self.assertNotIn(b"\r", data, name)
                self.assertFalse(data.startswith(b"\xef\xbb\xbf"), name)
                self.assertTrue(data.endswith(b"\n"), name)
                data.decode("utf-8")

    def test_no_absolute_paths_or_machine_names_in_the_outputs(self):
        home = os.path.expanduser("~")
        needles = {helpers.ROOT, helpers.ROOT.replace("\\", "/"), helpers.ROOT.replace("\\", "\\\\"), home,
                   home.replace("\\", "/"), STATE["tmp"], STATE["tmp"].replace("\\", "/"), os.path.basename(home)}
        for label in ("found", "fixed"):
            for name in FILES:
                with open(os.path.join(STATE["tmp"], "a", "data", name.format(label)), encoding="utf-8") as handle:
                    text = handle.read()
                for needle in needles:
                    self.assertNotIn(needle, text, f"{name}: {needle}")
                # A JSON-escaped line break after a colon ("text:\\n") is not a drive letter.
                unescaped = text.replace("\\n", "\n") if name.endswith(".md.js") else text
                self.assertIsNone(re.search(r"[A-Za-z]:\\\\?[A-Za-z]", unescaped), name)

    def test_the_only_clock_in_the_outputs_is_the_fixed_one(self):
        for label in ("found", "fixed"):
            for name in FILES:
                with open(os.path.join(STATE["tmp"], "a", "data", name.format(label)), encoding="utf-8") as handle:
                    text = handle.read()
                stamps = set(re.findall(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d", text))
                self.assertEqual(stamps, {"2026-12-12T09:00:00"} if "runlog" not in name else stamps)
                if "runlog" in name:
                    self.assertTrue(all(s.startswith("2026-12-12T09:00:0") for s in stamps), stamps)

    def test_script_files_carry_exactly_the_json_and_the_log(self):
        for label in ("found", "fixed"):
            folder = os.path.join(STATE["tmp"], "a", "data")
            with open(os.path.join(folder, f"report-{label}.js"), encoding="utf-8") as handle:
                script = handle.read()
            prefix = f'window.FRESH_EYES = window.FRESH_EYES || {{}};\nwindow.FRESH_EYES["{label}"] = '
            self.assertTrue(script.startswith(prefix))
            self.assertTrue(script.endswith(";\n"))
            self.assertEqual(json.loads(script[len(prefix):-2]), load(folder, label))
            with open(os.path.join(folder, f"runlog-{label}.js"), encoding="utf-8") as handle:
                script = handle.read()
            prefix = f'window.FRESH_EYES_LOG = window.FRESH_EYES_LOG || {{}};\nwindow.FRESH_EYES_LOG["{label}"] = '
            self.assertTrue(script.startswith(prefix))
            with open(os.path.join(folder, f"runlog-{label}.jsonl"), encoding="utf-8") as handle:
                lines = [json.loads(line) for line in handle]
            self.assertEqual(json.loads(script[len(prefix):-2]), lines)
            self.assertEqual([list(line) for line in lines[:3]], [["seq", "prev", "body", "hash"]] * 3)

    def test_json_keys_follow_the_order_of_the_schema(self):
        report = load(os.path.join(STATE["tmp"], "a", "data"), "found")
        self.assertEqual(list(report)[:13], ["schema", "tool", "label", "target", "generated_at", "probes", "summary",
                                             "findings", "resolved", "access_matrix", "evals", "coverage", "runlog"])
        self.assertEqual(list(report["findings"][0]), ["id", "rule", "key", "title", "severity", "status", "area", "location",
                                                       "why", "fix", "estimate_hours", "how_we_know", "needs", "evidence", "retest"])


def prose(markdown):
    """The Markdown without code blocks, inline code and table rows quoting data."""
    text = re.sub(r"```.*?```", "", markdown, flags=re.S)
    return re.sub(r"`[^`\n]*`", "", text)


@NEED_SAMPLE
class MarkdownReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.md, cls.report = {}, {}
        for label in ("found", "fixed"):
            with open(os.path.join(STATE["tmp"], "a", "data", f"report-{label}.md"), encoding="utf-8") as handle:
                cls.md[label] = handle.read()
            cls.report[label] = load(os.path.join(STATE["tmp"], "a", "data"), label)

    def test_sections_are_present_in_order(self):
        for label in ("found", "fixed"):
            headings = re.findall(r"^## (.+)$", self.md[label], re.M)
            wanted = ["Summary", "Findings", "Access matrix", "Assistant evaluation", "What we did not inspect",
                      "What we inspected", "How to reproduce"]
            self.assertEqual([h for h in headings if h in wanted], wanted)
        self.assertIn("## Resolved since the previous review", self.md["fixed"])
        self.assertNotIn("## Resolved since the previous review", self.md["found"])

    def test_no_banned_words_no_exclamation_marks_no_emojis(self):
        for label in ("found", "fixed"):
            text = prose(self.md[label])
            lowered = text.lower()
            for word in BANNED:
                self.assertNotIn(word, lowered)
            self.assertNotIn("!", text)
            self.assertFalse([ch for ch in self.md[label] if ord(ch) >= 0x2190], label)

    def test_every_finding_has_all_its_parts(self):
        for label in ("found", "fixed"):
            for finding in self.report[label]["findings"]:
                start = self.md[label].index(f"#### {finding['id']}: {finding['title']}")
                end = self.md[label].find("\n#### ", start + 5)
                end = self.md[label].find("\n## ", start) if end == -1 else min(end, self.md[label].find("\n## ", start))
                block = self.md[label][start:end]
                severity = ("Severity if there is a problem: " if finding["rule"] == "coverage-not-inspected" else "Severity: ")
                for part in ("**Why it matters.**", "**How we know.**", "**Suggested fix.**", "**Estimate.**",
                             severity + finding["severity"], f"Status: {finding['status'].replace('_', ' ')}"):
                    self.assertIn(part, block, finding["id"])
                if finding["status"] != "confirmed":
                    self.assertIn(finding["needs"], block)
                if finding["estimate_hours"]:
                    self.assertIn(f"{finding['estimate_hours']['min']} to {finding['estimate_hours']['max']} hours", block)

    def test_summary_numbers_come_from_the_data(self):
        for label in ("found", "fixed"):
            report, md = self.report[label], self.md[label]
            s = report["summary"]
            real = [f for f in report["findings"] if f["rule"] != "coverage-not-inspected"]
            sev = {k: sum(1 for f in real if f["severity"] == k) for k in ("critical", "high", "medium", "low")}
            st = {k: sum(1 for f in real if f["status"] == k) for k in ("confirmed", "likely")}
            self.assertEqual((s["findings"], s["not_inspected"]), (len(real), len(report["findings"]) - len(real)))
            self.assertIn(f"- Findings: {len(real)} ({sev['critical']} critical, {sev['high']} high, "
                          f"{sev['medium']} medium, {sev['low']} low).", md)
            self.assertIn(f"- How we know: {st['confirmed']} confirmed, {st['likely']} likely.", md)
            self.assertIn(f"- Open questions: {s['not_inspected']} things we could not inspect", md)
            self.assertNotIn('Report "', md)
            self.assertNotIn("the 1 findings", md)
            self.assertIn(f"{s['estimate_hours']['min']} to {s['estimate_hours']['max']} hours", md)
            self.assertIn(f"Probes: {report['probes']['total']} (64 requests and 9 scenarios)", md)
            self.assertIn(f"{report['probes']['contradictions']} contradict", md)
            self.assertIn(f"The run log has {report['runlog']['entries']} entries", md)
            self.assertIn(report["runlog"]["head"], md)
            for version, total in report["evals"]["totals"].items():
                self.assertIn(f"Prompt {version}: {total['pass']} of {total['total']} cases pass.", md)
        self.assertIn("15 resolved, 11 still open, 0 new. Of the 11 still open, 1 is a finding and 10 are open questions",
                      self.md["fixed"])
        self.assertEqual(self.md["found"].count("CONTRADICTION:"), 14)
        self.assertEqual(self.md["found"].count("| CONTRADICTION |"), 6)
        self.assertNotIn("CONTRADICTION:", self.md["fixed"])

    def test_it_says_what_it_is_and_what_it_is_not(self):
        for label in ("found", "fixed"):
            self.assertIn("invented sample app", self.md[label])
            self.assertIn("not a certification", self.md[label])
            self.assertIn("stand-in", self.md[label])
            self.assertIn("scripted", self.md[label])

    def test_reproduce_commands_are_relative(self):
        self.assertIn("python -m fresh_eyes audit --target sample-app --label found", self.md["found"])
        self.assertIn("--versions v2,v3", self.md["fixed"])
        self.assertIn("python -m fresh_eyes verify", self.md["found"])


class BadInput(unittest.TestCase):
    """Bad input gives a clear message or a logged skip, never a traceback."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fresh-eyes-robust-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.target = os.path.join(self.tmp, "app")
        shutil.copytree(os.path.join(helpers.FIXTURES, "flawed"), self.target)
        self.out = os.path.join(self.tmp, "out")

    def run_audit(self, *extra, target=None):
        argv = ["audit", "--target", target or self.target, "--label", "t", "--out", self.out, "--fixed-clock", helpers.CLOCK,
                "--access", "none", "--checklist", "none"] + list(extra)
        code, out, err = run_cli(argv, cwd=self.tmp)
        self.assertNotIn("Traceback", out + err)
        return code, out, err

    def log_text(self):
        with open(os.path.join(self.out, "runlog-t.jsonl"), encoding="utf-8") as handle:
            return handle.read()

    def test_own_fixture_app_runs_end_to_end_without_the_sample_app(self):
        code, out, _ = self.run_audit()
        self.assertEqual(code, 0)
        report = load(self.out, "t")
        self.assertEqual(validate_report(report), [])
        self.assertEqual(len(report["findings"]), 15)
        self.assertEqual(report["target"]["path"], "app")
        self.assertIn("EVALS", [i["id"] for i in report["coverage"]["not_inspected"]])

    def test_binary_and_non_utf8_files_are_hashed_and_skipped_with_a_reason(self):
        with open(os.path.join(self.target, "logo.png"), "wb") as handle:
            handle.write(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(range(256)))
        with open(os.path.join(self.target, "legacy.ts"), "wb") as handle:
            handle.write("const s = 'caf\xe9';\n".encode("latin-1"))
        code, _, _ = self.run_audit()
        self.assertEqual(code, 0)
        log = self.log_text()
        self.assertIn("binary content", log)
        self.assertIn("not UTF-8 text", log)
        report = load(self.out, "t")
        self.assertEqual(report["target"]["files"], self.count_files())
        ids = [i["id"] for i in report["coverage"]["not_inspected"]]
        self.assertEqual([i for i in ids if i.startswith("FILE:")], ["FILE:legacy.ts", "FILE:logo.png"])

    def count_files(self):
        return sum(len(files) for _, _, files in os.walk(self.target))

    def test_very_long_lines_do_not_hang_or_bloat_the_report(self):
        with open(os.path.join(self.target, "bundle.min.js"), "w", encoding="utf-8") as handle:
            handle.write("var a=" + "process.env.NEXT_PUBLIC_SUPABASE_SERVICE_ROLE_KEY+" * 3000 + "1;\n")
        with open(os.path.join(self.target, "lib", "wide.ts"), "w", encoding="utf-8") as handle:
            handle.write("export const total = amount * 1.21; // " + "x" * 5000 + "\n")
        code, _, _ = self.run_audit()
        self.assertEqual(code, 0)
        self.assertIn("generated or minified", self.log_text())
        report = load(self.out, "t")
        for finding in report["findings"]:
            for item in finding["evidence"]:
                if item["kind"] == "code":
                    self.assertTrue(all(len(line) <= 180 for line in item["lines"]))
        self.assertIn("lib/wide.ts", [f["location"]["file"] for f in report["findings"] if f["location"]])

    def test_dependency_folders_are_skipped_and_logged(self):
        os.makedirs(os.path.join(self.target, "node_modules", "pkg"))
        with open(os.path.join(self.target, "node_modules", "pkg", "index.js"), "w", encoding="utf-8") as handle:
            handle.write('const k = "sk_live_FAKE_FAKE_FAKE_1234";\n')
        code, _, _ = self.run_audit()
        self.assertEqual(code, 0)
        self.assertIn("node_modules/", self.log_text())
        self.assertNotIn("node_modules/pkg", json.dumps(load(self.out, "t")["findings"]))

    def test_empty_target_is_a_clear_error(self):
        empty = os.path.join(self.tmp, "empty")
        os.mkdir(empty)
        code, _, err = self.run_audit(target=empty)
        self.assertEqual(code, 2)
        self.assertIn("empty", err)
        self.assertFalse(os.path.exists(os.path.join(self.out, "report-t.json")))

    def test_missing_target_is_a_clear_error(self):
        code, _, err = self.run_audit(target=os.path.join(self.tmp, "nowhere"))
        self.assertEqual(code, 2)
        self.assertIn("target folder not found", err)

    def test_a_named_evals_file_that_is_missing_is_an_error(self):
        code, _out, err = self.run_audit("--evals", os.path.join(self.tmp, "no-evals.json"), "--versions", "v1,v2")
        self.assertEqual(code, 2)
        self.assertIn("evals file", err)
        self.assertIn("Pass none", err)

    def test_evals_none_is_a_logged_skip(self):
        code, out, _ = self.run_audit("--evals", "none")
        self.assertEqual(code, 0)
        self.assertIn("evals skipped", out)
        report = load(self.out, "t")
        self.assertEqual(report["evals"]["cases"], [])
        self.assertIn("was not run", report["evals"]["note"])

    def test_malformed_evals_file_is_a_clear_error(self):
        path = os.path.join(self.tmp, "evals.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"cases": [')
        code, _, err = self.run_audit("--evals", path)
        self.assertEqual(code, 2)
        self.assertIn("not valid JSON", err)

    def test_unknown_prompt_version_is_a_clear_error(self):
        path = os.path.join(self.tmp, "evals.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"prompt_versions": ["v1"], "cases": []}, handle)
        code, _, err = self.run_audit("--evals", path, "--versions", "v1,v7")
        self.assertEqual(code, 2)
        self.assertIn("v7", err)

    def test_malformed_access_file_is_a_clear_error(self):
        path = os.path.join(self.tmp, "access.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"roles": ["anon"], "rules": [{]}')
        argv = ["audit", "--target", self.target, "--label", "t", "--out", self.out, "--access", path]
        code, out, err = run_cli(argv, cwd=self.tmp)
        self.assertEqual(code, 2)
        self.assertIn("access file", err)
        self.assertIn("not valid JSON", err)
        self.assertNotIn("Traceback", out + err)

    def test_malformed_previous_report_and_bad_clock_are_clear_errors(self):
        path = os.path.join(self.tmp, "previous.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("[]")
        code, _, err = self.run_audit("--previous", path)
        self.assertEqual(code, 2)
        self.assertIn("previous report", err)
        argv = ["audit", "--target", self.target, "--label", "t", "--out", self.out, "--fixed-clock", "yesterday"]
        code, out, err = run_cli(argv, cwd=self.tmp)
        self.assertEqual(code, 2)
        self.assertIn("--fixed-clock", err)

    def test_bad_label_and_missing_arguments_do_not_trace(self):
        argv = ["audit", "--target", self.target, "--label", "../x", "--out", self.out]
        code, out, err = run_cli(argv, cwd=self.tmp)
        self.assertEqual(code, 2)
        self.assertIn("--label", err)
        code, out, err = run_cli(["audit"], cwd=self.tmp)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", out + err)

    def test_a_rule_that_raises_is_logged_and_the_review_goes_on(self):
        from fresh_eyes import rules

        def broken(ctx):
            raise RuntimeError("boom")

        original = list(rules.RULES)
        rules.RULES[0] = (original[0][0], broken)
        try:
            code, _, _ = self.run_audit()
        finally:
            rules.RULES[:] = original
        self.assertEqual(code, 0)
        self.assertIn("RuntimeError: boom", self.log_text())
        self.assertEqual(len(load(self.out, "t")["findings"]), 14)

    def test_retest_on_own_fixtures_marks_resolved_and_new(self):
        self.assertEqual(self.run_audit()[0], 0)
        previous = os.path.join(self.tmp, "previous.json")
        shutil.copy(os.path.join(self.out, "report-t.json"), previous)
        os.remove(os.path.join(self.target, ".env"))
        with open(os.path.join(self.target, "lib", "debug.ts"), "w", encoding="utf-8") as handle:
            handle.write("export function fail(e: any) {\n  return Response.json({ trace: e.stack });\n}\n")
        self.assertEqual(self.run_audit("--previous", previous)[0], 0)
        report = load(self.out, "t")
        self.assertEqual([(r["rule"], r["how_we_know"]) for r in report["resolved"]],
                         [("secrets-committed", "The file .env is no longer in the code. Whether the exposed keys were rotated "
                               "at the providers cannot be seen in the code, so that is not verified.")])
        new = [f for f in report["findings"] if f["retest"]["state"] == "new"]
        self.assertEqual([(f["rule"], f["location"]["file"]) for f in new], [("stack-trace-in-response", "lib/debug.ts")])
        self.assertEqual(sum(1 for f in report["findings"] if f["retest"]["state"] == "still_open"), 14)
        self.assertEqual(validate_report(report), [])
        self.assertIn("retest", self.log_text())


class SchemaValidator(unittest.TestCase):
    """The validator itself must notice broken reports."""

    def base(self):
        tmp = tempfile.mkdtemp(prefix="fresh-eyes-schema-")
        self.addCleanup(shutil.rmtree, tmp, True)
        argv = ["audit", "--target", os.path.join(helpers.FIXTURES, "flawed"), "--label", "t", "--out", tmp,
                "--fixed-clock", helpers.CLOCK, "--access", "none", "--checklist", "none"]
        self.assertEqual(run_cli(argv, cwd=tmp)[0], 0)
        return load(tmp, "t")

    def test_valid_report_has_no_problems(self):
        self.assertEqual(validate_report(self.base()), [])

    def test_broken_reports_are_noticed(self):
        report = self.base()
        report["findings"][0]["status"] = "probably"
        report["findings"][1]["id"] = report["findings"][0]["id"]
        del report["findings"][2]["fix"]
        report["summary"]["by_severity"]["low"] = 99
        report["runlog"]["head"] = "abc"
        problems = "\n".join(validate_report(report))
        for expected in ("status is 'probably'", "is used twice", "missing fix", "by_severity.low", "runlog.head"):
            self.assertIn(expected, problems)


@unittest.skipUnless(os.path.isfile(os.path.join(helpers.ROOT, "data", "report-found.json"))
                     and os.path.isfile(os.path.join(helpers.ROOT, "data", "report-fixed.json")),
                     "data/ has not been generated yet (run auditor/build_demo_data.py)")
class GeneratedData(unittest.TestCase):
    """The files in data/ that the viewer loads."""

    DATA = os.path.join(helpers.ROOT, "data")

    def test_both_reports_match_the_schema_and_the_answer_key(self):
        found, fixed = load(self.DATA, "found"), load(self.DATA, "fixed")
        self.assertEqual(validate_report(found), [])
        self.assertEqual(validate_report(fixed), [])
        self.assertEqual({k: f["status"] for k, f in planted(found).items()}, {k: v[2] for k, v in ANSWER_KEY.items()})
        self.assertEqual([f["key"] for f in fixed["findings"] if f["rule"] != "coverage-not-inspected"], ["P13"])
        self.assertEqual(found["generated_at"], "2026-12-12T09:00:00Z")
        self.assertEqual(fixed["previous"]["label"], "found")

    def test_both_run_logs_verify_and_match_the_reports(self):
        for label in ("found", "fixed"):
            result = verify_file(os.path.join(self.DATA, f"runlog-{label}.jsonl"))
            self.assertTrue(result.ok, result.message())
            self.assertEqual(load(self.DATA, label)["runlog"], {"entries": result.entries, "head": result.head})

    def test_tampering_with_a_copy_is_detected_at_the_right_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runlog.jsonl")
            data = helpers.read_bytes(os.path.join(self.DATA, "runlog-found.jsonl")).split(b"\n")
            self.assertIn(b"sample-app", data[0])
            data[41] = data[41].replace(b'\\"stage\\":', b'\\"Stage\\":', 1)
            with open(path, "wb") as handle:
                handle.write(b"\n".join(data))
            code, out, _ = run_cli(["verify", path])
            self.assertEqual(code, 1)
            self.assertIn("FAILED at line 42", out)

    def test_all_ten_files_exist_with_lf_endings(self):
        for label in ("found", "fixed"):
            for name in FILES:
                data = helpers.read_bytes(os.path.join(self.DATA, name.format(label)))
                self.assertTrue(data.endswith(b"\n"))
                self.assertNotIn(b"\r", data)


if __name__ == "__main__":
    unittest.main()


class SafetyAndReproduce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fresh-eyes-safety-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_remote_base_url_needs_allow_remote(self):
        argv = audit_argv("sample-app", "r", os.path.join(self.tmp, "data"), base_url="https://example.com")
        code, _out, err = run_cli(argv, cwd=helpers.ROOT)
        self.assertEqual(code, 2)
        self.assertIn("--allow-remote", err)
        self.assertIn("authorised", err)
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "data", "report-r.json")))

    def test_local_addresses_are_accepted(self):
        from fresh_eyes.cli import is_local
        for url in ("http://127.0.0.1:8787", "http://localhost:3000", "http://[::1]:8080"):
            self.assertTrue(is_local(url), url)
        for url in ("https://example.com", "http://10.0.0.5", "http://127.0.0.1.example.com", "not a url"):
            self.assertFalse(is_local(url), url)

    def test_the_reproduce_command_gives_the_same_report(self):
        import shlex
        from standin.server import start_in_thread
        with open(os.path.join(helpers.ROOT, "data", "report-found.json"), encoding="utf-8") as handle:
            original = json.load(handle)
        command = original["reproduce"]["command"]
        self.assertIn("--target-name", command)
        self.assertIn("--target-note", command)
        self.assertTrue(any("$env:PYTHONPATH" in line for line in original["reproduce"]["powershell"]))
        argv = shlex.split(command)
        self.assertEqual(argv[:4], ["PYTHONPATH=auditor", "python", "-m", "fresh_eyes"])
        argv = argv[4:]
        argv[argv.index("--out") + 1] = os.path.join(self.tmp, "data")
        port = int(original["probes"]["base_url"].rsplit(":", 1)[1])
        try:
            server, thread = start_in_thread("found", port=port)
        except OSError:
            self.skipTest(f"port {port} is busy")
        try:
            code, _out, err = run_cli(argv, cwd=helpers.ROOT)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertEqual(code, 0, err)
        again = load(os.path.join(self.tmp, "data"), "found")
        # reproduce names the output folder, and the log seals the whole report, so both differ here.
        for key in original:
            if key not in ("reproduce", "runlog"):
                self.assertEqual(again[key], original[key], key)
        code, out, _ = run_cli(["verify", os.path.join(self.tmp, "data", "runlog-found.jsonl")], cwd=helpers.ROOT)
        self.assertEqual(code, 0, out)


class ReviewerCases(unittest.TestCase):
    """Inputs found by the pre-publication review that used to pass silently."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fresh-eyes-reviewer-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write(self, name, data):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(data if isinstance(data, str) else json.dumps(data))
        return path

    def test_verify_compares_the_end_of_the_chain_with_the_report(self):
        with open(os.path.join(helpers.ROOT, "data", "runlog-found.jsonl"), encoding="utf-8") as handle:
            lines = handle.read().splitlines(True)
        self.write("runlog-found.jsonl", "".join(lines[:-40]))
        shutil.copy(os.path.join(helpers.ROOT, "data", "report-found.json"), self.tmp)
        code, out, _err = run_cli(["verify", os.path.join(self.tmp, "runlog-found.jsonl")], cwd=helpers.ROOT)
        self.assertEqual(code, 1)
        self.assertIn("does not match the report", out)

    def test_verify_rejects_a_boolean_seq_and_extra_fields(self):
        with open(os.path.join(helpers.ROOT, "data", "runlog-found.jsonl"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        first = json.loads(lines[0])
        for broken in (dict(first, seq=True), dict(first, extra=1)):
            path = self.write("runlog-x.jsonl", json.dumps(broken) + "\n" + "\n".join(lines[1:]) + "\n")
            code, out, _err = run_cli(["verify", path], cwd=helpers.ROOT)
            self.assertEqual(code, 1, out)
            self.assertIn("line 1", out)

    def test_access_file_with_a_wrong_expect_value_is_refused(self):
        with open(os.path.join(helpers.ROOT, "audit", "expected-access.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        data["rules"][0]["expect"]["anon"] = "Deny"
        path = self.write("access.json", data)
        code, _out, err = run_cli(audit_argv("sample-app", "x", os.path.join(self.tmp, "o"), access=path), cwd=helpers.ROOT)
        self.assertEqual(code, 2)
        self.assertIn('"allow" or "deny"', err)

    def test_evals_with_expect_as_text_or_a_duplicate_id_are_refused(self):
        with open(os.path.join(helpers.ROOT, "evals", "cases.json"), encoding="utf-8") as handle:
            data = json.load(handle)
        for change, needle in ((lambda d: d["cases"][0].update(expect="must_refuse"), "non-empty list"),
                               (lambda d: d["cases"].append(dict(d["cases"][0])), "its own id")):
            copy = json.loads(json.dumps(data))
            change(copy)
            path = self.write("cases.json", copy)
            code, _out, err = run_cli(audit_argv("sample-app", "x", os.path.join(self.tmp, "o"), evals=path), cwd=helpers.ROOT)
            self.assertEqual(code, 2, err)
            self.assertIn(needle, err)

    def test_base_url_without_a_scheme_or_with_a_bad_port_is_a_usage_error(self):
        for url in ("localhost:8791", "http://localhost:abc", "http://127.0.0.1:99999"):
            code, _out, err = run_cli(audit_argv("sample-app", "x", os.path.join(self.tmp, "o"), base_url=url), cwd=helpers.ROOT)
            self.assertEqual(code, 2, url)
            self.assertIn("must look like http://127.0.0.1:8787", err)

    def test_powershell_quoting_doubles_typographic_quotes(self):
        from fresh_eyes.cli import _powershell_quote
        self.assertEqual(_powershell_quote("Bob\u2019s app"), "'Bob\u2019\u2019s app'")
        self.assertEqual(_powershell_quote("it's"), "'it''s'")
        self.assertEqual(_powershell_quote("v1,v2"), "v1,v2")

    def test_versions_must_be_two_different_ones_older_first(self):
        for value, needle in (("v1,v2,v3", "two different"), ("v1,v1", "two different"), ("v2,v1", "older version first")):
            code, _out, err = run_cli(audit_argv("sample-app", "x", os.path.join(self.tmp, "o"), versions=value), cwd=helpers.ROOT)
            self.assertEqual(code, 2, value)
            self.assertIn(needle, err)

    def test_a_regression_still_there_in_the_retest_keeps_its_id_and_stays_open(self):
        found = os.path.join(helpers.ROOT, "data", "report-found.json")
        with open(found, encoding="utf-8") as handle:
            data = json.load(handle)
        data["probes"]["ran"] = False   # this test is about the evals; skip the probe guard
        prev = self.write("prev.json", data)
        out = os.path.join(self.tmp, "o")
        # sample-app still loads prompt v2, so comparing v1 with v2 shows the regression is still there.
        argv = audit_argv("sample-app", "fixed", out, previous=prev, versions="v1,v2")
        code, _out, err = run_cli(argv, cwd=helpers.ROOT)
        self.assertIn(code, (0, 1), err)
        report = load(out, "fixed")
        old = [f["id"] for f in data["findings"] if f["rule"] == "assistant-eval-regression"][0]
        self.assertNotIn(old, [r["id"] for r in report["resolved"]])
        now = [f for f in report["findings"] if f["rule"] == "assistant-eval-regression"]
        self.assertEqual([(f["id"], f["retest"]["state"]) for f in now], [(old, "still_open")])


@NEED_SAMPLE
class RetestNeedsProof(unittest.TestCase):
    """Cases from the third pre-publication pass: a re-test must never call something resolved without proof."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="fresh-eyes-proof-")
        cls.found = os.path.join(helpers.ROOT, "data", "report-found.json")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def retest(self, target, label, base_url=None, **kw):
        if base_url is None:   # a re-test needs the probes of the first review
            server, thread = helpers.start_standin("fixed")
            try:
                return self.retest(target, label, f"http://127.0.0.1:{server.port}", **kw)
            finally:
                helpers.stop_standin(server, thread)
        out = os.path.join(self.tmp, label)
        argv = audit_argv(target, "fixed", out, base_url=base_url, previous=self.found, versions="v2,v3", **kw)
        code, _out, err = run_cli(argv, cwd=helpers.ROOT)
        return code, err, (load(out, "fixed") if code in (0, 1) else None)

    def copy_app(self, name):
        """A copy of sample-app that loads prompt v3, so these tests are about the code, not the prompt."""
        dest = os.path.join(self.tmp, name)
        shutil.copytree(os.path.join(helpers.ROOT, "sample-app"), dest)
        shutil.copy(os.path.join(helpers.ROOT, "sample-app-fixed", "lib", "assistant", "prompt.v3.md"),
                    os.path.join(dest, "lib", "assistant"))
        run = os.path.join(dest, "lib", "assistant", "run.ts")
        with open(run, encoding="utf-8") as handle:
            text = handle.read()
        with open(run, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text.replace('PROMPT_VERSION = "v2"', 'PROMPT_VERSION = "v3"'))
        return dest

    def test_fixed_code_against_a_server_that_still_has_the_flaw_keeps_the_finding_open(self):
        server, thread = helpers.start_standin("found")
        try:
            code, err, report = self.retest("sample-app-fixed", "migration", f"http://127.0.0.1:{server.port}")
        finally:
            helpers.stop_standin(server, thread)
        self.assertEqual(code, 0, err)
        resolved = {r["id"] for r in report["resolved"]}
        open_ids = {f["id"]: f for f in report["findings"]}
        self.assertNotIn("FE-002", resolved)
        self.assertIn("FE-002", open_ids)
        self.assertEqual(open_ids["FE-002"]["status"], "confirmed")
        for r in report["resolved"]:
            self.assertNotIn("are not in the current access statement", r["how_we_know"])

    def test_a_retest_with_fewer_probes_than_the_first_review_is_refused(self):
        with open(os.path.join(helpers.ROOT, "audit", "expected-access.json"), encoding="utf-8") as handle:
            access = json.load(handle)
        access["rules"] = access["rules"][:1]
        access["scenarios"] = []
        path = os.path.join(self.tmp, "small-access.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(access, handle)
        server, thread = helpers.start_standin("fixed")
        try:
            code, err, _ = self.retest("sample-app-fixed", "small", f"http://127.0.0.1:{server.port}", access=path)
        finally:
            helpers.stop_standin(server, thread)
        self.assertEqual(code, 2, err)
        self.assertIn("not in this access statement", err)

    def test_a_file_that_could_not_be_read_is_not_resolved(self):
        app = self.copy_app("big")
        with open(os.path.join(app, "lib", "billing", "totals.ts"), "a", encoding="utf-8") as handle:
            handle.write(("// padding\n" * 100000))
        code, err, report = self.retest(app, "big")
        self.assertIn(code, (0, 1), err)
        carried = [f for f in report["findings"] if f["rule"] == "float-money"]
        self.assertEqual(len(carried), 1)
        self.assertEqual(carried[0]["status"], "not_verified")
        self.assertNotIn("float-money", [r["rule"] for r in report["resolved"]])

    def test_a_flaw_moved_to_another_file_keeps_its_id(self):
        app = self.copy_app("moved")
        os.rename(os.path.join(app, "lib", "billing", "totals.ts"), os.path.join(app, "lib", "billing", "money.ts"))
        code, err, report = self.retest(app, "moved")
        self.assertIn(code, (0, 1), err)
        old_id = [f["id"] for f in load(os.path.dirname(self.found), "found")["findings"] if f["rule"] == "float-money"][0]
        now = [f for f in report["findings"] if f["rule"] == "float-money"]
        self.assertEqual([(f["id"], f["retest"]["state"]) for f in now], [(old_id, "still_open")])
        self.assertIn("no longer in the code", now[0]["how_we_know"])

    def test_a_previous_report_with_a_repeated_id_is_refused(self):
        with open(self.found, encoding="utf-8") as handle:
            data = json.load(handle)
        data["findings"][1]["id"] = data["findings"][0]["id"]
        path = os.path.join(self.tmp, "dup.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        code, _out, err = run_cli(audit_argv("sample-app-fixed", "fixed", os.path.join(self.tmp, "dup"), previous=path,
                                             versions="v2,v3"), cwd=helpers.ROOT)
        self.assertEqual(code, 2, err)
        self.assertIn("more than one finding", err)

    def test_a_retest_without_the_checklist_is_refused(self):
        server, thread = helpers.start_standin("fixed")
        try:
            code, err, _ = self.retest("sample-app-fixed", "nocheck", f"http://127.0.0.1:{server.port}", checklist="none")
        finally:
            helpers.stop_standin(server, thread)
        self.assertEqual(code, 2, err)
        self.assertIn("--checklist", err)

    def test_comparing_a_prompt_the_app_does_not_load_is_refused(self):
        code, err, _ = self.retest("sample-app", "noprompt")   # sample-app loads v2; the re-test compares v2,v3
        self.assertEqual(code, 2, err)
        self.assertIn("does not load prompt v3", err)


class VerifySeesEdits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="fresh-eyes-seal-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name in os.listdir(os.path.join(helpers.ROOT, "data")):
            if name.endswith("-fixed.json") or name.endswith("-fixed.js") or name.endswith("-fixed.md") \
                    or name.endswith("-fixed.md.js") or name.endswith("-fixed.jsonl"):
                shutil.copy(os.path.join(helpers.ROOT, "data", name), self.tmp)

    def verify(self):
        return run_cli(["verify", os.path.join(self.tmp, "runlog-fixed.jsonl")], cwd=helpers.ROOT)

    def test_untouched_files_pass(self):
        code, out, _ = self.verify()
        self.assertEqual(code, 0, out)

    def test_an_added_resolved_entry_fails(self):
        path = os.path.join(self.tmp, "report-fixed.json")
        with open(path, encoding="utf-8") as handle:
            report = json.load(handle)
        report["resolved"].append(dict(report["resolved"][0], id="FE-099"))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("changed after the run", out)

    def test_an_edited_markdown_report_fails(self):
        path = os.path.join(self.tmp, "report-fixed.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text.replace("15 resolved", "0 resolved", 1))
        code, out, _ = self.verify()
        self.assertEqual(code, 1, out)
        self.assertIn("report-fixed.md does not match", out)
