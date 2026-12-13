"""Regenerate everything in data/ for the demo, deterministically.

    python auditor/build_demo_data.py [--port 8787] [--out data]

For each variant it starts the stand-in server in a thread, runs the review
against it and stops the server:

    found:  sample-app        + stand-in "found", prompt versions v1 and v2
    fixed:  sample-app-fixed  + stand-in "fixed", prompt versions v2 and v3,
            re-tested against data/report-found.json

The clock is fixed, so two runs give byte-identical files. The port is part of
the report (probes.base_url), so the default port is used unless you pass
another one; if it is busy the script stops with a message.
"""

from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

from fresh_eyes.cli import main as fresh_eyes_main  # noqa: E402
from fresh_eyes.runlog import verify_file  # noqa: E402

CLOCK = "2026-12-12T09:00:00Z"
TARGET_NAME = "Hodwick (invented sample app)"
TARGET_NOTE = ("Hodwick is an invented sample app. Its flaws were planted on purpose to show what a review looks like. "
               "No real company, customer or audit is described here, and the requests were sent to a local stand-in "
               "server that imitates the app's API.")
RUNS = [
    {"label": "found", "target": "sample-app", "variant": "found", "versions": "v1,v2", "previous": None},
    {"label": "fixed", "target": "sample-app-fixed", "variant": "fixed", "versions": "v2,v3", "previous": "found"},
]


def build(port: int = 8787, out: str = "data", quiet: bool = False) -> int:
    os.chdir(ROOT)      # paths in the reports are relative to the repository root
    try:
        from standin.server import start_in_thread
    except ImportError as exc:
        print(f"error: the stand-in server could not be imported: {exc}", file=sys.stderr)
        return 2
    for run in RUNS:
        try:
            server, thread = start_in_thread(run["variant"], port=port)
        except OSError as exc:
            print(f"error: port {port} on 127.0.0.1 is not available ({exc.strerror or exc}). "
                  "Stop the process that uses it or pass --port; the port is written into the report.", file=sys.stderr)
            return 2
        try:
            argv = [
                "audit", "--target", run["target"], "--label", run["label"],
                "--base-url", f"http://127.0.0.1:{server.port}",
                "--evals", "evals/cases.json", "--versions", run["versions"],
                "--out", out, "--fixed-clock", CLOCK,
                "--target-name", TARGET_NAME, "--target-note", TARGET_NOTE,
                "--server-command", f"python standin/server.py --variant {run['variant']} --port {server.port}",
                "--probe-note", "Probes ran against the local stand-in server, not against Supabase.",
            ]
            if run["previous"]:
                argv += ["--previous", f"{out}/report-{run['previous']}.json"]
            if not quiet:
                print(f"== {run['label']}: {run['target']} against the stand-in \"{run['variant']}\"")
            if quiet:
                import contextlib
                import io
                with contextlib.redirect_stdout(io.StringIO()):
                    code = fresh_eyes_main(argv)
            else:
                code = fresh_eyes_main(argv)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        if code != 0:
            return code
        check = verify_file(os.path.join(out, f"runlog-{run['label']}.jsonl"))
        if not quiet:
            print("run log check: " + check.message())
        if not check.ok:
            return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Regenerate the demo data in data/.")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--out", default="data")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", newline="\n")
        except (AttributeError, ValueError):
            pass
    sys.exit(build(args.port, args.out))
