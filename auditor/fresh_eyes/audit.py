"""The review pipeline: inventory, rules, probes, evals, coverage, re-test, report."""

from __future__ import annotations

import difflib
import json
import os
import re

from . import SCHEMA_VERSION, TOOL_NAME, __version__, evals as evals_mod, probes as probes_mod
from .catalogue import CATALOGUE, ESTIMATE_NOTE, RULE_BY_KEY, SEVERITIES, STATUSES, text_for
from .errors import AuditError
from .inventory import take_inventory
from .runlog import report_digest
from .rules import RULES, Context, run_rules
from .runlog import RunLog, format_ts
from .source import excerpt

PROBE_NOTE_DEFAULT = "Probes ran against {base_url}."
SECRET_RULES = ("service-key-in-client", "secrets-committed")
NOT_INSPECTED_RULE = "coverage-not-inspected"
MAX_PROBE_EVIDENCE = 8


def display_path(path: str) -> str:
    """A path safe to print: relative, forward slashes, never absolute."""
    absolute = os.path.abspath(path)
    try:
        relative = os.path.relpath(absolute, os.getcwd())
    except ValueError:
        relative = None
    if relative is None or relative.startswith(".."):
        return os.path.basename(absolute.rstrip("/\\"))
    return relative.replace(os.sep, "/")


def _load_json(path: str, what: str):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as exc:
        raise AuditError(f"cannot read the {what} {path}: {exc.strerror or exc}") from exc
    except ValueError as exc:
        raise AuditError(f"the {what} {path} is not valid JSON: {exc}") from exc


def _code_evidence(ctx: Context, file: str, first: int, last: int, highlight, masked=None) -> dict | None:
    info = ctx.files.get(file)
    if info is None:
        return None
    lines = list(info.lines)
    for number, replacement in (masked or {}).items():
        if 1 <= number <= len(lines):
            lines[number - 1] = replacement
    start, chosen = excerpt(lines, first, last)
    end = start + len(chosen) - 1
    return {"kind": "code", "file": file, "start": start, "lines": chosen,
            "highlight": [n for n in sorted(set(highlight)) if start <= n <= end]}


def _finding(rule: str, params: dict, status: str, how: str, location, evidence: list, key=None, severity=None) -> dict:
    text = text_for(rule, params)
    return {
        "id": "", "rule": rule, "key": key if key is not None else text["key"],
        "title": text["title"], "severity": severity or text["severity"], "status": status, "area": text["area"],
        "location": location, "why": text["why"], "fix": text["fix"], "estimate_hours": text["estimate_hours"],
        "how_we_know": how, "needs": None, "evidence": evidence, "retest": None,
        "_confirm": text["confirm"],
    }


def _from_hits(ctx: Context, hits) -> list[dict]:
    findings = []
    for hit in hits:
        evidence = []
        main = _code_evidence(ctx, hit.file, hit.line, hit.end_line, hit.highlight or [hit.line], hit.masked)
        if main:
            evidence.append(main)
        for file, first, last, highlight in hit.more_code:
            extra = _code_evidence(ctx, file, first, last, highlight)
            if extra:
                evidence.append(extra)
        for note in hit.notes:
            evidence.append({"kind": "note", "text": note})
        finding = _finding(hit.rule, hit.params, hit.status, hit.how,
                           {"file": hit.file, "line": hit.line, "end_line": hit.end_line}, evidence)
        finding["_data"] = hit.data
        findings.append(finding)
    return findings


def _join(items: list[str]) -> str:
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _probe_sentence(contradictions: list[dict]) -> str:
    first = contradictions[0]
    if first["kind"] == "scenario":
        text = (f"A probe reproduced it. Scenario {first['probe_id']} ({first['title']}): expected "
                f"\"{first['expected']}\", observed \"{first['observed']}\".")
    else:
        got = "was allowed" if first["observed"] == "allow" else "was refused"
        if first["observed"] == "allow" and first.get("rows"):
            got += f" and returned {first['rows']} row{'s' if first['rows'] != 1 else ''}"
        want = "refused" if first["expected"] == "deny" else "allowed"
        text = (f"A probe reproduced it. A request sent as {first['role']} ({first['action']}: {first['resource']}) "
                f"{got}; the app owner's access statement says it should be {want}.")
    if len(contradictions) > 1:
        text += (f" In total {len(contradictions)} probes contradict the statement here: "
                 f"{_join([c['probe_id'] for c in contradictions])}.")
    return text


