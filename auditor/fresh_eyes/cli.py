"""Command line: `python -m fresh_eyes audit ...` and `python -m fresh_eyes verify <runlog>`."""

from __future__ import annotations

import argparse
import ipaddress
import os
import shlex
import sys
from urllib.parse import urlsplit

from . import __version__
from .audit import display_path, run_audit, seal
from .errors import AuditError
from .runlog import parse_clock, verify_against_report, verify_file
from .writers import write_all

DEFAULT_ACCESS = "audit/expected-access.json"
DEFAULT_CHECKLIST = "audit/coverage-checklist.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fresh_eyes", description="Review of a web app, with a status on every finding that says how we know.")
    parser.add_argument("--version", action="version", version=f"fresh-eyes {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="review a target folder and write the report")
    audit.add_argument("--target", required=True, help="folder with the app's source code (read only)")
    audit.add_argument("--label", required=True, help="name of this report, for example found or fixed")
    audit.add_argument("--base-url", help="address of a running copy of the app or its stand-in; without it no probes run. "
                       "Only local addresses are accepted unless --allow-remote is given")
    audit.add_argument("--allow-remote", action="store_true",
                       help="allow probes against an address that is not on this machine. Use it only for a system "
                            "you are authorised to test: the probes try to read and change other users' data")
    audit.add_argument("--previous", help="report-<label>.json of an earlier review, for the re-test")
    audit.add_argument("--evals", help="file with assistant test cases (none to skip)")
    audit.add_argument("--versions", help="two different prompt versions to compare, older first, for example v1,v2")
    audit.add_argument("--access", help=f"the app owner's access statement (default {DEFAULT_ACCESS} if it exists; none to skip)")
    audit.add_argument("--checklist", help=f"coverage checklist (default {DEFAULT_CHECKLIST} if it exists; none to skip)")
    audit.add_argument("--out", default="data", help="output folder (default data)")
    audit.add_argument("--fixed-clock", help="ISO time used for every timestamp, for reproducible output")
    audit.add_argument("--target-name", help="display name of the app in the report")
    audit.add_argument("--target-note", help="one paragraph placed at the top of the Markdown report")
    audit.add_argument("--server-command", help="how to start the server the probes need, shown in the report's "
                                                "reproduce section, for example \"python standin/server.py --variant fixed\"")
    audit.add_argument("--probe-note", help="one sentence that says what the probes ran against, "
                                            "for example \"the local stand-in server\"; default: the address")

    verify = sub.add_parser("verify", help="check the hash chain of a run log")
    verify.add_argument("runlog", help="path to runlog-<label>.jsonl")
    verify.add_argument("--report", help="report-<label>.json to compare the end of the chain with "
                                         "(default: the one next to the log, if it exists)")
    return parser


def is_local(url: str) -> bool:
    """True for an http(s) address on this machine: localhost or a loopback IP."""
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


PS_SINGLE_QUOTES = "'\u2018\u2019\u201a\u201b"


def _powershell_quote(value: str) -> str:
    """A single-quoted PowerShell string. PowerShell also treats the typographic single quotes as quotes,
    so every one of them is doubled as well."""
    if value and all(ch.isascii() and (ch.isalnum() or ch in "-_./:,=") for ch in value):
        return value
    return "'" + "".join(ch * 2 if ch in PS_SINGLE_QUOTES else ch for ch in value) + "'"


def _input_path(value, default, what):
    """None when the input is switched off or absent by default; the path otherwise. A path the user
    named that does not exist is an error, so a typo cannot quietly turn a stage off."""
    if value is None:
        return default if os.path.isfile(default) else None
    if value.lower() == "none":
        return None
    if not os.path.isfile(value):
        raise AuditError(f"the {what} {value} was not found. Pass none to run without it.")
    return value


def _reproduce(args) -> dict:
    outside = []

    def shown(path):
        rel = display_path(path)
        if os.path.abspath(path) != os.path.abspath(rel):
            outside.append(path)
        return rel

    pairs = [("--target", shown(args.target)), ("--label", args.label)]
    if args.base_url:
        pairs.append(("--base-url", args.base_url))
    if args.allow_remote:
        pairs.append(("--allow-remote", None))
    if args.previous:
        pairs.append(("--previous", shown(args.previous)))
    pairs.append(("--evals", shown(args.evals) if args.evals else "none"))
    if args.versions:
        pairs.append(("--versions", args.versions))
    pairs.append(("--access", shown(args.access) if args.access else "none"))
    pairs.append(("--checklist", shown(args.checklist) if args.checklist else "none"))
    pairs.append(("--out", shown(args.out)))
    if args.fixed_clock:
        pairs.append(("--fixed-clock", args.fixed_clock))
    if args.target_name:
        pairs.append(("--target-name", args.target_name))
    if args.target_note:
        pairs.append(("--target-note", args.target_note))
    if args.server_command:
        pairs.append(("--server-command", args.server_command))
    if args.probe_note:
        pairs.append(("--probe-note", args.probe_note))

    def line(quote):
        return " ".join(["python -m fresh_eyes audit"] + [flag if value is None else f"{flag} {quote(value)}" for flag, value in pairs])

    out = display_path(args.out)
    runlog = f"{out}/runlog-{args.label}.jsonl"
    notes = []
    if outside:
        notes.append("Some paths were outside the folder the review was run from and are shown by name only; "
                     "adjust them before running the command.")
    if any('"' in str(value) for _flag, value in pairs if value):
        notes.append("A value contains double quotes, which Windows PowerShell 5.1 drops when it calls Python; "
                     "use the POSIX form (Git Bash) or PowerShell 7.3 or later.")
    return {
        "server": args.server_command or None,
        "notes": notes,
        "command": "PYTHONPATH=auditor " + line(shlex.quote),
        "verify": f"PYTHONPATH=auditor python -m fresh_eyes verify {runlog}",
        "powershell": [
            '$env:PYTHONPATH = "auditor"',
            line(_powershell_quote),
            f"python -m fresh_eyes verify {runlog}",
        ],
    }


def cmd_audit(args) -> int:
    clock = None
    if args.fixed_clock:
        try:
            clock = parse_clock(args.fixed_clock)
            clock.strftime("%Y")
        except (ValueError, OverflowError) as exc:
            raise AuditError(f"--fixed-clock: {exc}") from exc
    args.access = _input_path(args.access, DEFAULT_ACCESS, "access statement")
    args.checklist = _input_path(args.checklist, DEFAULT_CHECKLIST, "coverage checklist")
    args.evals = _input_path(args.evals, None, "evals file") if args.evals is not None else None
    if args.base_url:
        try:
            parts = urlsplit(args.base_url)
            parts.port
        except ValueError:
            parts = None
        if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
            raise AuditError(f"--base-url must look like http://127.0.0.1:8787, with http:// or https:// and a valid port; "
                             f"got {args.base_url!r}")
    if args.base_url and not is_local(args.base_url) and not args.allow_remote:
        raise AuditError(f"--base-url {args.base_url} is not on this machine. The probes send requests that try to read "
                         "and change other users' data. Run them only against a system you are authorised to test, "
                         "and add --allow-remote to confirm.")
    if args.base_url and not is_local(args.base_url):
        print(f"warning: probing {args.base_url}, which is not on this machine. Make sure you are authorised to test it.",
              file=sys.stderr)
    versions = [v.strip() for v in args.versions.split(",") if v.strip()] if args.versions else None
    if versions is not None and (len(versions) != 2 or versions[0] == versions[1]):
        raise AuditError(f"--versions needs two different prompt versions, older first, for example v1,v2; got {args.versions!r}")
    messages: list[str] = []
    report, log = run_audit(
        args.target, args.label, base_url=args.base_url, previous=args.previous, evals_path=args.evals,
        versions=versions, access_path=args.access, checklist_path=args.checklist, fixed_clock=clock,
        target_name=args.target_name, messages=messages, probe_note=args.probe_note,
    )
    if args.target_note:
        report["target"]["note"] = args.target_note
    report["reproduce"] = _reproduce(args)
    seal(report, log)
    written = write_all(report, log, args.out)
    for message in messages:
        print(message)
    summary = report["summary"]
    real = [f for f in report["findings"] if f["rule"] != "coverage-not-inspected"]
    print(f"{summary['findings']} finding{'s' if summary['findings'] != 1 else ''}: "
          + ", ".join(f"{sum(1 for f in real if f['severity'] == s)} {s}" for s in summary["by_severity"]) + "; "
          + ", ".join(f"{sum(1 for f in real if f['status'] == s)} {s}" for s in ("confirmed", "likely"))
          + f"; {summary['not_inspected']} not inspected")
    if report["probes"]["ran"]:
        print(f"probes: {report['probes']['total']} run, {report['probes']['contradictions']} contradictions")
    else:
        print(report["probes"]["note"])
    if args.previous:
        still = [f for f in report["findings"] if (f["retest"] or {}).get("state") == "still_open"]
        still_q = sum(1 for f in still if f["rule"] == "coverage-not-inspected")
        print(f"re-test: {len(report['resolved'])} resolved, {len(still)} still open "
              f"({len(still) - still_q} {'finding' if len(still) - still_q == 1 else 'findings'}, "
              f"{still_q} open {'question' if still_q == 1 else 'questions'}), "
              f"{sum(1 for f in report['findings'] if (f['retest'] or {}).get('state') == 'new')} new")
    print(f"run log: {report['runlog']['entries']} entries, head {report['runlog']['head']}")
    print("wrote " + ", ".join(f"{display_path(args.out)}/{name}" for name in written))
    # The report is written either way, but a run with probes that did not complete is not a clean run.
    return 1 if any(m.startswith("warning:") for m in messages) else 0


def cmd_verify(args) -> int:
    result = verify_file(args.runlog)
    report = args.report
    if report is None:
        folder, name = os.path.split(args.runlog)
        if name.startswith("runlog-") and name.endswith(".jsonl"):
            guess = os.path.join(folder, "report-" + name[len("runlog-"):-len(".jsonl")] + ".json")
            report = guess if os.path.isfile(guess) else None
    if report:
        result = verify_against_report(result, report, args.runlog)
    print(result.message() + (f" (and matches {display_path(report)})" if report and result.ok else ""))
    if not report:
        print("note: only the chain was checked. Without the report, lines cut off at the end of the log cannot be "
              "detected; pass --report report-<label>.json to check that too.")
    return 0 if result.ok else 1


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "audit":
            return cmd_audit(args)
        return cmd_verify(args)
    except AuditError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("error: interrupted", file=sys.stderr)
        return 130
    except Exception as exc:  # last resort: a short message instead of a traceback
        print(f"error: unexpected {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
