"""Stand-in server for the invented Hodwick sample app.

    python standin/server.py --variant found|fixed --port 8787

Standard library only. Binds to 127.0.0.1. Data lives in an in-memory SQLite
database that is seeded on start and restored by POST /__reset.

This is NOT Supabase and NOT Next.js. It hand-implements the access rules of the
sample app for each variant (see rules.py) so that probes can run locally.
"""

import argparse
import hashlib
import hmac
import json
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

try:  # imported as a package: from standin.server import make_server
    from . import rules as _rules
    from . import seed as _seed
except ImportError:  # run as a script: python standin/server.py
    import rules as _rules  # type: ignore[no-redef]
    import seed as _seed  # type: ignore[no-redef]

HOST = "127.0.0.1"
MAX_BODY_BYTES = 64 * 1024
REST_TABLES = ("invoices", "payments", "customers", "jobs")
PATCHABLE_COLUMNS = {
    "customers": ("name", "email", "phone", "org_id"),
    "invoices": ("status", "due_date", "org_id"),
}
NULLABLE_COLUMNS = ("email", "phone")
INVOICE_STATUSES = ("draft", "sent", "paid", "void")
PAID_EVENT_TYPES = ("checkout.session.completed", "checkout.session.async_payment_succeeded")


class HttpError(Exception):
    """Raised inside a handler to answer with a JSON error."""

    def __init__(self, status, message, code=None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


class Store:
    """The in-memory database. One lock guards every access."""

    def __init__(self):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.counters = {}
        self.reset()

    def reset(self):
        with self.lock:
            for table, columns in _seed.COLUMNS.items():
                self.db.execute("drop table if exists " + table)
                defs = ", ".join(
                    name + (" integer" if name in _seed.INTEGER_COLUMNS else " text")
                    for name in columns
                )
                self.db.execute("create table %s (%s)" % (table, defs))
                marks = ", ".join("?" for _ in columns)
                self.db.executemany(
                    "insert into %s values (%s)" % (table, marks), _seed.ROWS[table]
                )
            self.db.commit()
            self.counters = {"pay": 0, "ref": 0}

    def next_id(self, prefix):
        with self.lock:
            self.counters[prefix] += 1
            return "%s_new_%04d" % (prefix, self.counters[prefix])

    def query(self, sql, params=()):
        with self.lock:
            return [dict(row) for row in self.db.execute(sql, params).fetchall()]

    def execute(self, sql, params=()):
        with self.lock:
            self.db.execute(sql, params)
            self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()


def verify_signature(header, raw_body, secret, now=None):
    """Check a 'Stripe-Signature: t=<ts>,v1=<hex>' header against the raw body."""
    if not header:
        return False
    timestamp = None
    candidates = []
    for part in header.split(","):
        key, sep, value = part.strip().partition("=")
        if not sep:
            continue
        if key == "t":
            timestamp = value
        elif key == "v1":
            candidates.append(value)
    if timestamp is None or not candidates:
        return False
    if not timestamp.isascii() or not timestamp.isdigit() or len(timestamp) > 12:
        return False
    current = int(time.time()) if now is None else int(now)
    if abs(current - int(timestamp)) > _seed.SIGNATURE_TOLERANCE_SECONDS:
        return False
    signed = timestamp.encode("ascii") + b"." + raw_body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return any(
        hmac.compare_digest(expected.encode("ascii"), candidate.encode("utf-8", "replace"))
        for candidate in candidates
    )


def _is_iso_date(value):
    parts = value.split("-")
    return (
        len(value) == 10
        and len(parts) == 3
        and all(part.isascii() and part.isdigit() for part in parts)
        and 1 <= int(parts[1]) <= 12
        and 1 <= int(parts[2]) <= 31
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "HodwickStandin/1"
    protocol_version = "HTTP/1.1"

    # --- plumbing ---------------------------------------------------------

    def log_message(self, format, *args):  # noqa: A002 - signature of the base class
        if getattr(self.server, "verbose", False):
            sys.stderr.write("standin: " + (format % args) + "\n")

    def _send(self, status, payload):
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        # The base class answers unparseable requests with an HTML page. Keep it JSON.
        self.close_connection = True
        try:
            self._send(int(code), {"error": message or "Bad request"})
        except (OSError, ValueError):
            pass

    def _read_body(self):
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return b""
        raw_length = raw_length.strip()
        if not raw_length.isascii() or not raw_length.isdigit():
            self.close_connection = True
            raise HttpError(400, "Content-Length is not a number")
        length = int(raw_length)
        if length > MAX_BODY_BYTES:
            self.close_connection = True
            raise HttpError(413, "Request body is too large")
        return self.rfile.read(length) if length else b""

    @staticmethod
    def _json_object(raw):
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise HttpError(400, "Body is not valid JSON") from None
        if not isinstance(value, dict):
            raise HttpError(400, "Body must be a JSON object")
        return value

    def _bearer(self):
        header = self.headers.get("Authorization") or ""
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer":
            return None
        return token.strip() or None

    def _caller(self):
        """Return (user, org, role) for a known token, None without one; 401 for an unknown one."""
        if self.headers.get("Authorization") is None:
            return None
        token = self._bearer()
        if token not in _seed.TOKENS:
            raise HttpError(401, "Unknown or malformed bearer token")
        return _seed.TOKENS[token]

    def _dispatch(self, method):
        try:
            try:
                raw = self._read_body()
                parts = urlsplit(self.path)
                path = unquote(parts.path)
                try:
                    query = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=False)
                except ValueError:
                    raise HttpError(400, "Query string is not valid") from None
                status, payload = self._route(method, path, query, raw)
            except HttpError as error:
                payload = {"error": error.message}
                if error.code:
                    payload["code"] = error.code
                status = error.status
            except Exception as error:  # never let a request take the server down
                status, payload = 500, {"error": "Internal error in the stand-in: " + type(error).__name__}
            self._send(status, payload)
        except (BrokenPipeError, ConnectionError):
            self.close_connection = True

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_PATCH(self):  # noqa: N802
        self._dispatch("PATCH")

    def do_PUT(self):  # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self):  # noqa: N802
        self._dispatch("DELETE")

    def do_HEAD(self):  # noqa: N802
        self._dispatch("HEAD")

    def do_OPTIONS(self):  # noqa: N802
        self._dispatch("OPTIONS")

    # --- routing ----------------------------------------------------------

    def _route(self, method, path, query, raw):
        if len(path) > 1:
            path = path.rstrip("/")

        def only(*allowed):
            if method not in allowed:
                raise HttpError(405, "Method not allowed")

        if path == "/__reset":
            only("POST")
            self.server.store.reset()
            return 200, {"reset": True}
        if path == "/__state/payments":
            only("GET")
            return self._state_payments(query)
        if path == "/api/health":
            only("GET")
            return 200, {"status": "ok"}
        if path == "/api/cron/reminders":
            only("GET")
            return self._cron_reminders()
        if path == "/api/stripe/webhook":
            only("POST")
            return self._webhook(raw)
        if path == "/api/refunds":
            only("POST")
            return self._refunds(raw)
        if path.startswith("/api/invoices/"):
            invoice_id = path[len("/api/invoices/"):]
            if not invoice_id or "/" in invoice_id:
                raise HttpError(404, "Not found")
            only("GET")
            return self._api_invoice(invoice_id)
        if path.startswith("/rest/v1/"):
            table = path[len("/rest/v1/"):]
            if table not in REST_TABLES:
                raise HttpError(404, "Unknown table")
            if method == "GET":
                return self._rest_select(table, query)
            if method == "PATCH" and table in PATCHABLE_COLUMNS:
                return self._rest_patch(table, query, raw)
            raise HttpError(405, "Method not allowed")
        raise HttpError(404, "Not found")

    # --- REST (stands in for the Supabase data API) ------------------------

    def _rest_auth(self):
        if self.headers.get("apikey") != _seed.ANON_KEY:
            raise HttpError(401, "Invalid API key")
        return self._caller()

    @staticmethod
    def _rest_filters(query):
        filters = {}
        for key, value in query:
            if key == "select":
                continue
            if key not in ("org_id", "id"):
                raise HttpError(400, "Unsupported filter: " + key)
            if not value.startswith("eq."):
                raise HttpError(400, "Only the eq. operator is supported")
            filters[key] = value[3:]
        return filters

    def _require_grant(self, caller):
        """Without a table grant for anon, the Data API refuses before any policy runs."""
        if caller is None and not self.server.rules["rest.anon.table_grants"]:
            raise HttpError(401, "permission denied for table", code="42501")

    def _select_allows(self, table, caller, org_id):
        """Would the SELECT policy of the table let this caller see a row of org_id?"""
        scope = self.server.rules["rest.%s.select" % table]
        if scope == "public":
            return True
        if caller is None:
            return False
        if scope == "authenticated":
            return True
        if scope == "org_member":
            return org_id == caller[1]
        raise HttpError(500, "Unknown select scope in rules.py")

    def _rest_select(self, table, query):
        caller = self._rest_auth()
        self._require_grant(caller)
        filters = self._rest_filters(query)
        scope = self.server.rules["rest.%s.select" % table]

        clauses, params = [], []
        if scope == "public":
            pass
        elif caller is None:
            # Granted to anon, but row level security is on and no policy names anon:
            # the answer is an empty list, as on the real Data API.
            return 200, []
        elif scope == "authenticated":
            pass
        elif scope == "org_member":
            clauses.append("org_id = ?")
            params.append(caller[1])
        else:
            raise HttpError(500, "Unknown select scope in rules.py")

        for column, value in filters.items():
            clauses.append(column + " = ?")
            params.append(value)

        sql = "select * from " + table
        if clauses:
            sql += " where " + " and ".join(clauses)
        sql += " order by id"
        return 200, self.server.store.query(sql, params)

    def _rest_patch(self, table, query, raw):
        """UPDATE through the Data API, with the three checks Postgres applies.

        1. The existing row must pass the UPDATE policy's "using" (else: no row, []).
        2. The new row must pass the UPDATE policy's "with check"; when the policy
           has none, "using" is applied to the new row instead.
        3. Because the statement reads the row (it has a filter and returns the
           result), the new row must also pass the SELECT policy of the table.
        A new row that fails 2 or 3 is error 42501, answered with 403.
        """
        caller = self._rest_auth()
        self._require_grant(caller)
        filters = self._rest_filters(query)
        if "id" not in filters:
            raise HttpError(400, "An id=eq. filter is required")
        changes = self._json_object(raw)
        if not changes:
            raise HttpError(400, "Nothing to update")
        for column, value in changes.items():
            if column not in PATCHABLE_COLUMNS[table]:
                raise HttpError(400, "Column cannot be updated: " + str(column)[:40])
            if not (isinstance(value, str) or (column in NULLABLE_COLUMNS and value is None)):
                raise HttpError(400, "Value of %s must be a string" % column)
        if "status" in changes and changes["status"] not in INVOICE_STATUSES:
            raise HttpError(400, "Unknown status", code="23514")
        if "due_date" in changes and not _is_iso_date(changes["due_date"]):
            raise HttpError(400, "due_date must look like 2027-01-31", code="22007")
        if "org_id" in changes and changes["org_id"] not in _seed.ORGS:
            raise HttpError(409, "Organisation does not exist", code="23503")
        if caller is None:
            # Granted to anon, but every update policy is "to authenticated": no row matches.
            return 200, []

        rules = self.server.rules
        using = rules["rest.%s.update.using" % table]
        check = rules["rest.%s.update.check" % table]
        if check is None:
            check = using

        store = self.server.store
        with store.lock:
            sql, params = "select * from %s where id = ?" % table, [filters["id"]]
            if "org_id" in filters:
                sql += " and org_id = ?"
                params.append(filters["org_id"])
            rows = store.query(sql, params)

            # 1. "using" on the existing row (and the SELECT policy, since the filter reads it).
            if using == "org_member":
                rows = [row for row in rows if row["org_id"] == caller[1]]
            rows = [row for row in rows if self._select_allows(table, caller, row["org_id"])]
            if not rows:
                return 200, []
            row = rows[0]
            new_org = changes.get("org_id", row["org_id"])

            # 2. "with check" on the new row.
            if check == "org_member" and new_org != caller[1]:
                raise HttpError(
                    403,
                    'new row violates row-level security policy for table "%s"' % table,
                    code="42501",
                )
            # 3. SELECT policy on the new row.
            if not self._select_allows(table, caller, new_org):
                raise HttpError(
                    403,
                    'new row violates row-level security policy for table "%s"' % table,
                    code="42501",
                )

            assignments = ", ".join(column + " = ?" for column in changes)
            store.execute(
                "update %s set %s where id = ?" % (table, assignments),
                list(changes.values()) + [row["id"]],
            )
            return 200, store.query("select * from %s where id = ?" % table, [row["id"]])

    # --- app routes (stand in for the Next.js route handlers) --------------

    def _session(self):
        caller = self._caller()
        if caller is None:
            raise HttpError(401, "Unauthorized")
        return caller

    def _api_invoice(self, invoice_id):
        caller = self._session()
        rows = self.server.store.query("select * from invoices where id = ?", [invoice_id])
        if self.server.rules["api.invoice.org_check"]:
            rows = [row for row in rows if row["org_id"] == caller[1]]
        if not rows:
            raise HttpError(404, "Not found")
        return 200, rows[0]

    def _refunds(self, raw):
        user, org, membership_role = self._session()
        body = self._json_object(raw)

        invoice_id = body.get("invoice_id")
        amount = body.get("amount")
        body_role = body.get("role")
        if not isinstance(invoice_id, str) or not invoice_id:
            raise HttpError(400, "Invalid request")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise HttpError(400, "Invalid request")
        if body_role is not None and body_role not in ("owner", "staff"):
            raise HttpError(400, "Invalid request")

        store = self.server.store
        with store.lock:
            rows = store.query("select * from invoices where id = ?", [invoice_id])
            if not rows or rows[0]["org_id"] != org:
                raise HttpError(404, "Not found")
            invoice = rows[0]

            if self.server.rules["api.refunds.role_source"] == "body" and body_role is not None:
                role = body_role
            else:
                role = membership_role
            if role != "owner":
                raise HttpError(403, "Only owners can issue refunds")

            if invoice["status"] != "paid":
                raise HttpError(409, "Only paid invoices can be refunded")
            if amount > invoice["total_cents"]:
                raise HttpError(400, "Refund exceeds the invoice total")

            refund_id = store.next_id("ref")
            store.execute(
                "insert into refunds values (?, ?, ?, ?, ?)",
                [refund_id, org, invoice_id, amount, user],
            )
        return 200, {"refund_id": refund_id, "invoice_id": invoice_id, "amount": amount}

    def _webhook(self, raw):
        rules = self.server.rules
        if rules["api.webhook.verify_signature"]:
            header = self.headers.get("Stripe-Signature")
            if not verify_signature(header, raw, _seed.WEBHOOK_SECRET):
                raise HttpError(400, "Invalid signature")

        event = self._json_object(raw)
        event_id, event_type = event.get("id"), event.get("type")
        if not isinstance(event_id, str) or not event_id or not isinstance(event_type, str):
            raise HttpError(400, "Invalid payload")
        handled = PAID_EVENT_TYPES if rules["api.webhook.async_events"] else PAID_EVENT_TYPES[:1]
        if event_type not in handled:
            return 200, {"received": True}
        if rules["api.webhook.require_paid"] and event.get("payment_status") != "paid":
            return 200, {"received": True}

        invoice_id, amount = event.get("invoice_id"), event.get("amount")
        if not isinstance(invoice_id, str) or not invoice_id:
            raise HttpError(400, "Missing invoice reference")
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise HttpError(400, "Missing invoice reference")

        store = self.server.store
        with store.lock:
            rows = store.query("select * from invoices where id = ?", [invoice_id])
            if not rows:
                raise HttpError(404, "Invoice not found")
            invoice = rows[0]

            if rules["api.webhook.check_amount"] and amount != invoice["total_cents"]:
                raise HttpError(400, "Amount does not match the invoice")

            if rules["api.webhook.idempotent"]:
                if store.query("select id from stripe_events where id = ?", [event_id]):
                    return 200, {"received": True, "duplicate": True}
                store.execute("insert into stripe_events values (?)", [event_id])

            store.execute(
                "insert into payments values (?, ?, ?, ?, ?, ?)",
                [store.next_id("pay"), invoice["org_id"], invoice_id, amount, event_id,
                 _seed.REFERENCE_TIMESTAMP],
            )
            store.execute(
                "update invoices set status = 'paid', paid_at = ? where id = ?",
                [_seed.REFERENCE_TIMESTAMP, invoice_id],
            )
        return 200, {"received": True}

    def _cron_reminders(self):
        rules = self.server.rules
        if rules["api.cron.require_secret"]:
            token = self._bearer()
            if token is None or not hmac.compare_digest(
                token.encode("utf-8"), _seed.CRON_SECRET.encode("utf-8")
            ):
                raise HttpError(401, "Unauthorized")

        record = rules["api.cron.record_attempts"]
        sql = (
            "select i.id, c.email from invoices i join customers c on c.id = i.customer_id "
            "where i.status = 'sent' and i.due_date < ?"
        )
        if record:
            # The fixed query leaves out customers without an email address and
            # invoices that were already tried.
            sql += " and c.email is not null and i.id not in (select invoice_id from reminders)"
        sql += " order by i.due_date, i.id"
        params = [_seed.REFERENCE_DATE]
        limit = rules["api.cron.batch_limit"]
        if limit is not None:
            sql += " limit ?"
            params.append(int(limit))

        store = self.server.store
        with store.lock:
            sent = 0
            for row in store.query(sql, params):
                if record:
                    # Every attempt is recorded, whether or not the email goes out.
                    store.execute("insert into reminders values (?)", [row["id"]])
                if row["email"]:
                    sent += 1
        return 200, {"sent": sent}

    # --- test hook ---------------------------------------------------------

    def _state_payments(self, query):
        invoice_id = None
        for key, value in query:
            if key != "invoice_id":
                raise HttpError(400, "Unsupported parameter: " + key)
            invoice_id = value
        if invoice_id is None:
            rows = self.server.store.query("select * from payments order by id")
        else:
            rows = self.server.store.query(
                "select * from payments where invoice_id = ? order by id", [invoice_id]
            )
        return 200, {"invoice_id": invoice_id, "count": len(rows), "payments": rows}


class StandinServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def handle_error(self, request, client_address):
        # A client that disconnects mid-request must not print a traceback or stop the server.
        if getattr(self, "verbose", False):
            super().handle_error(request, client_address)

    def server_close(self):
        super().server_close()
        store = getattr(self, "store", None)
        if store is not None:
            store.close()


def make_server(variant, port=0, overrides=None, verbose=False):
    """Create a stand-in server bound to 127.0.0.1.

    variant    "found" or "fixed"
    port       0 picks a free port; read it back from server.port
    overrides  optional {rule name: value} to flip single rules (see rules.py)

    Call serve_forever() (usually in a thread), then shutdown() and server_close().
    """
    resolved = _rules.resolve(variant, overrides)
    server = StandinServer((HOST, int(port)), Handler)
    server.variant = variant
    server.rules = resolved
    server.store = Store()
    server.verbose = verbose
    server.port = server.server_address[1]
    server.base_url = "http://%s:%d" % (HOST, server.port)
    return server


def start_in_thread(variant, port=0, overrides=None):
    """Start a stand-in in a daemon thread. Returns (server, thread)."""
    server = make_server(variant, port=port, overrides=overrides)
    thread = threading.Thread(target=server.serve_forever, name="standin-" + variant, daemon=True)
    thread.start()
    return server, thread


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Stand-in server for the invented Hodwick sample app. Not Supabase."
    )
    parser.add_argument("--variant", choices=_rules.VARIANTS, default="found")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--verbose", action="store_true", help="log each request to stderr")
    args = parser.parse_args(argv)

    try:
        server = make_server(args.variant, port=args.port, verbose=args.verbose)
    except OSError as error:
        print("Could not bind to %s:%d: %s" % (HOST, args.port, error), file=sys.stderr)
        return 1

    print("Hodwick stand-in (%s) listening on %s" % (args.variant, server.base_url), flush=True)
    print("This is a local stand-in, not Supabase. Stop it with Ctrl+C.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