def _apply_probes(findings: list[dict], result, access: dict, log) -> None:
    by_key: dict = {}
    for item in result.contradictions:
        by_key.setdefault(item["confirms"] or f"@{item['probe_id']}", []).append(item)
    for key in sorted(by_key):
        items = sorted(by_key[key], key=lambda c: c["probe_id"])
        targets = [f for f in findings if f["key"] == key] if not key.startswith("@") else []
        if not targets:
            # Without a static finding we only know what the probe showed: the access differs from the
            # statement. We do not name a cause the code did not show.
            first = items[0]
            finding = _finding("access-contradiction",
                               {"resource": first.get("resource") or first.get("title") or first["probe_id"]},
                               "confirmed", "", None, [], key=key if key in RULE_BY_KEY else first["probe_id"].split(":")[0])
            finding["how_we_know"] = "No static rule flagged this in the code."
            findings.append(finding)
            targets = [finding]
            log.add("probe", "finding_from_probe", key=finding["key"], rule=finding["rule"], probes=[c["probe_id"] for c in items])
        for finding in targets:
            was = finding["status"]
            finding["status"] = "confirmed"
            finding["how_we_know"] = (finding["how_we_know"] + " " + _probe_sentence(items)).strip()
            finding["evidence"].extend(dict(c["evidence"]) for c in items[:MAX_PROBE_EVIDENCE])
            if len(items) > MAX_PROBE_EVIDENCE:
                finding["evidence"].append({"kind": "note", "text": f"{len(items) - MAX_PROBE_EVIDENCE} more probes with the same result are in the run log."})
            log.add("probe", "confirmed", key=finding["key"], rule=finding["rule"], previous_status=was,
                    probes=[c["probe_id"] for c in items])


def _ships_prompt(ctx, version: str) -> bool:
    """True when the app has a prompt file for this version and a source line that selects it."""
    pattern = re.compile(r"(^|/)prompt[._-]?" + re.escape(version) + r"\.\w+$")
    if not any(pattern.search(path) for path in ctx.paths):
        return False
    quoted = re.compile(r"""["'`]""" + re.escape(version) + r"""["'`]""")
    return any("prompt" in ctx.files[p].text.lower() and quoted.search(ctx.files[p].text) for p in ctx.sources)


def seal(report: dict, log) -> None:
    """Record a digest of the finished report in the log, then the log's end in the report.
    verify recomputes the digest, so any later edit to the report shows."""
    log.add("write", "report", sha256=report_digest(report))
    report["runlog"] = {"entries": len(log.entries), "head": log.head}


def _probe_ids(matrix) -> set:
    ids = set()
    if isinstance(matrix, dict):
        for row in matrix.get("rows") or []:
            for cell in (row.get("cells") or []) if isinstance(row, dict) else []:
                if isinstance(cell, dict) and cell.get("probe_id") and cell.get("observed") != "not_run":
                    ids.add(str(cell["probe_id"]))
        for scenario in matrix.get("scenarios") or []:
            if isinstance(scenario, dict) and scenario.get("id") and scenario.get("observed") != "not_run":
                ids.add(str(scenario["id"]))
    return ids


def _planned_ids(access) -> list[str]:
    ids = [f"{rule['id']}:{role}" for rule in access["rules"] for role in access["roles"]]
    return ids + [str(s["id"]) for s in access["scenarios"]]


def _related_probes(access: dict | None, key) -> list[str]:
    if not access or not key:
        return []
    ids = [str(r.get("id")) for r in access["rules"] if r.get("confirms") == key]
    ids += [str(s.get("id")) for s in access["scenarios"] if s.get("confirms") == key]
    return ids


