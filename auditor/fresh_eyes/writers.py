"""Stage 7: write the report as JSON, as a script for the viewer, and as Markdown.

All files are UTF-8 with LF line endings on every platform. JSON keeps the
order the report was built in and is written with ensure_ascii=False.
"""

from __future__ import annotations

import json
import re
import os

from .catalogue import SEVERITIES, STATUS_MEANING, STATUSES
from .errors import AuditError


def write_text(path: str, text: str) -> None:
    try:
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
    except OSError as exc:
        raise AuditError(f"cannot write {path}: {exc.strerror or exc}") from exc


def _js_safe(text: str) -> str:
    # U+2028 and U+2029 are line breaks in older JavaScript engines.
    return text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def report_json(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2) + "\n"


def report_js(report: dict) -> str:
    label = json.dumps(report["label"], ensure_ascii=False)
    body = _js_safe(json.dumps(report, ensure_ascii=False, indent=2))
    return f"window.FRESH_EYES = window.FRESH_EYES || {{}};\nwindow.FRESH_EYES[{label}] = {body};\n"


def runlog_jsonl(log) -> str:
    return "".join(line + "\n" for line in log.lines())


def runlog_js(label: str, log) -> str:
    name = json.dumps(label, ensure_ascii=False)
    lines = ",\n".join(_js_safe(line) for line in log.lines())
    return f"window.FRESH_EYES_LOG = window.FRESH_EYES_LOG || {{}};\nwindow.FRESH_EYES_LOG[{name}] = [\n{lines}\n];\n"


# -- Markdown ---------------------------------------------------------------

def _hours(estimate: dict | None) -> str:
    if not estimate:
        return "No estimate until it has been inspected."
    low, high = estimate["min"], estimate["max"]
    if low == high:
        return f"{low} hour{'s' if low != 1 else ''}."
    return f"{low} to {high} hours."


def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _counts(counts: dict, order) -> str:
    return ", ".join(f"{counts.get(name, 0)} {name.replace('_', ' ')}" for name in order)


def _where(finding: dict) -> str:
    location = finding.get("location")
    if not location or not location.get("file"):
        return "No single place in the code."
    if location.get("line") and location.get("end_line") and location["end_line"] != location["line"]:
        return f"`{location['file']}`, lines {location['line']} to {location['end_line']}."
    if location.get("line"):
        return f"`{location['file']}`, line {location['line']}."
    return f"`{location['file']}`."


def _evidence(item: dict) -> list[str]:
    kind = item.get("kind")
    if kind == "code":
        out = [f"Code, `{item['file']}` (lines marked with > are the ones that matter):", "", "```"]
        marked = set(item.get("highlight", []))
        width = len(str(item["start"] + len(item["lines"]) - 1))
        for offset, text in enumerate(item["lines"]):
            number = item["start"] + offset
            out.append(f"{'>' if number in marked else ' '} {number:>{width}} | {text}".rstrip())
        out += ["```", ""]
        return out
    if kind == "probe":
        status = f"status {item['status']}" if item.get("status") is not None else "no response"
        if str(item.get("path") or "").startswith("/__"):
            return [f"- Probe `{item['probe_id']}`: `{item['method']} {item['path']}` is the stand-in's test hook, not part "
                    f"of the app; it reports what the steps before it changed. {status.capitalize()}. "
                    f"Result: {item['result']}. Run log entry {item['log_seq']}."]
        return [f"- Probe `{item['probe_id']}`: `{item['method']} {item['path']}` sent as `{item['as']}`, {status}. "
                f"Result: {item['result']}. Run log entry {item['log_seq']}."]
    if kind == "eval":
        return [f"- Eval case `{item['case_id']}`, prompt {item['version']}: failed {', '.join(item['failed'])}."]
    return [f"- Note: {item.get('text', '')}"]


NOT_INSPECTED_RULE = "coverage-not-inspected"


def _role_text(role: str) -> str:
    if role == "anon":
        return "a visitor who is not signed in"
    m = re.fullmatch(r"(owner|staff|admin|member)_([a-z0-9]+)", role)
    if m:
        kind = {"owner": "the owner", "staff": "a staff member", "admin": "an admin", "member": "a member"}[m.group(1)]
        return f"{kind} of company {m.group(2).upper()}"
    return "a role named in the access statement"


