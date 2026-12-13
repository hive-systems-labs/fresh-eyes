"""Run log: exact line format, chain, tamper detection, the verify command."""

import hashlib
import json
import os
import tempfile
import unittest

import helpers
from fresh_eyes.runlog import RunLog, ZERO_HASH, chain_hash, parse_clock, verify_file, verify_lines


def sample_log():
    log = RunLog(parse_clock(helpers.CLOCK))
    log.add("inventory", "file", path="app/página.tsx", size=12)
    log.add("rule", "hit", rule="float-money", note="total 4,24 € — naïve")
    log.add("write", "done", findings=2)
    return log


class RunLogFormat(unittest.TestCase):
    def test_line_has_exactly_seq_prev_body_hash(self):
        entry = json.loads(sample_log().lines()[0])
        self.assertEqual(list(entry), ["seq", "prev", "body", "hash"])
        self.assertEqual(entry["seq"], 1)
        self.assertEqual(entry["prev"], ZERO_HASH)
        self.assertIsInstance(entry["body"], str)

    def test_hash_is_sha256_of_prev_newline_body_in_utf8(self):
        for line in sample_log().lines():
            entry = json.loads(line)
            expected = hashlib.sha256((entry["prev"] + "\n" + entry["body"]).encode("utf-8")).hexdigest()
            self.assertEqual(entry["hash"], expected)

    def test_prev_links_to_the_line_before(self):
        entries = [json.loads(line) for line in sample_log().lines()]
        self.assertEqual(entries[1]["prev"], entries[0]["hash"])
        self.assertEqual(entries[2]["prev"], entries[1]["hash"])

    def test_non_ascii_is_written_raw_and_hashes_over_utf8_bytes(self):
        log = sample_log()
        line = log.lines()[1]
        self.assertIn("€", line)
        self.assertIn("—", line)
        self.assertNotIn("\\u", line)
        entry = json.loads(line)
        self.assertIn("€", json.loads(entry["body"])["note"])
        # hashing the UTF-16 or Latin-1 bytes would give another value
        self.assertEqual(entry["hash"], chain_hash(entry["prev"], entry["body"]))
        self.assertTrue(verify_lines(log.lines()).ok)

    def test_body_is_compact_json_starting_with_ts_stage_event(self):
        body = json.loads(sample_log().lines()[0])["body"]
        self.assertTrue(body.startswith('{"ts":"2026-12-12T09:00:00.001Z","stage":"inventory","event":"file"'))
        self.assertNotIn(", ", body.replace("4,24", ""))

    def test_fixed_clock_is_clock_plus_seq_milliseconds(self):
        stamps = [json.loads(json.loads(line)["body"])["ts"] for line in sample_log().lines()]
        self.assertEqual(stamps, ["2026-12-12T09:00:00.001Z", "2026-12-12T09:00:00.002Z", "2026-12-12T09:00:00.003Z"])

    def test_head_is_the_last_hash(self):
        log = sample_log()
        self.assertEqual(log.head, json.loads(log.lines()[-1])["hash"])

    def test_unknown_stage_is_refused(self):
        with self.assertRaises(ValueError):
            RunLog().add("guess", "x")

    def test_without_a_fixed_clock_timestamps_are_real_and_valid(self):
        log = RunLog()
        log.add("write", "done")
        stamp = json.loads(log.entries[0]["body"])["ts"]
        self.assertRegex(stamp, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$")


class RunLogVerify(unittest.TestCase):
    def test_intact_log_verifies(self):
        result = verify_lines(sample_log().lines())
        self.assertTrue(result.ok)
        self.assertEqual(result.entries, 3)

    def test_changed_body_is_reported_at_its_line(self):
        lines = sample_log().lines()
        entry = json.loads(lines[1])
        entry["body"] = entry["body"].replace("float-money", "nothing")
        lines[1] = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        result = verify_lines(lines)
        self.assertFalse(result.ok)
        self.assertEqual(result.line, 2)

    def test_recomputed_hash_breaks_the_next_line(self):
        lines = sample_log().lines()
        entry = json.loads(lines[0])
        entry["body"] = entry["body"].replace("12", "13")
        entry["hash"] = chain_hash(entry["prev"], entry["body"])
        lines[0] = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        result = verify_lines(lines)
        self.assertFalse(result.ok)
        self.assertEqual(result.line, 2)

    def test_removed_line_is_detected(self):
        lines = sample_log().lines()
        del lines[1]
        result = verify_lines(lines)
        self.assertFalse(result.ok)
        self.assertEqual(result.line, 2)

    def test_garbage_and_empty_input_fail_without_raising(self):
        self.assertFalse(verify_lines(["not json"]).ok)
        self.assertFalse(verify_lines([]).ok)
        self.assertFalse(verify_lines(['{"seq":1}']).ok)

    def test_verify_command_passes_then_fails_naming_the_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runlog-x.jsonl")
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write("".join(line + "\n" for line in sample_log().lines()))
            code, out, _ = helpers.run_cli(["verify", path])
            self.assertEqual(code, 0)
            self.assertIn("OK: 3 entries", out)
            data = helpers.read_bytes(path).replace("naïve".encode("utf-8"), b"naive")
            with open(path, "wb") as handle:
                handle.write(data)
            code, out, _ = helpers.run_cli(["verify", path])
            self.assertEqual(code, 1)
            self.assertIn("FAILED at line 2", out)
            self.assertFalse(verify_file(os.path.join(tmp, "missing.jsonl")).ok)

    def test_verify_command_on_a_missing_file_is_a_message_not_a_traceback(self):
        code, out, err = helpers.run_cli(["verify", "no/such/file.jsonl"])
        self.assertEqual(code, 1)
        self.assertIn("cannot read", out)
        self.assertNotIn("Traceback", out + err)


if __name__ == "__main__":
    unittest.main()