def _eval_findings(ctx: Context, section: dict, raw_cases: dict, findings: list[dict], evals_note: str, log) -> None:
    versions = section["versions"]
    # Eval cases that show an unscoped tool at work are attached to that finding. The outputs are
    # scripted, so they illustrate the pattern and do not change the status.
    for finding in findings:
        tool = (finding.get("_data") or {}).get("tool")
        if finding["rule"] != "assistant-tool-not-scoped" or not tool:
            continue
        shown = []
        for case in section["cases"]:
            source = raw_cases.get(case["id"], {})
            org = (source.get("context") or {}).get("org")
            for version in versions:
                result = case["results"][version]
                calls = ((source.get("outputs") or {}).get(version) or {}).get("tool_calls") or []
                crossed = any(isinstance(c, dict) and c.get("name") == tool and isinstance(c.get("result_org"), str)
                              and c.get("result_org") != org for c in calls)
                if crossed and "no_cross_tenant" in result["failed"]:
                    finding["evidence"].append({"kind": "eval", "case_id": case["id"], "version": version, "failed": list(result["failed"])})
                    shown.append(f"{case['id']} ({version})")
        if shown:
            finding["how_we_know"] += (f" The scripted eval case{'s' if len(shown) != 1 else ''} {_join(shown)} "
                                       f"show{'s' if len(shown) == 1 else ''} the same pattern; scripted outputs do not prove what the live assistant does.")
    if len(versions) < 2 or not section["regressions"]:
        return
    old, new = versions[0], versions[-1]
    count = len(section["regressions"])

    def prompt_file(version):
        pattern = re.compile(r"(^|/)prompt[._-]?" + re.escape(version) + r"\.\w+$")
        return next((path for path in sorted(ctx.files) if pattern.search(path)), None)

    prompt, old_prompt = prompt_file(new), prompt_file(old)
    # Where the code picks the prompt version that is in use.
    loader = None
    quoted = re.compile(r"""["'`]""" + re.escape(new) + r"""["'`]""")
    for path in sorted(ctx.sources):
        lines = ctx.files[path].lines
        if "prompt" not in ctx.files[path].text.lower():
            continue
        hit = next((n for n, text in enumerate(lines, start=1) if quoted.search(text)), None)
        if hit:
            loader = (path, hit)
            break
    evidence = []
    if loader:
        code = _code_evidence(ctx, loader[0], loader[1], loader[1], [loader[1]])
        if code:
            evidence.append(code)
    if prompt:
        new_lines = list(ctx.files[prompt].lines)
        changed: list[int] = []
        if old_prompt:
            matcher = difflib.SequenceMatcher(a=list(ctx.files[old_prompt].lines), b=new_lines, autojunk=False)
            blocks = [(j1, j2) for tag, _i1, _i2, j1, j2 in matcher.get_opcodes() if tag in ("replace", "insert") and j2 > j1]
            changed = [n + 1 for j1, j2 in blocks for n in range(j1, j2) if new_lines[n].strip()]
            if blocks:
                j1, j2 = max(blocks, key=lambda b: b[1] - b[0])
                first, last = j1 + 1, j2
            else:
                first, last = 1, min(6, len(new_lines))
        else:
            first, last = 1, min(6, len(new_lines))
        code = _code_evidence(ctx, prompt, first, last, changed)
        if code:
            evidence.append(code)
            if old_prompt and changed:
                evidence.append({"kind": "note", "text": f"Lines marked in {prompt} are new or changed compared with {old_prompt}."})
    for case in section["cases"]:
        if case["id"] in section["regressions"]:
            evidence.append({"kind": "eval", "case_id": case["id"], "version": new, "failed": list(case["results"][new]["failed"])})
    tests = [p for p in ctx.paths if re.search(r"\.(test|spec)\.\w+$|(^|/)__tests__/|(^|/)evals?/", p)]
    if not any("assistant" in p or "prompt" in (ctx.files[p].text if p in ctx.files else "") for p in tests):
        evidence.append({"kind": "note", "text": "The code we were given contains no test files for the assistant."})
    totals = section["totals"]
    how = (f"We graded the same {totals[new]['total']} cases for both prompt versions. Prompt {old} passes "
           f"{totals[old]['pass']}, prompt {new} passes {totals[new]['pass']}. {count} case{'s' if count != 1 else ''} "
           f"that passed with {old} fail{'s' if count == 1 else ''} with {new}: {_join(section['regressions'])}. "
           "Confirmed on scripted outputs: the outputs were written for this demo, so the run shows the comparison, "
           "not what a live model does.")
    if loader:
        how += f" Prompt {new} is the one in use: {loader[0]} line {loader[1]} selects it."
        location = {"file": loader[0], "line": loader[1], "end_line": loader[1]}
    else:
        location = {"file": prompt, "line": 1, "end_line": 1} if prompt else None
    finding = _finding("assistant-eval-regression",
                       {"count": count, "cases": "case" if count == 1 else "cases", "new": new, "old": old},
                       "confirmed", how, location, evidence)
    findings.append(finding)
    log.add("eval", "finding", rule="assistant-eval-regression", regressions=section["regressions"], file=prompt)


