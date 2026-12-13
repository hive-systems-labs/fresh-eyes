# fresh-eyes

A sample review of an invented web app, showing how we report: every finding says how we know.

**Live demo:** https://hive-systems-labs.github.io/fresh-eyes/

![fresh-eyes screenshot](docs/screenshot.png)

A product put together with Lovable, Cursor or Claude Code usually works on the day it is shown. What the founder cannot see is whether one customer can read another customer's invoices, whether a payment can be recorded twice, or whether the support assistant tells people things that never happened. A review looks for those problems, and should say for each point whether it was shown or only suspected.

It is an open source demo built by our studio with synthetic data and was not made for a client.

fresh-eyes is how we report. Every finding has a severity, the evidence, a suggested fix, an estimate in hours and one of three statuses:

| Status | Meaning |
|---|---|
| Confirmed | Shown directly: by a probe request, by a run of the assistant test cases, or by lines of code whose effect does not depend on how the app is run. The evidence is attached. |
| Likely | The code suggests it, but nothing was run that proves it. The finding says what would confirm it. |
| Not verified | Could not be inspected from what we were given. The finding says what access is needed. It is an open question, not a pass. |

The report also lists what was not inspected, as open questions, apart from the findings. It certifies nothing. Estimates are hours for one developer who already knows Next.js and Supabase to make and test the change; they leave out deployment, key rotation at the providers, cleaning up data that is already wrong, and our own time.

A few terms used below:

- **Multi-tenant**: one app and one database serve many companies, and each company must only see its own rows.
- **Row level security**: rules inside the Postgres database (Supabase uses them) that decide, row by row, who may read or change what. If they are missing or too loose, the app's screens do not matter: anyone with the public key can ask the database directly.
- **Hash-chained log**: each line of the log stores a fingerprint (SHA-256) of the line before it, so editing any line afterwards breaks every fingerprint from there on.
- **Regression**: something that worked in an earlier version and fails in a newer one.
- **Service key**: the Supabase key that skips row level security. It must stay on the server.
- **Webhook**: a request that another service (here Stripe) sends to the app when something happens, such as a payment.
- **Cron endpoint**: an address the app's scheduler calls on a timer, for example to send reminders.
- **Deterministic**: the same inputs always give the same output, byte for byte.

## What is in the demo

The demo reviews **Hodwick**, a small multi-tenant app for trade companies that we wrote for this purpose (Next.js, Supabase, Stripe, a support assistant). It is invented, it has no users, and we planted 16 flaws in it. The answer key is in [`docs/planted-flaws.md`](docs/planted-flaws.md).

| Part | What it does |
|---|---|
| Code rules | 15 rules read the repository without running it: row level security policies, the service key reaching the browser, committed secrets, a webhook with no signature check or no duplicate protection, routes that skip the company check, a role taken from the request body, an open cron endpoint, a cron loop with no limit or timeout, no rate limit on the assistant and the login, floating point money, stack traces in responses, an assistant tool that is not scoped to the caller's company. |
| Access probes | The app owner's access statement says who should be able to do what. 64 requests test that statement for every role through the API, bypassing the app, and 9 scenarios test behaviour such as an unsigned payment webhook or the same event delivered twice. A request that contradicts the statement turns a "likely" finding into a "confirmed" one, with the request and the response attached. |
| Assistant evaluation | 24 test cases graded by seven deterministic checks (no data from another company, no action declared without a receipt, no amount that no tool returned, refusal, hand-off to a person, citation, ignoring instructions hidden in customer text). Two prompt versions are compared case by case, so a regression is visible before it ships. |
| Coverage | Ten questions the repository cannot answer (storage rules, sign-in settings, the payment account, production variables, backups and others) are reported as not verified, each with the access we would need. |
| Re-test | A second run against the fixed app marks each finding as resolved, still open or new. |
| Run log | Every file read, rule, request and graded case goes into a hash-chained log. The page recomputes the chain in your browser, and lets you tamper with one entry to see the check fail. |

First review of the sample app: 16 findings (13 confirmed, 3 likely) and 10 open questions we could not inspect. Of the 73 probes (64 requests and 9 scenarios), 20 contradict the app owner's access statement. After the fixes: 15 findings resolved, 1 still open on purpose, the same 10 open questions, and no probe contradicts the statement. A finding keeps its id (FE-001 and so on) from one review to the next.

## Try it

Open the live demo, or clone the repository and open `index.html`. There is nothing to install and no build step. Switch between the first review and the re-test, open a finding to see its evidence, click a failed cell in the access matrix to jump to its finding, verify the run log, and download the report as Markdown or print it to PDF. The written reports a client would receive are in [`data/report-found.md`](data/report-found.md) and [`data/report-fixed.md`](data/report-fixed.md).

Everything runs in the browser. No data is uploaded anywhere.

## Run the review yourself

Python 3.11 or later, standard library only.

```
python auditor/build_demo_data.py
```

This starts the stand-in server for each variant on port 8787, runs the rules, the probes and the evaluation, and rewrites `data/`. If 8787 is taken, add `--port` with another number; the port is written into the reports, so `data/` then differs from the repository in the port and the hashes that depend on it. The output is deterministic: the same inputs give byte-identical files.

