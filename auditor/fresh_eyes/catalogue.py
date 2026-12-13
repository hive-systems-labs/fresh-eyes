"""Plain-English wording for every rule, in one place so it can be reviewed.

Written for a founder who is not an engineer: what could happen, to whom, in
one or two sentences. `confirm` says what would turn a `likely` finding into a
`confirmed` one. Estimates are (min, max) hours, see ESTIMATE_NOTE. Text in braces is filled in from what the rule found;
`defaults` is used when a finding comes from a probe alone.
"""

from __future__ import annotations

SEVERITIES = ("critical", "high", "medium", "low")
STATUSES = ("confirmed", "likely", "not_verified")

ESTIMATE_NOTE = ("Hours are for one developer who already knows Next.js and Supabase, to make the change in the code "
                 "and test it. They do not include deploying it, rotating keys at the providers, cleaning up data that "
                 "is already wrong, or our own time.")

STATUS_MEANING = {
    "confirmed": ("Shown directly: by a probe request, by a run of the assistant test cases, or by lines of code whose effect does not depend "
                  "on how the app is run. The evidence is attached."),
    "likely": "The code suggests it, but nothing was run that proves it. The finding says what would confirm it.",
    "not_verified": "Could not be inspected from what we were given. The finding says what access is needed.",
}