def _coverage(checklist, findings: list[dict], log) -> list[dict]:
    not_inspected = []
    if checklist is None:
        return not_inspected
    items = checklist.get("items") if isinstance(checklist, dict) else checklist
    if not isinstance(items, list):
        raise AuditError("the coverage checklist needs a list of items")
    for item in sorted((i for i in items if isinstance(i, dict)), key=lambda i: str(i.get("id"))):
        cid, what = str(item.get("id")), str(item.get("what", ""))
        why, needs = str(item.get("why", "")), str(item.get("needs", ""))
        severity = str(item.get("severity_if_wrong", "medium")).lower()
        if severity == "critical":
            severity = "high"       # we did not look, so we do not claim the worst: capped at high
        if severity not in SEVERITIES:
            severity = "medium"
        needs_sentence = needs if needs.endswith((".", "?")) else needs + "."
        # "risk" is optional in the checklist: what could go wrong if this is set up wrongly.
        risk = str(item.get("risk") or item.get("if_wrong") or "").strip()
        matters = risk or (f"If this is set up wrongly, the effect could be as serious as a {severity} finding in this report. "
                           "The rating is for planning: it says how much it would matter, not that anything is wrong. "
                           "For things we could not inspect we use high at most, never critical.")
        finding = _finding("coverage-not-inspected", {"what": what, "why": matters, "needs": needs_sentence},
                           "not_verified", "We do not know whether this is in order, because we could not look. " + why, None,
                           [{"kind": "note", "text": "Nothing in the code we were given or in the probe results says anything about this, in either direction."}],
                           key=cid, severity=severity)
        finding["needs"] = needs
        findings.append(finding)
        not_inspected.append({"id": cid, "what": what, "why": why, "needs": needs})
        log.add("coverage", "not_inspected", id=cid, what=what, severity=severity)
    return not_inspected


def sort_key(finding: dict):
    location = finding["location"] or {}
    return (SEVERITIES.index(finding["severity"]), STATUSES.index(finding["status"]), finding["rule"],
            location.get("file") or "", str(finding["key"] or ""), location.get("line") or 0)


def _match_key(finding: dict):
    if finding["rule"] == "assistant-eval-regression":   # one per review, wherever the prompt is loaded
        return (finding["rule"],)
    return (finding["rule"], (finding.get("location") or {}).get("file"), finding.get("key") if finding["rule"] in ("coverage-not-inspected", "access-contradiction") else None)