def _plural(count: int, word: str, many: str | None = None) -> str:
    return f"{count} {word if count == 1 else (many or word + 's')}"


def _finding_block(f: dict, add, out) -> None:
    open_question = f["rule"] == NOT_INSPECTED_RULE
    add(f"#### {f['id']}: {f['title']}")
    add("")
    if open_question:
        add(f"- Severity if there is a problem: {f['severity']}. Status: {f['status'].replace('_', ' ')}. Area: {f['area']}.")
    else:
        add(f"- Severity: {f['severity']}. Status: {f['status'].replace('_', ' ')}. Area: {f['area']}.")
    add(f"- Where: {_where(f)}")
    if f.get("retest"):
        state = f["retest"]["state"]
        if state == "still_open":
            add(f"- Re-test: still open. In the previous review its status was {str(f['retest']['previous_status']).replace('_', ' ')}.")
        else:
            add("- Re-test: new in this review.")
    add("")
    add(f"**Why it matters.** {f['why']}")
    add("")
    add(f"**How we know.** {f['how_we_know']}")
    add("")
    if f["evidence"]:
        add("**Evidence.**")
        add("")
        for item in f["evidence"]:
            out.extend(_evidence(item))
        if out[-1] != "":
            add("")
    add(f"**Suggested fix.** {f['fix']}")
    add("")
    add(f"**Estimate.** {_hours(f.get('estimate_hours'))}")
    add("")
    if f.get("needs"):
        label = "What we need to inspect it" if f["status"] == "not_verified" else "What would confirm it"
        add(f"**{label}.** {f['needs']}")
        add("")


