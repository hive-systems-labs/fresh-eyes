"""Probe engine: the vocabulary on a small scripted server, then the stand-in in both variants."""

import hashlib
import hmac
import http.server
import json
import os
import socket
import tempfile
import threading
import unittest

import helpers
from fresh_eyes import probes
from fresh_eyes.errors import AuditError
from fresh_eyes.runlog import RunLog, verify_lines


class Scripted(http.server.BaseHTTPRequestHandler):
    """Answers from a table and records what it received."""

    table = {}
    seen = []

    def _serve(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        type(self).seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
        status, payload = type(self).table.get((self.command, self.path), (404, b'{"error":"not found"}'))
        if callable(payload):
            status, payload = payload(self.headers, body)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = do_PATCH = _serve

    def log_message(self, *args):
        pass


def access(rules=None, scenarios=None):
    return {
        "roles": ["anon", "member"],
        "auth": {"anon": {"apikey": "k"}, "member": {"apikey": "k", "Authorization": "Bearer tok"}},
        "reset": {"method": "POST", "path": "/__reset"},
        "rules": rules or [],
        "scenarios": scenarios or [],
    }


class Vocabulary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Scripted)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        Scripted.seen = []
        Scripted.table = {("POST", "/__reset"): (200, b'{"reset":true}')}

    def rule(self, allow_when, expect, path="/rows", **extra):
        request = {"method": "GET", "path": path}
        request.update(extra)
        return {"id": "A01", "resource": "rows", "action": "read", "request": request,
                "expect": expect, "allow_when": allow_when, "confirms": "P01"}

    def run_one(self, rule):
        log = RunLog()
        return probes.run_probes(access([rule]), self.base, log), log

    def test_rows_allow_needs_2xx_and_a_non_empty_array(self):
        Scripted.table[("GET", "/rows")] = (200, b'[{"id":1},{"id":2}]')
        result, _ = self.run_one(self.rule("rows>0", {"anon": "deny", "member": "allow"}))
        cells = result.matrix["rows"][0]["cells"]
        self.assertEqual([(c["observed"], c["ok"]) for c in cells], [("allow", False), ("allow", True)])
        self.assertEqual([c["probe_id"] for c in result.contradictions], ["A01:anon"])
        self.assertEqual(result.contradictions[0]["evidence"]["result"], "2 rows returned, expected none")

    def test_rows_deny_for_empty_array_object_body_non_json_and_non_2xx(self):
        for status, body in ((200, b"[]"), (200, b'{"id":1}'), (403, b'[{"id":1}]')):
            with self.subTest(status=status, body=body):
                Scripted.table[("GET", "/rows")] = (status, body)
                result, _ = self.run_one(self.rule("rows>0", {"anon": "deny", "member": "deny"}))
                self.assertEqual([c["observed"] for c in result.matrix["rows"][0]["cells"]], ["deny", "deny"])
                self.assertEqual(result.contradictions, [])

    def test_answers_that_are_not_the_apps_count_as_not_run(self):
        for status, body in ((200, b"not json"), (501, b'{"error":"x"}'), (404, b"<html>Not found</html>")):
            with self.subTest(status=status, body=body):
                Scripted.table[("GET", "/rows")] = (status, body)
                result, _ = self.run_one(self.rule("rows>0", {"anon": "allow", "member": "deny"}))
                self.assertEqual([c["observed"] for c in result.matrix["rows"][0]["cells"]], ["not_run", "not_run"])
                self.assertEqual(result.contradictions, [])
                self.assertEqual(result.errors, 2)

    def test_a_server_that_says_yes_to_everything_is_not_evidence(self):
        Scripted.table[("GET", probes.CANARY_PATH)] = (200, b"[]")
        Scripted.table[("GET", "/rows")] = (200, b'[{"id":1}]')
        result, _ = self.run_one(self.rule("rows>0", {"anon": "deny", "member": "deny"}))
        self.assertFalse(result.ran)
        self.assertIn("a path the app does not have", result.reason)
        self.assertEqual(result.contradictions, [])
        del Scripted.table[("GET", probes.CANARY_PATH)]

    def test_status_2xx_reads_only_the_status(self):
        Scripted.table[("GET", "/rows")] = (204, b"")
        result, _ = self.run_one(self.rule("status_2xx", {"anon": "allow", "member": "allow"}))
        self.assertEqual([c["observed"] for c in result.matrix["rows"][0]["cells"]], ["allow", "allow"])
        Scripted.table[("GET", "/rows")] = (404, b"[1]")
        result, _ = self.run_one(self.rule("status_2xx", {"anon": "deny", "member": "allow"}))
        self.assertEqual([c["ok"] for c in result.matrix["rows"][0]["cells"]], [True, False])
        self.assertIn("expected to be allowed", result.contradictions[0]["evidence"]["result"])

    def test_reset_is_sent_before_every_probe_and_auth_headers_are_merged(self):
        Scripted.table[("PATCH", "/rows")] = (200, b"[]")
        rule = self.rule("rows>0", {"anon": "deny", "member": "deny"}, method="PATCH",
                         headers={"Prefer": "return=representation"}, body={"name": "Zoë"})
        self.run_one(rule)
        calls = [(s["method"], s["path"]) for s in Scripted.seen]
        self.assertEqual(calls, [("POST", "/__reset"), ("GET", probes.CANARY_PATH), ("POST", "/__reset"), ("PATCH", "/rows"),
                                 ("POST", "/__reset"), ("PATCH", "/rows")])
        member = Scripted.seen[-1]
        self.assertEqual(member["headers"].get("Authorization"), "Bearer tok")
        self.assertEqual(member["headers"].get("apikey"), "k")
        self.assertEqual(member["headers"].get("Prefer"), "return=representation")
        self.assertEqual(member["headers"].get("Content-Type"), "application/json")
        self.assertEqual(json.loads(member["body"].decode("utf-8")), {"name": "Zoë"})
        self.assertNotIn("Authorization", Scripted.seen[2]["headers"])

    def test_log_records_method_path_role_status_rows_and_body_hash(self):
        payload = b'[{"id":1}]'
        Scripted.table[("GET", "/rows")] = (200, payload)
        result, log = self.run_one(self.rule("rows>0", {"anon": "deny", "member": "allow"}))
        entry = next(json.loads(e["body"]) for e in log.entries if '"probe":"A01:anon"' in e["body"])
        self.assertEqual((entry["stage"], entry["method"], entry["path"], entry["role"]), ("probe", "GET", "/rows", "anon"))
        self.assertEqual((entry["status"], entry["rows"], entry["observed"], entry["expected"], entry["ok"]), (200, 1, "allow", "deny", False))
        self.assertEqual(entry["body_sha256"], hashlib.sha256(payload).hexdigest())
        seq = result.contradictions[0]["evidence"]["log_seq"]
        self.assertIn('"probe":"A01:anon"', log.entries[seq - 1]["body"])
        self.assertTrue(verify_lines(log.lines()).ok)

    def scenario(self, steps, checks):
        return {"id": "S01", "title": "t", "expected": "rejected", "observed_if_ok": "rejected",
                "observed_if_violated": "accepted", "confirms": "P06", "steps": steps, "assert": checks}

    def test_scenario_checks_status_rows_and_json_paths(self):
        Scripted.table[("POST", "/hook")] = (400, b'{"error":"bad"}')
        Scripted.table[("GET", "/state")] = (200, b'{"count":0,"items":[{"org":"a"}]}')
        Scripted.table[("GET", "/list")] = (200, b"[1,2,3]")
        steps = [{"id": "post", "as": "anon", "request": {"method": "POST", "path": "/hook", "body": {"id": "e"}}},
                 {"id": "state", "as": "member", "request": {"method": "GET", "path": "/state"}},
                 {"id": "list", "as": "anon", "request": {"method": "GET", "path": "/list"}}]
        checks = [{"step": "post", "field": "status", "op": "eq", "value": 400},
                  {"step": "state", "field": "json.count", "op": "eq", "value": 0},
                  {"step": "state", "field": "json.items.0.org", "op": "ne", "value": "b"},
                  {"step": "list", "field": "rows", "op": "eq", "value": 3}]
        result = probes.run_probes(access(scenarios=[self.scenario(steps, checks)]), self.base, RunLog())
        self.assertEqual(result.matrix["scenarios"], [{"id": "S01", "title": "t", "expected": "rejected", "observed": "rejected", "ok": True}])
        self.assertEqual(result.total, 1)
        self.assertEqual([s["path"] for s in Scripted.seen], ["/__reset", probes.CANARY_PATH, "/__reset", "/hook", "/state", "/list"])

    def test_scenario_violation_reports_the_step_of_the_first_failed_check(self):
        Scripted.table[("POST", "/hook")] = (200, b'{"received":true}')
        Scripted.table[("GET", "/state")] = (200, b'{"count":1}')
        steps = [{"id": "post", "as": "anon", "request": {"method": "POST", "path": "/hook", "body": {}}},
                 {"id": "state", "as": "anon", "request": {"method": "GET", "path": "/state"}}]
        checks = [{"step": "post", "field": "status", "op": "eq", "value": 400},
                  {"step": "state", "field": "json.count", "op": "eq", "value": 0}]
        result = probes.run_probes(access(scenarios=[self.scenario(steps, checks)]), self.base, RunLog())
        self.assertFalse(result.matrix["scenarios"][0]["ok"])
        self.assertEqual(result.matrix["scenarios"][0]["observed"], "accepted")
        evidence = result.contradictions[0]["evidence"]
        self.assertEqual((evidence["probe_id"], evidence["method"], evidence["path"], evidence["status"]), ("S01", "POST", "/hook", 200))

    def test_unresolvable_fields_are_inconclusive_for_eq_and_for_ne(self):
        ok = probes.Response(200, b'{"a":{"b":1}}')
        text = probes.Response(200, b"plain text")
        # A field that is not in the response says nothing: the scenario is not run, never "violated".
        for response, field in ((ok, "json.a.c"), (ok, "rows"), (text, "json.a"), (ok, "json.a.b.c"), (ok, "nonsense")):
            for op in ("eq", "ne"):
                with self.subTest(field=field, op=op):
                    with self.assertRaises(probes.Inconclusive):
                        probes.check({"step": "s", "field": field, "op": op, "value": 1}, {"s": response})
        with self.assertRaises(probes.Inconclusive):
            probes.check({"step": "missing", "field": "status", "op": "eq", "value": 200}, {"s": ok})
        self.assertTrue(probes.check({"step": "s", "field": "json.a.b", "op": "eq", "value": 1}, {"s": ok}))
        self.assertTrue(probes.check({"step": "s", "field": "json.a.b", "op": "ne", "value": 2}, {"s": ok}))
        self.assertFalse(probes.check({"step": "s", "field": "json.a.b", "op": "eq", "value": True}, {"s": ok}))

    def test_signature_header_is_hmac_of_timestamp_dot_raw_body_and_stays_out_of_the_log(self):
        def verify(headers, body):
            parts = dict(p.split("=", 1) for p in headers.get("Stripe-Signature", "").split(","))
            expected = hmac.new(b"whsec_x", parts["t"].encode() + b"." + body, hashlib.sha256).hexdigest()
            return (200, b'{"ok":true}') if hmac.compare_digest(expected, parts.get("v1", "")) else (400, b'{"ok":false}')

        Scripted.table[("POST", "/hook")] = (0, verify)
        steps = [{"id": "post", "as": "anon", "sign": {"secret": "whsec_x", "offset_seconds": -3600},
                  "request": {"method": "POST", "path": "/hook", "body": {"id": "evt", "note": "café"}}}]
        checks = [{"step": "post", "field": "status", "op": "eq", "value": 200}]
        log = RunLog()
        result = probes.run_probes(access(scenarios=[self.scenario(steps, checks)]), self.base, log)
        self.assertTrue(result.matrix["scenarios"][0]["ok"])
        header = Scripted.seen[-1]["headers"]["Stripe-Signature"]
        import time
        stamp = int(header.split(",")[0][2:])
        self.assertLess(abs(stamp - (int(time.time()) - 3600)), 30)
        whole_log = "\n".join(entry["body"] for entry in log.entries)
        self.assertNotIn(header, whole_log)
        self.assertNotIn(str(stamp), whole_log)
        self.assertIn('"signed":true', whole_log)

    def test_unreachable_server_gives_not_run_with_the_reason(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        log = RunLog()
        data = access([self.rule("rows>0", {"anon": "deny", "member": "allow"})], [self.scenario([], [])])
        result = probes.run_probes(data, f"http://127.0.0.1:{port}", log)
        self.assertFalse(result.ran)
        self.assertIn("could not be reached", result.reason)
        self.assertEqual({c["observed"] for c in result.matrix["rows"][0]["cells"]}, {"not_run"})
        self.assertEqual({c["ok"] for c in result.matrix["rows"][0]["cells"]}, {None})
        self.assertEqual(result.matrix["scenarios"][0]["observed"], "not_run")
        self.assertEqual(result.contradictions, [])
        self.assertIn('"event":"not_run"', log.entries[-1]["body"])


class AccessFile(unittest.TestCase):
    def write(self, text):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        handle.write(text)
        handle.close()
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_malformed_json_is_a_clear_error(self):
        with self.assertRaises(AuditError) as caught:
            probes.load_access(self.write('{"roles": ["anon"], "rules": [}'))
        self.assertIn("not valid JSON", str(caught.exception))

    def test_missing_parts_and_unknown_vocabulary_are_clear_errors(self):
        with self.assertRaises(AuditError):
            probes.load_access(self.write('{"roles": ["anon"]}'))
        with self.assertRaises(AuditError) as caught:
            probes.load_access(self.write(json.dumps({"roles": ["anon"], "rules": [
                {"id": "A01", "request": {"path": "/"}, "expect": {"anon": "deny"}, "allow_when": "rows>5"}]})))
        self.assertIn("allow_when", str(caught.exception))

    def test_bad_base_url_is_a_clear_error(self):
        with self.assertRaises(AuditError):
            probes.run_probes(access(), "localhost:8787", RunLog())


@unittest.skipUnless(helpers.have_standin() and os.path.isfile(helpers.ACCESS), "the stand-in server is not there yet")
class StandIn(unittest.TestCase):
    """The real owner's statement against the real stand-in, in both variants."""

    @classmethod
    def setUpClass(cls):
        cls.access = probes.load_access(helpers.ACCESS)
        cls.results = {}
        for variant in ("found", "fixed"):
            server, thread = helpers.start_standin(variant)
            try:
                cls.results[variant] = probes.run_probes(cls.access, f"http://127.0.0.1:{server.port}", RunLog())
            finally:
                helpers.stop_standin(server, thread)

    def contradicted(self, variant):
        return sorted(c["probe_id"] for c in self.results[variant].contradictions)

    def test_every_planned_probe_ran(self):
        for variant in ("found", "fixed"):
            self.assertTrue(self.results[variant].ran)
            self.assertEqual(self.results[variant].total, probes.planned(self.access))
            self.assertEqual(self.results[variant].errors, 0)
        self.assertEqual(probes.planned(self.access), 73)

    def test_found_variant_contradicts_the_statement_in_twenty_places(self):
        self.assertEqual(self.contradicted("found"), sorted([
            "A01:staff_a", "A01:owner_a", "A02:owner_b",
            "A03:anon", "A03:staff_a", "A03:owner_a", "A04:anon", "A04:owner_b",
            "A10:staff_a", "A10:owner_a",
            "A12:staff_a", "A12:owner_a", "A13:owner_b",
            "A14:staff_a",
            "S01", "S02", "S03", "S04", "S06", "S07",
        ]))

    def test_contradictions_confirm_the_expected_planted_flaws(self):
        keys = sorted({c["confirms"] for c in self.results["found"].contradictions})
        self.assertEqual(keys, ["P01", "P02", "P03", "P06", "P07", "P08", "P09", "P10"])

    def test_fixed_variant_matches_the_statement_everywhere(self):
        self.assertEqual(self.contradicted("fixed"), [])
        for row in self.results["fixed"].matrix["rows"]:
            for cell in row["cells"]:
                self.assertIs(cell["ok"], True, cell["probe_id"])
        for scenario in self.results["fixed"].matrix["scenarios"]:
            self.assertIs(scenario["ok"], True, scenario["id"])

    def test_controls_pass_in_both_variants(self):
        controls = [str(r["id"]) for r in self.access["rules"] if r.get("confirms") is None]
        controls += [str(s["id"]) for s in self.access["scenarios"] if s.get("confirms") is None]
        for variant in ("found", "fixed"):
            bad = [p for p in self.contradicted(variant) if p.split(":")[0] in controls]
            self.assertEqual(bad, [], variant)

    def test_probes_are_independent_because_of_the_reset(self):
        server, thread = helpers.start_standin("found")
        try:
            again = probes.run_probes(self.access, f"http://127.0.0.1:{server.port}", RunLog())
        finally:
            helpers.stop_standin(server, thread)
        self.assertEqual(sorted(c["probe_id"] for c in again.contradictions), self.contradicted("found"))


if __name__ == "__main__":
    unittest.main()