A single run, and a check of its log. The stand-in server keeps running, so start it in one terminal and run the review in a second one, both from the repository root. The output goes to `out/`, which git ignores.

First terminal:

```
python standin/server.py --variant found --port 8787
```

It keeps running until you stop it with Ctrl+C.

Second terminal, in a POSIX shell (macOS, Linux, Git Bash):

```
PYTHONPATH=auditor python -m fresh_eyes audit --target sample-app --label found \
  --base-url http://127.0.0.1:8787 --evals evals/cases.json --versions v1,v2 \
  --out out --fixed-clock 2026-12-12T09:00:00Z

PYTHONPATH=auditor python -m fresh_eyes verify out/runlog-found.jsonl
```

Second terminal, in Windows PowerShell:

```
$env:PYTHONPATH = "auditor"
python -m fresh_eyes audit --target sample-app --label found --base-url http://127.0.0.1:8787 --evals evals/cases.json --versions v1,v2 --out out --fixed-clock 2026-12-12T09:00:00Z
python -m fresh_eyes verify out/runlog-found.jsonl
```

Each report ends with a command that reproduces it, in both forms, with every input spelled out; reports built by `build_demo_data.py` also give the command that starts the server. Pass `none` to `--evals`, `--access` or `--checklist` to leave that part out; a file you name that does not exist is an error, so a typo cannot quietly skip a stage. `verify` also compares the log with the report next to it. The last entry of the log holds a digest of the whole report, so a log with lines cut off at the end fails, and so does a report with any field edited after the run. The Markdown and JavaScript copies next to the report are rebuilt from it and compared too, so the written report a client receives cannot say something the report does not.

Only probe systems you are authorised to test. The probes try to read and change other users' data. The auditor accepts only addresses on your own machine unless you add `--allow-remote`.

Without `--base-url`, or when the server cannot be reached or does not answer like the app, the probes are recorded as not run and the findings they would have confirmed stay "likely". Before probing, the auditor asks for a path no app has; a server that answers it with success, such as one that says yes to everything, is not taken as evidence. When `--base-url` was given and the probes did not run, the command exits with code 1. If the server stops answering during the run, the remaining probes are recorded as not run, the report and the console say how many, and the command exits with code 1. A re-test refuses to run without every probe, the prompt comparison and the coverage checklist the first review had, because it could not otherwise tell what is resolved. A prompt regression is re-tested only against the prompt version the app actually loads. A file or folder that cannot be opened in the re-test leaves its findings not verified, never resolved.

## Tests

```
python -m unittest discover -s auditor/tests
```

251 tests: every rule with code that must be flagged and code that must not, the probe engine against both variants of the stand-in, every grader, tamper detection in the run log, byte-for-byte determinism, stable ids between reviews, the reproduce command, refusal of a wrong, catch-all or dying server, re-tests that must not call anything resolved without proof, and the answer key for both reports. Open `test.html` in a browser for 96 checks on the page (it should end with `0 failed of 96`). `index.html#smoke` walks the page and writes `smoke ok` to the page title.

## What this is not

- **Not a client engagement.** It is an open source demo built by our studio with synthetic data and was not made for a client. Hodwick is not a real product and no real audit is described.
- **Not Supabase, and not independent evidence.** The probes ran against `standin/`, a small Python server that hand-implements the access rules of the sample app's SQL and routes. We wrote it from the same reading of the SQL that the code rules use, so a probe against it shows what our model of the app does, not what Postgres does. Its simplifications are listed in the answer key. The probe engine has not been run against a live Supabase project. The sample app's TypeScript and SQL were written to be read; they were never compiled or executed.
- **Not a live model.** The assistant outputs in `evals/cases.json` are scripted by hand to show how graded comparison works, and some of the fields the graders read (refused, handed off, actions declared, records cited) are labelled by hand. They say nothing about how any real model behaves. Recorded outputs of a real model would need the same labelling before the graders could read them. Two graders have known limits, stated in the answer key: the amount check only sees amounts written with two decimals, and the receipt check matches by action name only.
- **Not a scanner you can point at any repository and trust.** The rules are careful text analysis for one stack, tested on this sample app and on small fixtures. On a real review they are the first pass that a person then checks, extends and confirms with probes.
- **Not a penetration test and not a certification.** No ISO 27001, SOC 2 or PCI claim. Dependencies were not checked against a vulnerability database, and the report says so.
- A finding that is absent from a report is not proof that the problem is absent.

## Layout

```
index.html app.js style.css verify.js   the report page
test.html                               browser tests
data/                                   generated reports and run logs
auditor/fresh_eyes/                     rules, probes, graders, run log, writers
auditor/tests/                          unit tests and fixtures
sample-app/                             Hodwick as found
sample-app-fixed/                       Hodwick after the fixes
standin/                                local stand-in for the app's API
audit/                                  the app owner's access statement and the coverage checklist
evals/cases.json                        assistant test cases with scripted outputs
docs/planted-flaws.md                   answer key
```

## Licence

MIT. Built at [Hive Systems Labs](https://github.com/hive-systems-labs) by Bryan Frías and Camilo Mariño.