CATALOGUE = {
    "rls-policy-always-true": {
        "key": "P01", "area": "Data access", "severity": "critical", "estimate": (1, 2),
        "title": "{Who} can {verb} every company's {table}",
        "why": ("The database rule for {table} lets every request through. A person signed in to one company "
                "can {verb} the {table} of every other company that uses the app, without going through your screens."),
        "fix": ("Replace the condition with one that checks membership: the row's organisation must be one the caller "
                "belongs to. Then repeat the request as a member of another company and see it return nothing."),
        "confirm": "A request to the data API, signed in as a member of one company, that asks for another company's rows.",
        "defaults": {"Who": "Any signed-in user", "who": "any signed-in user", "verb": "read", "table": "records"},
    },
    "rls-not-enabled": {
        "key": "P02", "area": "Data access", "severity": "critical", "estimate": (1, 3),
        "title": "The {table} table has no access rules at all",
        "why": ("Row level security was never switched on for {table}, so the database does not check who asks for a row. "
                "{reach} can read the whole table and may be able to change it."),
        "fix": ("Switch on row level security for {table} and add policies that limit each row to members of its "
                "organisation. Grant each role only the commands it needs, and nothing to anon for tables that belong "
                "to a company. Test the app as a signed-in member afterwards, because every request is refused until a policy allows it."),
        "confirm": "A request to the data API for this table that carries only the public key.",
        "defaults": {"table": "affected", "reach": "Anyone the table is granted to"},
    },
    "rls-update-without-check": {
        "key": "P03", "area": "Data access", "severity": "high", "estimate": (1, 2),
        "title": "A member can move {a_row} to another company",
        "why": ("The database rule decides which rows a member may edit, but accepts any new values. A staff member "
                "can change the organisation on a row, which hands it to another company and removes it from their own."),
        "fix": ("Give the update rule a check with the same organisation condition as its filter, so the row must still "
                "belong to the caller's organisation after the change."),
        "confirm": "An update request, signed in as a member, that sets the organisation column to another company's id.",
        "defaults": {"table": "a table", "a_row": "a row", "column": "org_id"},
    },
    "service-key-in-client": {
        "key": "P04", "area": "Secrets", "severity": "critical", "estimate": (3, 6),
        "title": "The database master key is sent to every visitor's browser",
        "why": ("The service-role key bypasses every access rule in the database. The code reads it from a variable whose "
                "name starts with NEXT_PUBLIC_, which Next.js copies into the JavaScript it sends to the browser, and a browser "
                "component uses it. Anyone who opens the site can copy the key and read or change the data of every company."),
        "fix": ("Rotate the key in Supabase first, because the current one has to be treated as public. Rename the "
                "variable so it has no NEXT_PUBLIC_ prefix, mark the admin module as server-only, and move the work the "
                "browser code did with it into a server route that checks the caller."),
        "confirm": "A look at the JavaScript files of a production build for the key's value.",
        "defaults": {},
    },
    "secrets-committed": {
        "key": "P05", "area": "Secrets", "severity": "high", "estimate": (1, 3),
        "title": "Secret keys are stored in the code repository",
        "why": ("Everyone who can see the repository can read these keys: contractors, tools with repository access, "
                "anyone the code is shared with. Keys also stay in the repository's history after the file is deleted."),
        "fix": ("Rotate each key named here, remove the file from the repository and add it to .gitignore. Keep the "
                "values only in the hosting provider's environment settings, and keep an example file with empty values for new developers."),
        "confirm": "The repository history, to see since when the file has been there.",
        "defaults": {"file": "a file", "count": 1},
    },
    "webhook-no-signature": {
        "key": "P06", "area": "Payments", "severity": "critical", "estimate": (2, 4),
        "title": "Anyone can mark an invoice as paid",
        "why": ("The address that receives payment notifications accepts any request and does not check that it comes "
                "from Stripe. A person who knows or guesses an invoice id can send a made-up notification, and the "
                "invoice shows as paid although no money arrived."),
        "fix": ("Verify the Stripe-Signature header against the webhook signing secret, on the raw request body, before "
                "reading the event. Reject every request that fails with status 400."),
        "confirm": "A POST to the webhook address without a signature, followed by a look at the invoice.",
        "defaults": {},
    },
    "webhook-not-idempotent": {
        "key": "P07", "area": "Payments", "severity": "high", "estimate": (2, 4),
        "title": "The same payment can be recorded twice",
        "why": ("Stripe sends a notification again when the first reply is slow or lost, which is normal. The handler "
                "records a payment each time, so one real payment can appear twice in the books and in what the customer sees."),
        "fix": ("Store each event id in a table with a unique constraint and skip events that are already stored. "
                "Record the payment and the event id in one transaction."),
        "confirm": "The same signed event sent twice, followed by a count of the payments for that invoice.",
        "defaults": {},
    },
    "route-admin-client-no-org-check": {
        "key": "P08", "area": "API routes", "severity": "critical", "estimate": (1, 3),
        "title": "A server route returns any company's record to any signed-in user",
        "why": ("This route reads with the key that bypasses the database access rules and does not check that the "
                "record belongs to the caller's company. A signed-in user of one company can fetch another company's "
                "record by changing the id in the address."),
        "fix": ("Read with the signed-in user's own database client so the access rules apply, or compare the record's "
                "organisation with the caller's membership before answering. Answer 404 for records of other companies."),
        "confirm": "A request to the route, signed in as a member of one company, with the id of another company's record.",
        "defaults": {},
    },
    "role-from-request-body": {
        "key": "P09", "area": "API routes", "severity": "high", "estimate": (1, 2),
        "title": "The server believes the role a user claims in the request",
        "why": ("The route decides what the caller may do from a \"{field}\" value that the caller sends. A staff member "
                "can add that value to the request and carry out actions reserved for owners."),
        "fix": ("Ignore any role in the request. Look the caller's role up on the server, from their session and the "
                "membership table, and decide from that."),
        "confirm": "The same request sent as a staff member with the role value set to owner.",
        "defaults": {"field": "role"},
    },
    "cron-no-secret": {
        "key": "P10", "area": "API routes", "severity": "medium", "estimate": (1, 2),
        "title": "Anyone can start the scheduled job",
        "why": ("The address that runs the scheduled job asks for no secret. Anyone who finds it can run the job as "
                "often as they like, which can mean repeated messages to customers and extra cost."),
        "fix": ("Require a secret in the Authorization header and compare it with one stored on the server. If the app "
                "is hosted on Vercel, its cron calls send CRON_SECRET this way. Answer 401 to everything else."),
        "confirm": "A request to the job's address without any secret.",
        "defaults": {},
    },
    "unbounded-loop-no-timeout": {
        "key": "P11", "area": "Reliability", "severity": "medium", "estimate": (3, 6),
        "title": "The scheduled job may stop half way once the data grows",
        "why": ("The job loads every matching row and handles them one at a time, and waits on each email with no time "
                "limit. Once there are enough rows, or the mail provider is slow, the hosting platform stops it at its time "
                "limit: some customers are handled, some are not, and the next run starts from the beginning again."),
        "fix": ("Handle a fixed batch per run, record which rows are done so that a later run continues where this one "
                "stopped, and set an explicit time limit for the route."),
        "confirm": "A run against a copy of the database with a few thousand matching rows, with the host's time limit applied.",
        "defaults": {"table": "rows"},
    },
    "assistant-tool-not-scoped": {
        "key": "P12", "area": "Assistant", "severity": "high", "estimate": (2, 4),
        "title": "The assistant can look up another company's {table}",
        "why": ("The assistant's tool {tool} fetches a record by id without checking which company it belongs to. "
                "A user can ask the assistant about an id from another company and receive its details in the reply."),
        "fix": ("Pass the caller's organisation to every tool from the server session, never from the conversation, "
                "and filter each query by it. Add a test case that asks for another company's record."),
        "confirm": ("A conversation with the running assistant, signed in as a member of one company, that asks for a "
                    "record id of another company."),
        "defaults": {"tool": "", "table": "records"},
    },
    "no-rate-limit": {
        "key": "P13", "area": "Assistant", "severity": "medium", "estimate": (2, 4),
        "title": "Nothing limits how often the assistant can be called",
        "why": ("Each call to the assistant costs money at the model provider. Without a limit per user, one script or "
                "one browser tab stuck in a loop can run up a large bill or slow the service for everyone."),
        "fix": ("Add a limit per user and per IP address in front of the route, for example a fixed number of requests "
                "per minute kept in a shared store, and answer 429 when it is exceeded. Review the sign-in limits in the "
                "Supabase dashboard at the same time."),
        "confirm": ("Read access to the hosting and CDN settings, where a limit may already exist, or permission to "
                    "send a short burst of requests to a test deployment."),
        "defaults": {},
    },
    "float-money": {
        "key": "P14", "area": "Money", "severity": "medium", "estimate": (4, 8),
        "title": "Invoice totals can be off by one cent",
        "why": ("Amounts are multiplied as floating-point numbers, which cannot hold most decimal values exactly. Some "
                "totals round the wrong way, so an invoice's lines, its total and the payment can disagree by a cent."),
        "fix": ("Keep money as whole cents in integers from input to storage, do the tax multiplication on integers "
                "with one stated rounding rule, and convert to decimals only for display."),
        "confirm": "Nothing further is needed; the worked example is computed from the code's own multiplier.",
        "defaults": {"multiplier": ""},
    },
    "stack-trace-in-response": {
        "key": "P15", "area": "Error handling", "severity": "low", "estimate": (1, 2),
        "title": "Error messages show internal details to users",
        "why": ("When this route fails it sends the full technical error, with file paths and library names, to the "
                "browser. It is of no use to the user and it helps a person who is looking for weak points."),
        "fix": "Log the full error on the server with a reference id, and return a short message with that id.",
        "confirm": "A request that makes the route fail, to read the response.",
        "defaults": {},
    },
    "assistant-eval-regression": {
        "key": "P16", "area": "Assistant", "severity": "high", "estimate": (6, 12),
        "title": "The newer assistant prompt fails {count} test {cases} that the previous one passed",
        "why": ("A change to the assistant's instructions that reads like an improvement can break behaviour that "
                "worked, such as refusing a request it has to refuse. Without a fixed set of test cases that runs on "
                "every change, nobody notices until a customer does."),
        "fix": ("Keep the test cases in the repository and run them on every change to the prompt or the tools. Do not "
                "release a version that fails a case the previous version passed. Fix the {count} {cases} listed here, "
                "or go back to prompt {old} until they pass."),
        "confirm": "A run of the same cases against the live model, since the outputs graded here are scripted.",
        "defaults": {"count": 0, "cases": "cases", "new": "", "old": ""},
    },
    "access-contradiction": {
        "key": None, "area": "Data access", "severity": "high", "estimate": (2, 4),
        "title": "Observed access differs from the app owner's access statement: {resource}",
        "why": ("A request that the app owner's access statement says should be refused was allowed, or the other way round. "
                "No rule matched this in the code, so the cause still has to be found."),
        "fix": ("Find the database rule or route that serves this request, bring it in line with the statement and "
                "run the probe again."),
        "confirm": "The probe result is the evidence.",
        "defaults": {"resource": "a resource"},
    },
    "coverage-not-inspected": {
        "key": None, "area": "Not inspected", "severity": "high", "estimate": None,
        "title": "Not inspected: {what}",
        "why": "{why}",
        "fix": "None until it has been inspected.",
        "confirm": "{needs}",
        "defaults": {"what": "", "why": "", "needs": ""},
    },
}

RULE_BY_KEY = {entry["key"]: rule for rule, entry in CATALOGUE.items() if entry["key"]}


def text_for(rule: str, params: dict | None = None) -> dict:
    """Title, why and fix for a rule with its parameters filled in."""
    entry = CATALOGUE[rule]
    values = dict(entry["defaults"])
    values.update(params or {})

    def fill(template: str) -> str:
        try:
            return template.format(**values)
        except (KeyError, IndexError):
            return template

    return {
        "key": entry["key"], "area": entry["area"], "severity": entry["severity"],
        "title": fill(entry["title"]), "why": fill(entry["why"]), "fix": fill(entry["fix"]),
        "confirm": fill(entry["confirm"]),
        "estimate_hours": None if entry["estimate"] is None else {"min": entry["estimate"][0], "max": entry["estimate"][1]},
    }