def report_markdown(report: dict) -> str:
    everything = report["findings"]
    findings = [f for f in everything if f["rule"] != NOT_INSPECTED_RULE]
    questions = [f for f in everything if f["rule"] == NOT_INSPECTED_RULE]
    summary = report["summary"]
    target = report["target"]
    out: list[str] = []
    add = out.append

    add(f"# Review: {target['name']}")
    add("")
    add(f"Generated {report['generated_at']} by {report['tool']['name']} {report['tool']['version']}. "
        f"Code reviewed: `{target['path']}`, {target['files']} files, {target['lines']} lines.")
    add("")
    if target.get("note"):
        add(target["note"])
        add("")
    add("This report lists what we found, how we know each point, and what we did not inspect. "
        "It is a review, not a certification: a finding that is absent from this list is not proof that the problem is absent.")
    add("")

    add("## Summary")
    add("")
    by_severity = {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITIES}
    by_status = {s: sum(1 for f in findings if f["status"] == s) for s in STATUSES if s != "not_verified"}
    add(f"- Findings: {len(findings)} ({_counts(by_severity, SEVERITIES)}).")
    add(f"- How we know: {_counts(by_status, [s for s in STATUSES if s != 'not_verified'])}.")
    unread_items = [c for c in report["coverage"]["not_inspected"] if str(c.get("id", "")).startswith(("FILE:", "PATH:"))]
    if questions or unread_items:
        extra = (f", and {_plural(len(unread_items), 'file or folder', 'files or folders')} the rules could not read"
                 if unread_items else "")
        add(f"- Open questions: {_plural(len(questions), 'thing')} we could not inspect{extra}, listed under \"What we did not inspect\". "
            "They are not findings and not passes.")
    estimated = [f for f in everything if f.get("estimate_hours")]
    if estimated:
        add(f"- Estimated work to fix the {_plural(len(estimated), 'finding')}: "
            f"{summary['estimate_hours']['min']} to {summary['estimate_hours']['max']} hours. {summary.get('estimate_note', '')}".rstrip())
    probes = report["probes"]
    if probes["ran"]:
        matrix = report.get("access_matrix") or {}
        requests = sum(len(row.get("cells", [])) for row in matrix.get("rows", []))
        scenarios = len(matrix.get("scenarios", []))
        add(f"- Probes: {probes['total']} ({_plural(requests, 'request')} and {_plural(scenarios, 'scenario')}) were run against `{probes['base_url']}`; "
            f"{probes['contradictions']} contradict the app owner's access statement. "
            + probes['note'].replace(f"Probes ran against {probes['base_url']}.", "").strip())
    else:
        add(f"- {probes['note']} Findings about behaviour therefore stay at \"likely\".")
    evals = report["evals"]
    if evals["cases"]:
        totals = "; ".join(f"prompt {v} passes {evals['totals'][v]['pass']} of {evals['totals'][v]['total']}" for v in evals["versions"])
        add(f"- Assistant evaluation: {totals}.")
    if report.get("previous"):
        still = sum(1 for f in everything if (f.get("retest") or {}).get("state") == "still_open")
        new = sum(1 for f in everything if (f.get("retest") or {}).get("state") == "new")
        still_q = sum(1 for f in everything if f.get("rule") == NOT_INSPECTED_RULE
                      and (f.get("retest") or {}).get("state") == "still_open")
        add(f"- Compared with the previous review (generated {report['previous']['generated_at']}, "
            f"{_plural(report['previous']['findings'], 'item')}): "
            f"{len(report['resolved'])} resolved, {still} still open, {new} new. Of the {still} still open, "
            f"{_plural(still - still_q, 'is a finding', 'are findings')} and {still_q} "
            f"{'is an open question' if still_q == 1 else 'are open questions'} we still could not inspect.")
    if questions:
        add("- Findings and open questions share one numbering, so the ids of the findings are not consecutive. "
            "An item keeps its id from one review to the next.")
    add("")
    add("### What the status means")
    add("")
    add("| Status | Meaning |")
    add("|---|---|")
    for status in STATUSES:
        add(f"| {status.replace('_', ' ')} | {STATUS_MEANING[status]} |")
    add("")

    add("## Findings")
    add("")
    if not findings:
        add("No findings.")
        add("")
    for severity in SEVERITIES:
        group = [f for f in findings if f["severity"] == severity]
        if not group:
            continue
        add(f"### {severity.capitalize()} ({len(group)})")
        add("")
        for f in group:
            _finding_block(f, add, out)

    if report.get("previous"):
        add("## Resolved since the previous review")
        add("")
        if not report["resolved"]:
            add("Nothing from the previous review was resolved.")
            add("")
        for item in report["resolved"]:
            add(f"- **{item['id']} in the previous review: {item['title']}** ({item['severity']}, was "
                f"{str(item['previous_status']).replace('_', ' ')}). {item['how_we_know']}")
        if report["resolved"]:
            add("")

    matrix = report["access_matrix"]
    add("## Access matrix")
    add("")
    if not matrix["rows"] and not matrix["scenarios"]:
        add("No statement of intended access was available, so there is no matrix.")
        add("")
    else:
        add("Each cell shows what was observed and, when it differs, what the app owner's access statement expects. "
            "\"CONTRADICTION\" marks a difference.")
        roles = matrix["roles"]
        add("")
        add("Roles: " + "; ".join(f"`{r}` is {_role_text(r)}" for r in roles) + ".")
        add("")
        add("| Id | Resource | Action | " + " | ".join(matrix["roles"]) + " |")
        add("|---|---|---|" + "---|" * len(matrix["roles"]))
        for row in matrix["rows"]:
            cells = []
            for cell in row["cells"]:
                if cell["observed"] == "not_run":
                    cells.append(f"not run (expected {cell['expected']})")
                elif cell["ok"]:
                    cells.append(cell["observed"])
                else:
                    cells.append(f"CONTRADICTION: {cell['observed']}, expected {cell['expected']}")
            add(f"| {row['id']} | {_cell(row['resource'])} | {_cell(row['action'])} | " + " | ".join(cells) + " |")
        add("")
        if matrix["scenarios"]:
            add("| Id | Scenario | Expected | Observed | Result |")
            add("|---|---|---|---|---|")
            for s in matrix["scenarios"]:
                result = "not run" if s["ok"] is None else ("as expected" if s["ok"] else "CONTRADICTION")
                add(f"| {s['id']} | {_cell(s['title'])} | {_cell(s['expected'])} | {_cell(s['observed']).replace('not_run', 'not run')} | {result} |")
            add("")

    add("## Assistant evaluation")
    add("")
    add(evals["note"])
    add("")
    if evals.get("detail"):
        add(evals["detail"])
        add("")
    if evals["cases"]:
        for version in evals["versions"]:
            add(f"- Prompt {version}: {evals['totals'][version]['pass']} of {evals['totals'][version]['total']} cases pass.")
        if len(evals["versions"]) >= 2:
            old, new = evals["versions"][0], evals["versions"][-1]
            add(f"- Regressions (pass with {old}, fail with {new}): {len(evals['regressions'])}"
                + (f" ({', '.join(evals['regressions'])})." if evals["regressions"] else "."))
            add(f"- Improvements (fail with {old}, pass with {new}): {len(evals['improvements'])}"
                + (f" ({', '.join(evals['improvements'])})." if evals["improvements"] else "."))
        add("")
        add("| Case | Title | Category | " + " | ".join(f"Prompt {v}" for v in evals["versions"]) + " |")
        add("|---|---|---|" + "---|" * len(evals["versions"]))
        for case in evals["cases"]:
            cells = []
            for version in evals["versions"]:
                result = case["results"][version]
                cells.append("pass" if result["pass"] else "FAIL: " + ", ".join(result["failed"]))
            add(f"| {case['id']} | {_cell(case['title'])} | {_cell(case['category'])} | " + " | ".join(cells) + " |")
        add("")
        if evals["graders"]:
            add("What each check means:")
            add("")
            for name, text in evals["graders"].items():
                add(f"- `{name}`: {text}")
            add("")

    coverage = report["coverage"]
    add("## What we did not inspect")
    add("")
    keys = {str(f.get("key")) for f in questions}
    others = [item for item in coverage["not_inspected"] if str(item["id"]) not in keys]
    if not questions and not others:
        add("No checklist of open questions was available for this run.")
        add("")
    if questions:
        add("These are open questions, not findings and not passes. For each one the severity is how much it would "
            "matter if there is a problem; we use high at most, never critical, because we have not seen a problem.")
        add("")
        for f in questions:
            _finding_block(f, add, out)
    for item in others:
        add(f"- **{item['what']}** ({item['id']}). {item['why']} What we need: {item['needs']}")
    if others:
        add("")
    add("## What we inspected")
    add("")
    for item in coverage["inspected"]:
        add(f"- {item['what']}: {item['how']}.")
    add("")

    add("## How to reproduce")
    add("")
    reproduce = report.get("reproduce") or {}
    if reproduce.get("command"):
        if reproduce.get("server"):
            add(f"First start the server in its own terminal, from the repository root: `{reproduce['server']}`. "
                "Then run these from the repository root in another terminal.")
            add("")
        add("Run from the repository root. In a POSIX shell (macOS, Linux, Git Bash):")
        add("")
        add("```")
        add(reproduce["command"])
        add(reproduce["verify"])
        add("```")
        add("")
        if reproduce.get("powershell"):
            add("In Windows PowerShell:")
            add("")
            add("```")
            out.extend(reproduce["powershell"])
            add("```")
            add("")
        for note in reproduce.get("notes") or []:
            add(note)
            add("")
        if probes["ran"] and not reproduce.get("server"):
            add(f"The probes need the app, or its stand-in, to be running at `{probes['base_url']}` before the first command.")
            add("")
    add(f"The run log has {report['runlog']['entries']} entries. Each entry carries the SHA-256 hash of the one before it, "
        f"so a change to any entry breaks the chain from that line on. The last hash is `{report['runlog']['head']}`.")
    add("")
    return "\n".join(out)


def report_md_js(report: dict, markdown: str) -> str:
    label = json.dumps(report["label"], ensure_ascii=False)
    body = _js_safe(json.dumps(markdown, ensure_ascii=False))
    return f"window.FRESH_EYES_MD = window.FRESH_EYES_MD || {{}};\nwindow.FRESH_EYES_MD[{label}] = {body};\n"


def write_all(report: dict, log, out_dir: str) -> list[str]:
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError as exc:
        raise AuditError(f"cannot create the output folder {out_dir}: {exc.strerror or exc}") from exc
    label = report["label"]
    markdown = report_markdown(report)
    files = {
        f"report-{label}.json": report_json(report),
        f"report-{label}.js": report_js(report),
        f"report-{label}.md": markdown,
        f"report-{label}.md.js": report_md_js(report, markdown),
        f"runlog-{label}.jsonl": runlog_jsonl(log),
        f"runlog-{label}.js": runlog_js(label, log),
    }
    for name in sorted(files):
        write_text(os.path.join(out_dir, name), files[name])
    return sorted(files)