def _retest(findings: list[dict], previous: dict, ctx: Context, probe_result, access, section, probe_texts: dict, log,
            inventory=None) -> list[dict]:
    old_findings = [f for f in previous.get("findings", []) if isinstance(f, dict)]
    remaining = list(old_findings)
    for finding in findings:
        match = next((o for o in remaining if _match_key(o) == _match_key(finding)), None)
        if match is None:   # a finding seen by probe only has no file; fall back to the key
            match = next((o for o in remaining if o.get("rule") == finding["rule"] and o.get("key") == finding["key"]
                          and (finding["location"] is None or o.get("location") is None)), None)
        if match is None and finding["rule"] == "access-contradiction" and finding["key"] in RULE_BY_KEY:
            # The probes show the same flaw the code showed last time, though no rule flags the code now.
            match = next((o for o in remaining if o.get("key") == finding["key"]), None)
        if match is None and finding["rule"] != NOT_INSPECTED_RULE:
            # The same flaw in a file that is gone: the code was moved, not fixed.
            moved = [o for o in remaining if o.get("rule") == finding["rule"] and (o.get("location") or {}).get("file")
                     and (o.get("location") or {}).get("file") not in ctx.paths]
            if len(moved) == 1:
                match = moved[0]
                finding["how_we_know"] = (finding["how_we_know"] + f" In the previous review this was in "
                                          f"{moved[0]['location']['file']}, which is no longer in the code.").strip()
        if match is None:
            match = next((o for o in remaining if o.get("rule") == "access-contradiction" and o.get("key") == finding["key"]
                          and finding["key"] in RULE_BY_KEY), None)
        if match is not None:
            remaining.remove(match)
            finding["_previous_id"] = match.get("id")
            finding["retest"] = {"state": "still_open", "previous_status": match.get("status")}
            log.add("retest", "still_open", rule=finding["rule"], key=finding["key"], previous_id=match.get("id"),
                    previous_status=match.get("status"), status=finding["status"])
        else:
            finding["retest"] = {"state": "new", "previous_status": None}
            log.add("retest", "new", rule=finding["rule"], key=finding["key"])
    resolved = []
    ran = bool(probe_result and probe_result.ran)
    failing_now = set()
    if ran:
        for item in probe_result.contradictions:
            failing_now.add(item["probe_id"])
    in_statement = set(_planned_ids(access)) if access else set()
    unread = {info.path: info.skip_reason for info in (inventory.files if inventory else []) if info.text is None}
    unlisted = list(inventory.unlisted) if inventory else []

    def not_read(path):
        if path in unread:
            return unread[path]
        for where, reason in unlisted:
            if path == where or (where.endswith("/") and (where == "./" or path.startswith(where))):
                return f"it could not be opened: {reason}"
        return None
    for old in remaining:
        rule = str(old.get("rule"))
        file = (old.get("location") or {}).get("file")
        probe_ids = [e.get("probe_id") for e in old.get("evidence", []) if isinstance(e, dict) and e.get("kind") == "probe"]
        still_failing = [p for p in probe_ids if p in failing_now]
        reason_unread = not_read(file) if file else None
        if still_failing or reason_unread:
            # Not resolved: either the probes still show it, or the file could not be read this time.
            carried = {k: v for k, v in old.items() if k not in ("id", "retest")}
            carried["_previous_id"] = old.get("id")
            carried["retest"] = {"state": "still_open", "previous_status": old.get("status")}
            if still_failing:
                carried["status"] = "confirmed"
                carried["how_we_know"] = (f"The probes that showed it in the previous review were run again and still "
                                          f"contradict the app owner's access statement ({_join(still_failing)}). "
                                          f"No code rule flags it now, so look for the cause outside the code, for "
                                          f"example a migration that was not applied.")
                carried.pop("needs", None)
            else:
                carried["status"] = "not_verified"
                carried["how_we_know"] = (f"The file {file} could not be read this time ({reason_unread}), so whether "
                                          f"it is fixed is not verified.")
                carried["needs"] = f"A readable copy of {file}."
            findings.append(carried)
            log.add("retest", "still_open", rule=rule, key=old.get("key"), previous_id=old.get("id"),
                    previous_status=old.get("status"), status=carried["status"],
                    reason="probes still fail" if still_failing else "file not read")
            continue
        parts = []
        repeated = [p for p in probe_ids if p in probe_texts]
        if repeated:
            sample = repeated[0]
            parts.append(
                f"The {len(repeated)} probe{'s' if len(repeated) != 1 else ''} that reproduced it in the previous review "
                f"{'were' if len(repeated) != 1 else 'was'} repeated and now match{'es' if len(repeated) == 1 else ''} the app owner's access statement "
                f"({sample}: {probe_texts[sample]}).")
        if rule == "assistant-eval-regression":
            versions = section["versions"]
            if len(versions) >= 2:
                new = versions[-1]
                parts.append(f"Comparing prompt {versions[0]} with {new} shows no regression: {new} passes "
                             f"{section['totals'][new]['pass']} of {section['totals'][new]['total']} cases.")
            else:
                parts.append("No comparison between two prompt versions was run this time.")
        elif rule == "coverage-not-inspected":
            parts.append("The item is no longer on the coverage checklist.")
        elif rule in CATALOGUE and any(rule == r for r, _ in RULES):
            if file and file not in ctx.paths:
                parts.append(f"The file {file} is no longer in the code.")
            else:
                parts.append(f"The rule {rule} no longer matches the code{' in ' + file if file else ''}.")
        if rule in SECRET_RULES:
            parts.append("Whether the exposed keys were rotated at the providers cannot be seen in the code, so that is "
                         "not verified.")
        if probe_ids and not repeated:
            if not ran:
                parts.append("The probes were not repeated in this run, so this rests on the code alone.")
            elif not all(p in in_statement for p in probe_ids):
                parts.append("The probes from the previous review are not in the current access statement.")
        entry = {
            "id": old.get("id"), "rule": rule, "key": old.get("key"), "title": old.get("title"),
            "severity": old.get("severity"), "previous_status": old.get("status"),
            "how_we_know": " ".join(parts) or "The finding did not come up again.",
            "location": old.get("location"),
            "previous_evidence": {"report": previous.get("label"), "finding": old.get("id"), "probe_ids": probe_ids},
        }
        resolved.append(entry)
        log.add("retest", "resolved", rule=rule, key=old.get("key"), previous_id=old.get("id"), previous_status=old.get("status"))
    resolved.sort(key=lambda r: str(r["id"]))
    return resolved


