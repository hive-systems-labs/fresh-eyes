"""Hash-chained run log.

Line n of the JSONL file is

    {"seq": n, "prev": "<hash of line n-1, or 64 zeros>", "body": "<JSON string>", "hash": "<hex>"}

where hash = sha256(prev + "\\n" + body) over UTF-8 bytes. `body` is stored as a
string so a verifier hashes exactly the bytes it can see; nothing is
canonicalised. All JSON here is written with ensure_ascii=False.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os

ZERO_HASH = "0" * 64
STAGES = ("inventory", "rule", "probe", "eval", "coverage", "retest", "write")


def parse_clock(value: str) -> _dt.datetime:
    """Parse an ISO-8601 UTC time such as 2026-12-12T09:00:00Z."""
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = _dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"not an ISO-8601 time: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_dt.timezone.utc)
    return parsed.astimezone(_dt.timezone.utc)


def format_ts(moment: _dt.datetime, millis: bool = True) -> str:
    moment = moment.astimezone(_dt.timezone.utc)
    if millis:
        return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def chain_hash(prev: str, body: str) -> str:
    return hashlib.sha256((prev + "\n" + body).encode("utf-8")).hexdigest()


def dumps_compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class RunLog:
    """Append-only log. With a fixed clock every ts is that clock plus seq milliseconds."""

    def __init__(self, fixed_clock: _dt.datetime | None = None):
        self.fixed_clock = fixed_clock
        self.entries: list[dict] = []
        self._prev = ZERO_HASH

    def _ts(self, seq: int) -> str:
        if self.fixed_clock is not None:
            return format_ts(self.fixed_clock + _dt.timedelta(milliseconds=seq))
        return format_ts(_dt.datetime.now(_dt.timezone.utc))

    def add(self, stage: str, event: str, **fields) -> int:
        """Append one entry and return its seq (1-based)."""
        if stage not in STAGES:
            raise ValueError(f"unknown stage {stage!r}")
        seq = len(self.entries) + 1
        body_obj = {"ts": self._ts(seq), "stage": stage, "event": event}
        for key in sorted(fields):
            if key in body_obj:
                raise ValueError(f"reserved log field {key!r}")
            body_obj[key] = fields[key]
        body = dumps_compact(body_obj)
        digest = chain_hash(self._prev, body)
        self.entries.append({"seq": seq, "prev": self._prev, "body": body, "hash": digest})
        self._prev = digest
        return seq

    @property
    def head(self) -> str:
        return self._prev

    def lines(self) -> list[str]:
        return [dumps_compact(entry) for entry in self.entries]


class VerifyResult:
    def __init__(self, ok: bool, entries: int, head: str, line: int | None = None, reason: str = ""):
        self.ok = ok
        self.entries = entries
        self.head = head
        self.line = line
        self.reason = reason

    def message(self) -> str:
        if self.ok:
            return f"OK: {self.entries} entries, chain intact, head {self.head}"
        if not self.line:
            return f"FAILED: {self.reason}"
        return f"FAILED at line {self.line}: {self.reason}"


def verify_lines(lines) -> VerifyResult:
    """Check the chain. Reports the first broken line (1-based)."""
    prev = ZERO_HASH
    count = 0
    for number, raw in enumerate(lines, start=1):
        line = raw.rstrip("\r\n")
        if not line.strip():
            return VerifyResult(False, count, prev, number, "empty line")
        try:
            entry = json.loads(line)
        except ValueError:
            return VerifyResult(False, count, prev, number, "the line is not valid JSON")
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(k), str) for k in ("prev", "body", "hash")
        ):
            return VerifyResult(False, count, prev, number, "the line lacks prev, body or hash")
        if set(entry) != {"seq", "prev", "body", "hash"}:
            return VerifyResult(False, count, prev, number, "the line has fields other than seq, prev, body and hash")
        if type(entry.get("seq")) is not int or entry.get("seq") != number:
            return VerifyResult(False, count, prev, number, f"seq is {entry.get('seq')!r}, expected {number}")
        if entry["prev"] != prev:
            return VerifyResult(False, count, prev, number, "prev does not match the hash of the line before")
        if chain_hash(prev, entry["body"]) != entry["hash"]:
            return VerifyResult(False, count, prev, number, "hash does not match prev and body")
        prev = entry["hash"]
        count += 1
    if count == 0:
        return VerifyResult(False, 0, prev, 1, "the log is empty")
    return VerifyResult(True, count, prev)


def report_digest(report: dict) -> str:
    """SHA-256 of the report without its runlog field, in a fixed form, so it can be recomputed."""
    body = {k: v for k, v in report.items() if k != "runlog"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _report_against_log(report_path: str, log_path: str) -> list[str]:
    """The log records every finding as it was written. The report must say the same, and its counts must add up."""
    try:
        with open(report_path, encoding="utf-8") as handle:
            report = json.load(handle)
        with open(log_path, encoding="utf-8") as handle:
            bodies = [json.loads(json.loads(line)["body"]) for line in handle if line.strip()]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [f"cannot compare the report with the log ({exc})"]
    problems = []
    sealed = [b for b in bodies if b.get("stage") == "write" and b.get("event") == "report"]
    if not sealed:
        problems.append("the log has no digest of the report, so edits to the report cannot be ruled out")
    elif sealed[-1].get("sha256") != report_digest(report):
        problems.append("the report was changed after the run: its digest differs from the one in the log")
    problems += _copies_match(report_path, report, log_path)
    written = {b.get("id"): b for b in bodies if b.get("stage") == "write" and b.get("event") == "finding"}
    findings = report.get("findings") if isinstance(report.get("findings"), list) else []
    if len(findings) != len(written):
        problems.append(f"the report has {len(findings)} findings and the log wrote {len(written)}")
    for f in findings:
        if not isinstance(f, dict):
            continue
        w = written.get(f.get("id"))
        if w is None:
            problems.append(f"{f.get('id')} is not in the log")
            continue
        for key in ("rule", "key", "severity", "status"):
            if w.get(key) != f.get(key):
                problems.append(f"{f.get('id')} {key} is {f.get(key)!r} in the report and {w.get(key)!r} in the log")
    summary = report.get("summary") or {}
    real = [f for f in findings if isinstance(f, dict) and f.get("rule") != "coverage-not-inspected"]
    if summary.get("findings") != len(real):
        problems.append(f"summary.findings is {summary.get('findings')} but the report lists {len(real)}")
    if summary.get("not_inspected") != len(findings) - len(real):
        problems.append(f"summary.not_inspected is {summary.get('not_inspected')} but the report lists {len(findings) - len(real)}")
    for name, field_ in (("by_status", "status"), ("by_severity", "severity")):
        for value, count in (summary.get(name) or {}).items():
            actual = sum(1 for f in findings if isinstance(f, dict) and f.get(field_) == value)
            if count != actual:
                problems.append(f"summary.{name}.{value} is {count} but {actual} findings have it")
    matrix = report.get("access_matrix") or {}
    bad = sum(1 for row in matrix.get("rows") or [] for c in row.get("cells") or [] if c.get("ok") is False)
    bad += sum(1 for s in matrix.get("scenarios") or [] if s.get("ok") is False)
    logged_bad = sum(1 for b in bodies if b.get("stage") == "probe" and b.get("ok") is False)
    probes = report.get("probes") or {}
    if probes.get("ran") and (probes.get("contradictions") != bad or bad != logged_bad):
        problems.append(f"probes.contradictions is {probes.get('contradictions')}, the matrix shows {bad} and the log {logged_bad}")
    return problems


def _copies_match(report_path: str, report: dict, log_path: str) -> list[str]:
    """The .md, .js and .md.js files next to the report are written from it; rebuild them and compare."""
    from . import writers   # late import: writers imports this module's neighbours
    folder, label = os.path.dirname(report_path), report.get("label")
    expected = {f"report-{label}.js": writers.report_js(report)}
    markdown = writers.report_markdown(report)
    expected[f"report-{label}.md"] = markdown
    expected[f"report-{label}.md.js"] = writers.report_md_js(report, markdown)
    expected[f"report-{label}.json"] = writers.report_json(report)

    class _Lines:
        def __init__(self, path):
            with open(path, encoding="utf-8") as handle:
                self._lines = [line.rstrip("\n") for line in handle if line.strip()]

        def lines(self):
            return self._lines
    try:
        expected[f"runlog-{label}.js"] = writers.runlog_js(label, _Lines(log_path))
    except OSError:
        pass
    problems = []
    for name, text in expected.items():
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", newline="") as handle:
            if handle.read() != text:
                problems.append(f"{name} does not match the report it was written from")
    return problems


def verify_against_report(result: VerifyResult, report_path: str, log_path: str | None = None) -> VerifyResult:
    """A chain can be intact and still cut short: compare its end with what the report recorded."""
    try:
        with open(report_path, "r", encoding="utf-8") as handle:
            recorded = json.load(handle).get("runlog") or {}
    except (OSError, ValueError, AttributeError) as exc:
        return VerifyResult(False, result.entries, result.head, None, f"cannot read the report {report_path}: {exc}")
    if not result.ok:
        return result
    if recorded.get("entries") != result.entries or recorded.get("head") != result.head:
        return VerifyResult(False, result.entries, result.head, None,
                            f"the chain is intact but does not match the report: the report records "
                            f"{recorded.get('entries')} entries ending in {recorded.get('head')}, the log has "
                            f"{result.entries} ending in {result.head}. Lines were removed or added at the end.")
    problems = _report_against_log(report_path, log_path) if log_path else []
    if problems:
        return VerifyResult(False, result.entries, result.head, None,
                            "the chain is intact but the report does not match what the log recorded: " + "; ".join(problems[:5]))
    result.reason = "matches the report"
    return result


def verify_file(path: str) -> VerifyResult:
    try:
        with open(path, "r", encoding="utf-8", newline="") as handle:
            lines = handle.read().split("\n")
    except OSError as exc:
        return VerifyResult(False, 0, ZERO_HASH, None, f"cannot read {path}: {exc.strerror or exc}")
    except UnicodeDecodeError:
        return VerifyResult(False, 0, ZERO_HASH, None, f"{path} is not UTF-8 text")
    if lines and lines[-1] == "":
        lines.pop()
    return verify_lines(lines)
