"""Shared helpers for the tests: paths, an in-memory inventory, the stand-in, the CLI."""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import sys

TESTS = os.path.dirname(os.path.abspath(__file__))
AUDITOR = os.path.dirname(TESTS)
ROOT = os.path.dirname(AUDITOR)
FIXTURES = os.path.join(TESTS, "fixtures")
for path in (AUDITOR, ROOT):
    if path not in sys.path:
        sys.path.insert(0, path)

from fresh_eyes import cli  # noqa: E402
from fresh_eyes.inventory import FileInfo, Inventory  # noqa: E402
from fresh_eyes.rules import RULES, Context  # noqa: E402

CLOCK = "2026-12-12T09:00:00Z"
SAMPLE = os.path.join(ROOT, "sample-app")
SAMPLE_FIXED = os.path.join(ROOT, "sample-app-fixed")
ACCESS = os.path.join(ROOT, "audit", "expected-access.json")
CHECKLIST = os.path.join(ROOT, "audit", "coverage-checklist.json")
EVALS = os.path.join(ROOT, "evals", "cases.json")


def have_sample() -> bool:
    return all(os.path.exists(p) for p in (SAMPLE, SAMPLE_FIXED, ACCESS, CHECKLIST, EVALS))


def have_standin() -> bool:
    return os.path.isfile(os.path.join(ROOT, "standin", "server.py"))


def ctx_from(files: dict) -> Context:
    """A rule context built from {path: text}, without touching the disk."""
    infos = []
    for path in sorted(files):
        text = files[path]
        data = text.encode("utf-8")
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        infos.append(FileInfo(path=path, size=len(data), sha256=hashlib.sha256(data).hexdigest(), text=text, lines=lines))
    return Context(Inventory(root="memory", files=infos, tree_sha256="0" * 64, total_lines=0))


def run_rule(rule_id: str, files: dict):
    function = dict(RULES)[rule_id]
    return function(ctx_from(files))


def start_standin(variant: str):
    from standin.server import start_in_thread
    return start_in_thread(variant)


def stop_standin(server, thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def run_cli(argv, cwd: str | None = None):
    """Run the CLI in-process. Returns (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    old = os.getcwd()
    if cwd:
        os.chdir(cwd)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(argv)
            except SystemExit as exc:      # argparse
                code = exc.code
    finally:
        os.chdir(old)
    return code, out.getvalue(), err.getvalue()


def audit_argv(target, label, out, *, base_url=None, versions="v1,v2", previous=None, evals=EVALS,
               access=ACCESS, checklist=CHECKLIST):
    argv = ["audit", "--target", target, "--label", label, "--out", out, "--fixed-clock", CLOCK,
            "--access", access, "--checklist", checklist]
    if evals:
        argv += ["--evals", evals, "--versions", versions]
    if base_url:
        argv += ["--base-url", base_url]
    if previous:
        argv += ["--previous", previous]
    return argv


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as handle:
        return handle.read()