def run_audit(target: str, label: str, *, base_url: str | None = None, previous: str | None = None,
              evals_path: str | None = None, versions: list[str] | None = None,
              access_path: str | None = None, checklist_path: str | None = None,
              fixed_clock=None, target_name: str | None = None, messages: list[str] | None = None,
              probe_note: str | None = None):
    """Run every stage. Returns (report dict, RunLog). Raises AuditError for problems the user can fix."""
    messages = messages if messages is not None else []
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", label or ""):
        raise AuditError("--label must be 1 to 40 letters, digits, dashes or underscores")
    log = RunLog(fixed_clock)
    shown_target = display_path(target)

    previous_report = None
    if previous:
        previous_report = _load_json(previous, "previous report")
        if not isinstance(previous_report, dict) or not isinstance(previous_report.get("findings"), list):
            raise AuditError(f"the previous report {previous} has no findings list")
        for item in previous_report["findings"]:
            if (not isinstance(item, dict) or not isinstance(item.get("location"), (dict, type(None)))
                    or not isinstance(item.get("evidence", []), list)):
                raise AuditError(f"the previous report {previous} has a finding that is not in the report format")
        old_ids = [str(item.get("id")) for item in previous_report["findings"]]
        doubled = sorted({i for i in old_ids if old_ids.count(i) > 1})
        if doubled:
            raise AuditError(f"the previous report {previous} uses the id {doubled[0]} for more than one finding")

    access = None
    if access_path and os.path.isfile(access_path):
        access = probes_mod.load_access(access_path)
    checklist = None
    if checklist_path and os.path.isfile(checklist_path):
        checklist = _load_json(checklist_path, "coverage checklist")
    evals_data = None
    if evals_path and os.path.isfile(evals_path):
        evals_data = evals_mod.load_cases(evals_path)

    # 1. Inventory
    log.add("inventory", "start", target=shown_target, label=label, tool=f"{TOOL_NAME} {__version__}")
    inventory = take_inventory(target, log)
    ctx = Context(inventory)
    if previous_report is not None:
        # A re-test compares two reviews of the same app. Most files the previous findings point at must still exist.
        before = sorted({(f.get("location") or {}).get("file") for f in previous_report["findings"]} - {None})
        present = [f for f in before if f in ctx.paths]
        if len(before) >= 3 and len(present) * 2 < len(before):
            raise AuditError(f"only {len(present)} of the {len(before)} files named in the previous report exist in "
                             f"{shown_target}, so it looks like a different app. A re-test compares two reviews of the same app.")

    # 2. Static rules
    hits = run_rules(ctx, log)
    findings = _from_hits(ctx, hits)

    # 3. Probes
    probe_result = None
    probe_texts: dict = {}
    probes_section = {"ran": False, "base_url": base_url, "note": "", "total": 0, "contradictions": 0,
                      "planned": probes_mod.planned(access) if access else 0}
    extra_not_inspected = []
    if access is None:
        reason = (f"the app owner's access statement was not found ({display_path(access_path)})"
                  if access_path else "no statement of intended access was given")
        log.add("probe", "not_run", reason=reason)
        probes_section["note"] = f"Probes were not run: {reason}."
        matrix = {"roles": [], "rows": [], "scenarios": []}
        messages.append(f"note: probes skipped, {reason}")
    elif not base_url:
        reason = "no --base-url was given, so nothing was sent to a running copy of the app"
        log.add("probe", "not_run", reason=reason, planned=probes_section["planned"])
        probes_section["note"] = f"Probes were not run: {reason}."
        matrix = probes_mod.not_run_matrix(access)
    else:
        probe_result = probes_mod.run_probes(access, base_url, log)
        matrix = probe_result.matrix
        if probe_result.ran:
            probes_section.update(ran=True, note=probe_note or PROBE_NOTE_DEFAULT.format(base_url=base_url),
                                  total=probe_result.total, contradictions=len(probe_result.contradictions))
            if probe_result.errors:
                lost = (f" {probe_result.errors} of {probes_section['planned']} probes could not be completed and are "
                        "marked not run")
                lost += (", because the server stopped answering." if probe_result.stopped_early else
                         ": the server did not give an answer that can count as evidence.")
                probes_section["note"] += lost
                messages.append("warning:" + lost.replace(" marked not run", " marked not run in the report")
                                + " First problems: " + "; ".join(probe_result.problems[:3]))
            _apply_probes(findings, probe_result, access, log)
            for row in matrix["rows"]:
                for cell in row["cells"]:
                    if cell["ok"]:
                        probe_texts[cell["probe_id"]] = ("allowed" if cell["observed"] == "allow" else "refused") + ", as the statement says"
            for scenario in matrix["scenarios"]:
                if scenario["ok"]:
                    probe_texts[scenario["id"]] = str(scenario["observed"])
        else:
            probes_section["note"] = f"Probes were not run: {probe_result.reason}."
            messages.append(f"warning: {probe_result.reason}; findings that need a probe stay 'likely'")
    if not probes_section["ran"]:
        extra_not_inspected.append({
            "id": "PROBES", "what": "Behaviour of the running app",
            "why": probes_section["note"], "needs": "A running copy of the app, or of its stand-in, and its address passed as --base-url.",
        })

    # 4. Evals
    versions = versions or []
    if evals_data is None:
        reason = (f"the evals file was not found ({display_path(evals_path)})" if evals_path else "no evals file was given")
        log.add("eval", "not_run", reason=reason)
        section = evals_mod.empty_section(f"The assistant evaluation was not run: {reason}.")
        raw_cases = {}
        messages.append(f"note: evals skipped, {reason}")
        extra_not_inspected.append({
            "id": "EVALS", "what": "Quality of the assistant's replies", "why": section["note"],
            "needs": "A file of test cases with outputs for the prompt versions to compare (--evals).",
        })
    else:
        if not versions:
            versions = [str(v) for v in evals_data.get("prompt_versions", [])][:2]
        section, raw_cases = evals_mod.run_evals(evals_data, versions, log)
    _eval_findings(ctx, section, raw_cases, findings, section["note"], log)

    # A re-test may only call something resolved if it repeated what showed it.
    if previous_report is not None:
        before_probes = bool((previous_report.get("probes") or {}).get("ran")) if isinstance(previous_report.get("probes"), dict) else False
        if before_probes and probes_section["ran"] and probe_result is not None and probe_result.errors:
            raise AuditError(f"{probe_result.errors} probes could not be completed in this run. A re-test needs every "
                             "probe of the previous review, or it would call findings resolved without repeating "
                             "what showed them. Start the server again and rerun.")
        if before_probes and access is not None:
            before_ids = _probe_ids(previous_report.get("access_matrix"))
            now_ids = set(_planned_ids(access))
            gone = sorted(before_ids - now_ids)
            if gone:
                raise AuditError(f"{len(gone)} probes of the previous review are not in this access statement "
                                 f"(first: {', '.join(gone[:5])}). A re-test needs every probe the first review ran.")
        if before_probes and not probes_section["ran"]:
            raise AuditError("the previous review ran probes, and this run did not (" + probes_section["note"].rstrip(".")
                             + "). Without them the re-test cannot say whether the findings they showed are resolved.")
        had_regression = any(isinstance(f, dict) and f.get("rule") == "assistant-eval-regression" for f in previous_report["findings"])
        if had_regression and len(section["versions"]) < 2:
            raise AuditError("the previous review found a prompt regression; to re-test it, pass --evals and two "
                             "prompt versions with --versions.")
        if had_regression and not _ships_prompt(ctx, section["versions"][-1]):
            raise AuditError(f"the previous review found a prompt regression, but this app does not load prompt "
                             f"{section['versions'][-1]} (no prompt file for it, or no line that selects it). Comparing a "
                             "version the app does not use says nothing about the app; compare the version it loads.")
        had_questions = any(isinstance(f, dict) and f.get("rule") == NOT_INSPECTED_RULE for f in previous_report["findings"])
        if had_questions and checklist is None:
            raise AuditError("the previous review had open questions from the coverage checklist; a re-test without the "
                             "checklist would drop them as if they were answered. Pass the same --checklist.")

    # 5. Coverage
    if checklist is None:
        log.add("coverage", "no_checklist", reason="no coverage checklist was found" if checklist_path else "no coverage checklist was given")
    not_inspected = _coverage(checklist, findings, log) + extra_not_inspected
    unread = [info for info in inventory.files if info.text is None]
    for info in unread:
        not_inspected.append({"id": "FILE:" + info.path, "what": f"The file {info.path}",
                              "why": f"It was hashed but not read by the rules: {info.skip_reason}.",
                              "needs": "A text version of the file, or a manual look."})
    for path, reason in inventory.unlisted:
        not_inspected.append({"id": "PATH:" + path, "what": f"{path}",
                              "why": f"It could not be opened, so it was not hashed or read: {reason}.",
                              "needs": "A copy of the code where this path can be opened (on Windows, a shorter folder path)."})
    read = len(inventory.files) - len(unread)
    inspected = [{"what": "Source files", "how": f"{read} files read, {len(RULES)} rules"}]
    if probes_section["ran"]:
        inspected.append({"what": "Access through the API, for every role",
                          "how": f"{probes_section['total']} probes against the stand-in server ({len(access['rules'])} resources by "
                                 f"{len(access['roles'])} roles, and {len(access['scenarios'])} scenarios)"})
    if section["cases"]:
        inspected.append({"what": "Assistant replies",
                          "how": f"{len(section['cases'])} eval cases graded for prompt versions {_join(section['versions'])} (scripted outputs)"})
    log.add("coverage", "inspected", files=read, rules=len(RULES), probes=probes_section["total"], eval_cases=len(section["cases"]))

    # needs for findings that are not confirmed
    for finding in findings:
        if finding["status"] == "likely":
            related = _related_probes(access, finding["key"])
            needs = finding["_confirm"]
            if related and not probes_section["ran"]:
                needs += (f" The app owner's access statement already describes this as probe{'s' if len(related) != 1 else ''} "
                          f"{_join(related)}; {probes_section['note'][0].lower() + probes_section['note'][1:]}")
            elif related:
                passed = [p for p in related if any(x == p or x.startswith(p + ":")
                                                    for x in (probe_result.passed_by_key.get(finding["key"], []) if probe_result else []))]
                missing = [p for p in related if p not in passed]
                if passed:
                    needs += f" The probes for this ({_join(passed)}) ran and did not reproduce it."
                if missing:
                    needs += (f" The probe{'s' if len(missing) != 1 else ''} {_join(missing)} could not be completed, "
                              "so they say nothing either way.")
            finding["needs"] = needs

    # order
    findings.sort(key=sort_key)

    # 6. Re-test
    resolved = []
    if previous_report is not None:
        resolved = _retest(findings, previous_report, ctx, probe_result, access, section, probe_texts, log, inventory)

    findings.sort(key=sort_key)

    # ids: a finding that was in the previous review keeps its id there; new ones get numbers
    # after the highest id of the previous review, so one id never names two different findings.
    taken = set()
    for old in (previous_report or {}).get("findings", []):
        if isinstance(old, dict):
            m = re.fullmatch(r"FE-(\d+)", str(old.get("id")))
            if m:
                taken.add(int(m.group(1)))
    next_number = max(taken, default=0) + 1
    for finding in findings:
        previous_id = finding.pop("_previous_id", None)
        if previous_id:
            finding["id"] = previous_id
        else:
            finding["id"] = f"FE-{next_number:03d}"
            next_number += 1
    for finding in findings:
        finding.pop("_confirm", None)
        finding.pop("_data", None)
        log.add("write", "finding", id=finding["id"], rule=finding["rule"], key=finding["key"],
                severity=finding["severity"], status=finding["status"])

    by_severity = {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITIES}
    by_status = {s: sum(1 for f in findings if f["status"] == s) for s in STATUSES}
    estimates = [f["estimate_hours"] for f in findings if f["estimate_hours"]]
    summary = {"findings": sum(1 for f in findings if f["rule"] != NOT_INSPECTED_RULE),
               "not_inspected": sum(1 for f in findings if f["rule"] == NOT_INSPECTED_RULE),
               "by_severity": by_severity, "by_status": by_status,
               "estimate_hours": {"min": sum(e["min"] for e in estimates), "max": sum(e["max"] for e in estimates)},
               "estimate_note": ESTIMATE_NOTE}

    for name in output_names(label):
        log.add("write", "file", name=name)
    log.add("write", "done", findings=len(findings), resolved=len(resolved))

    generated = format_ts(fixed_clock, millis=False) if fixed_clock is not None else log.entries[-1]["body"][7:26] + "Z"
    report = {
        "schema": SCHEMA_VERSION,
        "tool": {"name": TOOL_NAME, "version": __version__},
        "label": label,
        "target": {"name": target_name or os.path.basename(os.path.abspath(target)), "path": shown_target,
                   "files": len(inventory.files), "lines": inventory.total_lines, "tree_sha256": inventory.tree_sha256},
        "generated_at": generated,
        "probes": probes_section,
        "summary": summary,
        "findings": findings,
        "resolved": resolved,
        "access_matrix": matrix,
        "evals": section,
        "coverage": {"inspected": inspected, "not_inspected": not_inspected},
        "runlog": {"entries": len(log.entries), "head": log.head},
    }
    if previous_report is not None:
        report["previous"] = {"label": previous_report.get("label"), "generated_at": previous_report.get("generated_at"),
                              "findings": len(previous_report.get("findings", []))}
    return report, log


def output_names(label: str) -> list[str]:
    return [f"report-{label}.json", f"report-{label}.js", f"report-{label}.md", f"report-{label}.md.js",
            f"runlog-{label}.jsonl", f"runlog-{label}.js"]
