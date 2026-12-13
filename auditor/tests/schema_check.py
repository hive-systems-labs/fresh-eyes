"""A small structural validator for the report, following the report schema.

It returns a list of problems (empty when the report is valid). It checks the
keys, the types, the allowed values and the cross references the viewer
relies on. Places where the generated report is more permissive than the
schema example are marked "nullable".
"""

from __future__ import annotations

import re

SEVERITIES = ["critical", "high", "medium", "low"]
STATUSES = ["confirmed", "likely", "not_verified"]
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_report(report) -> list[str]:
    problems: list[str] = []

    def need(obj, key, kind, where, nullable=False):
        if not isinstance(obj, dict) or key not in obj:
            problems.append(f"{where}: missing {key}")
            return None
        value = obj[key]
        if value is None and nullable:
            return None
        ok = _is_int(value) if kind is int else isinstance(value, kind)
        if kind is bool:
            ok = isinstance(value, bool)
        if not ok:
            problems.append(f"{where}.{key}: expected {getattr(kind, '__name__', kind)}, got {type(value).__name__}")
            return None
        return value

    if not isinstance(report, dict):
        return ["report is not an object"]
    if report.get("schema") != 1:
        problems.append("schema must be 1")
    tool = need(report, "tool", dict, "report") or {}
    need(tool, "name", str, "tool")
    need(tool, "version", str, "tool")
    need(report, "label", str, "report")
    target = need(report, "target", dict, "report") or {}
    for key, kind in (("name", str), ("path", str), ("files", int), ("lines", int), ("tree_sha256", str)):
        need(target, key, kind, "target")
    if isinstance(target.get("tree_sha256"), str) and not HEX64.match(target["tree_sha256"]):
        problems.append("target.tree_sha256 is not a sha256")
    generated = need(report, "generated_at", str, "report")
    if generated and not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$", generated):
        problems.append("generated_at is not an ISO time in UTC")

    probes = need(report, "probes", dict, "report") or {}
    need(probes, "ran", bool, "probes")
    need(probes, "base_url", str, "probes", nullable=True)
    need(probes, "note", str, "probes")
    need(probes, "total", int, "probes")
    need(probes, "contradictions", int, "probes")

    summary = need(report, "summary", dict, "report") or {}
    by_severity = need(summary, "by_severity", dict, "summary") or {}
    by_status = need(summary, "by_status", dict, "summary") or {}
    if list(by_severity) != SEVERITIES:
        problems.append("summary.by_severity keys must be critical, high, medium, low in that order")
    if list(by_status) != STATUSES:
        problems.append("summary.by_status keys must be confirmed, likely, not_verified in that order")
    estimate = need(summary, "estimate_hours", dict, "summary") or {}
    need(estimate, "min", int, "summary.estimate_hours")
    need(estimate, "max", int, "summary.estimate_hours")

    findings = need(report, "findings", list, "report") or []
    probe_ids = set()
    matrix = need(report, "access_matrix", dict, "report") or {}
    for row in matrix.get("rows", []) if isinstance(matrix.get("rows"), list) else []:
        for cell in row.get("cells", []):
            probe_ids.add(cell.get("probe_id"))
    for scenario in matrix.get("scenarios", []) if isinstance(matrix.get("scenarios"), list) else []:
        probe_ids.add(scenario.get("id"))
    entries = (report.get("runlog") or {}).get("entries", 0)

    seen_ids: set = set()
    for index, finding in enumerate(findings):
        where = f"findings[{index}]"
        if not isinstance(finding, dict):
            problems.append(f"{where}: not an object")
            continue
        fid = finding.get("id")
        if not isinstance(fid, str) or not re.fullmatch(r"FE-\d{3,}", fid):
            problems.append(f"{where}.id should look like FE-001, got {fid!r}")
        elif fid in seen_ids:
            problems.append(f"{where}.id {fid} is used twice")
        else:
            seen_ids.add(fid)
        for key in ("rule", "title", "area", "why", "fix", "how_we_know"):
            value = need(finding, key, str, where)
            if value is not None and not value.strip():
                problems.append(f"{where}.{key} is empty")
        need(finding, "key", str, where, nullable=True)
        if finding.get("severity") not in SEVERITIES:
            problems.append(f"{where}.severity is {finding.get('severity')!r}")
        if finding.get("status") not in STATUSES:
            problems.append(f"{where}.status is {finding.get('status')!r}")
        location = need(finding, "location", dict, where, nullable=True)
        if location is not None:
            need(location, "file", str, where + ".location", nullable=True)
            need(location, "line", int, where + ".location", nullable=True)
            need(location, "end_line", int, where + ".location", nullable=True)
            if _is_int(location.get("line")) and _is_int(location.get("end_line")) and location["end_line"] < location["line"]:
                problems.append(f"{where}.location ends before it starts")
        hours = need(finding, "estimate_hours", dict, where, nullable=True)
        if hours is not None:
            low, high = need(hours, "min", int, where + ".estimate_hours"), need(hours, "max", int, where + ".estimate_hours")
            if low is not None and high is not None and not (0 < low <= high):
                problems.append(f"{where}.estimate_hours is not a range")
        needs = need(finding, "needs", str, where, nullable=True)
        if finding.get("status") == "confirmed" and needs is not None:
            problems.append(f"{where}: a confirmed finding does not need anything")
        if finding.get("status") in ("likely", "not_verified") and not needs:
            problems.append(f"{where}: a {finding.get('status')} finding must say what would confirm it")
        evidence = need(finding, "evidence", list, where) or []
        if finding.get("status") == "confirmed" and not evidence:
            problems.append(f"{where}: confirmed without evidence")
        for number, item in enumerate(evidence):
            spot = f"{where}.evidence[{number}]"
            kind = item.get("kind") if isinstance(item, dict) else None
            if kind == "code":
                need(item, "file", str, spot)
                start = need(item, "start", int, spot)
                lines = need(item, "lines", list, spot) or []
                highlight = need(item, "highlight", list, spot) or []
                if not lines:
                    problems.append(f"{spot}: no lines")
                if start is not None and any(not _is_int(h) or not (start <= h < start + len(lines)) for h in highlight):
                    problems.append(f"{spot}: highlight outside the excerpt")
                if any(not isinstance(text, str) or "\n" in text for text in lines):
                    problems.append(f"{spot}: lines must be single-line strings")
            elif kind == "probe":
                for key in ("probe_id", "as", "method", "path", "result"):
                    need(item, key, str, spot)
                need(item, "status", int, spot, nullable=True)
                seq = need(item, "log_seq", int, spot)
                if seq is not None and not (1 <= seq <= entries):
                    problems.append(f"{spot}: log_seq {seq} is not in the run log")
                if item.get("probe_id") not in probe_ids:
                    problems.append(f"{spot}: probe {item.get('probe_id')!r} is not in the access matrix")
            elif kind == "eval":
                need(item, "case_id", str, spot)
                need(item, "version", str, spot)
                need(item, "failed", list, spot)
            elif kind == "note":
                need(item, "text", str, spot)
            else:
                problems.append(f"{spot}: unknown kind {kind!r}")
        retest = need(finding, "retest", dict, where, nullable=True)
        if retest is not None:
            if retest.get("state") not in ("still_open", "new"):
                problems.append(f"{where}.retest.state is {retest.get('state')!r}")
            if retest.get("previous_status") not in STATUSES + [None]:
                problems.append(f"{where}.retest.previous_status is {retest.get('previous_status')!r}")

    for name, counts, field in (("by_severity", by_severity, "severity"), ("by_status", by_status, "status")):
        for key, count in counts.items():
            actual = sum(1 for f in findings if isinstance(f, dict) and f.get(field) == key)
            if count != actual:
                problems.append(f"summary.{name}.{key} is {count}, the findings say {actual}")

    for index, item in enumerate(need(report, "resolved", list, "report") or []):
        where = f"resolved[{index}]"
        for key in ("id", "rule", "title", "how_we_know"):
            need(item, key, str, where)
        if item.get("severity") not in SEVERITIES:
            problems.append(f"{where}.severity is {item.get('severity')!r}")
        if item.get("previous_status") not in STATUSES:
            problems.append(f"{where}.previous_status is {item.get('previous_status')!r}")

    roles = need(matrix, "roles", list, "access_matrix") or []
    contradictions = 0
    for index, row in enumerate(need(matrix, "rows", list, "access_matrix") or []):
        where = f"access_matrix.rows[{index}]"
        for key in ("id", "resource", "action"):
            need(row, key, str, where)
        cells = need(row, "cells", list, where) or []
        if [c.get("role") for c in cells] != roles:
            problems.append(f"{where}: cells do not follow the roles")
        for cell in cells:
            if cell.get("expected") not in ("allow", "deny"):
                problems.append(f"{where}: expected is {cell.get('expected')!r}")
            if cell.get("observed") not in ("allow", "deny", "not_run"):
                problems.append(f"{where}: observed is {cell.get('observed')!r}")
            want_ok = None if cell.get("observed") == "not_run" else cell.get("observed") == cell.get("expected")
            if cell.get("ok") is not want_ok:
                problems.append(f"{where}: ok does not match expected and observed for {cell.get('probe_id')}")
            if cell.get("probe_id") != f"{row.get('id')}:{cell.get('role')}":
                problems.append(f"{where}: probe_id {cell.get('probe_id')!r}")
            contradictions += 1 if cell.get("ok") is False else 0
    for index, scenario in enumerate(need(matrix, "scenarios", list, "access_matrix") or []):
        where = f"access_matrix.scenarios[{index}]"
        for key in ("id", "title", "expected", "observed"):
            need(scenario, key, str, where)
        if scenario.get("ok") not in (True, False, None):
            problems.append(f"{where}.ok is {scenario.get('ok')!r}")
        contradictions += 1 if scenario.get("ok") is False else 0
    if _is_int(probes.get("contradictions")) and probes["contradictions"] != contradictions:
        problems.append(f"probes.contradictions is {probes['contradictions']}, the matrix shows {contradictions}")

    evals = need(report, "evals", dict, "report") or {}
    need(evals, "note", str, "evals")
    versions = need(evals, "versions", list, "evals") or []
    need(evals, "graders", dict, "evals")
    totals = need(evals, "totals", dict, "evals") or {}
    need(evals, "regressions", list, "evals")
    need(evals, "improvements", list, "evals")
    cases = need(evals, "cases", list, "evals") or []
    if list(totals) != versions:
        problems.append("evals.totals keys must be the versions")
    for index, case in enumerate(cases):
        where = f"evals.cases[{index}]"
        for key in ("id", "title", "category", "user"):
            need(case, key, str, where)
        results = need(case, "results", dict, where) or {}
        if list(results) != versions:
            problems.append(f"{where}.results keys must be the versions")
        for version, result in results.items():
            need(result, "pass", bool, f"{where}.results.{version}")
            failed = need(result, "failed", list, f"{where}.results.{version}")
            need(result, "reply", str, f"{where}.results.{version}")
            if failed is not None and result.get("pass") is not (len(failed) == 0):
                problems.append(f"{where}.results.{version}: pass and failed disagree")
    for version in versions:
        total = totals.get(version, {})
        passed = sum(1 for c in cases if c.get("results", {}).get(version, {}).get("pass") is True)
        if total.get("pass") != passed or total.get("total") != len(cases):
            problems.append(f"evals.totals.{version} does not match the cases")

    coverage = need(report, "coverage", dict, "report") or {}
    for index, item in enumerate(need(coverage, "inspected", list, "coverage") or []):
        need(item, "what", str, f"coverage.inspected[{index}]")
        need(item, "how", str, f"coverage.inspected[{index}]")
    for index, item in enumerate(need(coverage, "not_inspected", list, "coverage") or []):
        for key in ("id", "what", "why", "needs"):
            need(item, key, str, f"coverage.not_inspected[{index}]")

    runlog = need(report, "runlog", dict, "report") or {}
    need(runlog, "entries", int, "runlog")
    head = need(runlog, "head", str, "runlog")
    if head and not HEX64.match(head):
        problems.append("runlog.head is not a sha256")
    return problems
