"""Rules about server routes: webhooks, admin client use, trusted input, cron, errors."""

from __future__ import annotations

import re

from .. import sqlmodel
from ..source import Source, match_close
from .base import CONFIRMED, LIKELY, ORG_SCOPE, Context, Hit, handler_extents

_WRITE = re.compile(r"\.(insert|update|upsert|delete|rpc)\(")
_VERIFY_CALL = re.compile(r"\bconstructEvent(?:Async)?\(")
_HMAC = re.compile(r"\bcreateHmac\(|\bsubtle\.(?:sign|verify)\(")
_VERIFY_HELPER = re.compile(r"\b(verif\w*(?:Signature|Webhook|Stripe|Event)\w*)\(")
_BODY_READ = re.compile(r"\.(json|text|arrayBuffer|formData)\(\)|\bJSON\.parse\(")


def _signature_verified(ctx: Context, src: Source) -> bool:
    code = src.code
    if _VERIFY_CALL.search(code):
        return True
    if _HMAC.search(code) and re.search(r"timingSafeEqual\(|[!=]==", code):
        return True
    for m in _VERIFY_HELPER.finditer(code):
        name = m.group(1)
        if re.search(r"function\s+" + re.escape(name) + r"\b", code):
            continue  # defined here without constructEvent or an HMAC: not a real check
        for target, _line, names in ctx.local_imports(src.path):
            if name in names:
                helper = ctx.sources[target].code
                if _VERIFY_CALL.search(helper) or _HMAC.search(helper):
                    return True
                break
        else:
            return True  # imported from a package we cannot read; do not guess
    return False


def webhook_no_signature(ctx: Context) -> list[Hit]:
    """A payment webhook that acts on the request body without checking who sent it."""
    hits = []
    for src in ctx.routes():
        if not ctx.is_webhook(src) or _signature_verified(ctx, src):
            continue
        for method, start, end in handler_extents(src):
            if method not in ("POST", "*"):
                continue
            first = src.line(start)
            body = _BODY_READ.search(src.code, start, end)
            body_line = src.line(body.start()) if body else first
            reads_header = re.search(r"stripe-signature", src.code[start:end], re.I)
            how = ("The handler reads the request body and acts on it. "
                   + ("It reads the Stripe-Signature header but never checks it against the signing secret."
                      if reads_header else
                      "Nothing in the file reads the Stripe-Signature header or calls Stripe's signature check."))
            hits.append(Hit(
                rule="webhook-no-signature", file=src.path, line=first, end_line=body_line,
                status=LIKELY, how=how, highlight=[body_line],
            ))
            break
    return hits


_IDEMPOTENT = re.compile(
    r"""\.upsert\([\s\S]{0,400}?onConflict"""
    r"""|\.eq\(\s*["'`]\w*event\w*["'`]"""
    r"""|\b23505\b"""
    r"""|\.from\(\s*["'`]\w*(?:processed|webhook|stripe)_\w*["'`]\s*\)"""
    r"""|\bidempoten""",
    re.I,
)
_EVENT_ID = r"\b(?:event|evt|stripeEvent)\??\.id\b"


def _idempotent_in_database(ctx: Context, src: Source) -> bool:
    """The event id is handed to the database and the database refuses repeats."""
    code = src.code
    # insert({... some_column: event.id ...}) into a table where that column is unique
    for m in re.finditer(r"\.from\(\s*[\"'`](\w+)[\"'`]\s*\)\s*\.(?:insert|upsert)\(", code):
        close = match_close(src.bare, m.end() - 1)
        column = re.search(r"(\w+)\s*:\s*" + _EVENT_ID, code[m.end():close])
        if column and sqlmodel.has_unique(ctx.sql, m.group(1), column.group(1)):
            checked = re.search(r"\berror\b", code[close:close + 400]) or re.search(r"\{\s*error\b[^}]*\}\s*=\s*await[^;]{0,200}$", code[:m.start()][-300:])
            if checked:
                return True
    # rpc("fn", {... event.id ...}) where the SQL function guards against repeats
    for m in re.finditer(r"\.rpc\(\s*[\"'`](\w+)[\"'`]", code):
        close = match_close(src.bare, src.bare.find("(", m.start()))
        if not re.search(_EVENT_ID, code[m.end():close]):
            continue
        function = ctx.sql.functions.get(m.group(1).lower())
        if function is None:
            return True     # the function is not in the code we were given; do not guess
        if re.search(r"on\s+conflict|unique_violation|\bif\s+(?:not\s+)?(?:exists|found)\b", function, re.I):
            return True
    return False


def webhook_not_idempotent(ctx: Context) -> list[Hit]:
    """A webhook that records a payment without remembering which events it has already handled."""
    hits = []
    for src in ctx.routes():
        if not ctx.is_webhook(src):
            continue
        write = _WRITE.search(src.code)
        if not write or _IDEMPOTENT.search(src.code) or _idempotent_in_database(ctx, src):
            continue
        insert = re.search(r"\.insert\(", src.code) or write
        line = src.line(insert.start())
        end = src.line(match_close(src.bare, src.bare.find("(", insert.start())))
        stores = re.search(r"\w+\s*:\s*" + _EVENT_ID, src.code)
        hits.append(Hit(
            rule="webhook-not-idempotent", file=src.path, line=line, end_line=end, status=LIKELY,
            how=("The handler writes to the database for every delivery. "
                 + ("It stores the event id with the payment, but nothing looks the id up first and the column is not unique in the migrations. "
                    if stores else "Nothing in the file looks up or stores the event id first. ")
                 + "Stripe delivers the same event more than once when a reply is slow or lost."),
            highlight=list(range(line, min(end, line + 7) + 1)),
        ))
    return hits


def _uses_admin(ctx: Context, src: Source, start: int, end: int) -> re.Match | None:
    names = ctx.admin_names(src.path)
    if not names:
        return None
    body = src.code[start:end]
    aliases = set(names)
    for name in sorted(names):
        for m in re.finditer(r"(?:const|let|var)\s+(\w+)\s*=\s*(?:await\s+)?" + re.escape(name) + r"\b", src.code):
            aliases.add(m.group(1))
    pattern = re.compile(r"\b(?:" + "|".join(re.escape(a) for a in sorted(aliases)) + r")\b(?:\(\))?\s*\.\s*(?:from|rpc)\(")
    m = pattern.search(body)
    if not m:
        return None
    return re.compile(pattern.pattern).search(src.code, start, end)


def route_admin_client_no_org_check(ctx: Context) -> list[Hit]:
    """A user-facing route that reads data with the service-role client (which
    skips row level security) and never compares the row's organisation with the caller's."""
    hits = []
    for src in ctx.routes():
        if ctx.is_webhook(src) or ctx.is_cron(src):
            continue  # machine callers; their checks are covered by the webhook and cron rules
        for method, start, end in handler_extents(src):
            use = _uses_admin(ctx, src, start, end)
            if not use or ORG_SCOPE.search(src.code, start, end):
                continue
            line = src.line(use.start())
            stmt_end = src.bare.find(";", use.start())
            end_line = src.line(stmt_end if stmt_end != -1 and stmt_end < end else use.end())
            signed_in = re.search(r"\.auth\.getUser\(|getSession\(|getUser\(|auth\(\)", src.code[start:end])
            hits.append(Hit(
                rule="route-admin-client-no-org-check", file=src.path, line=line, end_line=end_line,
                status=LIKELY,
                how=(f"The {method if method != '*' else ''} handler queries the database with the service-role client, "
                     "which skips row level security, and "
                     + ("checks that the caller is signed in but never compares the row's organisation with the caller's."
                        if signed_in else "nothing in the handler checks who the caller is or which organisation they belong to.")
                     ).replace("The  handler", "The handler"),
                highlight=list(range(line, end_line + 1)),
                data={"method": method},
            ))
    return hits


_PRIVILEGE = r"(role|isAdmin|is_admin|admin|userRole|user_role|isOwner|is_owner|permissions)"
_JSON_CALL = r"\w+\.(?:json|formData)\(\)"


def _body_vars(code: str) -> set[str]:
    """Names that hold the request body or a parsed copy of it.

    Starts from `x = await request.json()` and follows plain hand-offs only:
    `y = x`, `y = schema.parse(x)`, `y = schema.safeParse(x)`, `y = parsed.data`.
    A database row looked up with a value from the body is not the body.
    """
    tainted = set(re.findall(r"\b(\w+)\s*(?::[^=\n]+)?=\s*\(?\s*(?:await\s+)?\(?\s*" + _JSON_CALL, code))
    tainted -= {"const", "let", "var"}
    changed = True
    while changed:
        changed = False
        names = "|".join(re.escape(t) for t in sorted(tainted)) or r"(?!x)x"
        source = r"(?:await\s+)?(?:" + names + r"|" + _JSON_CALL + r")"
        pattern = re.compile(
            r"(?:const|let|var)\s+(\w+)\s*(?::[^=\n]+)?=\s*(?:await\s+)?"
            r"(?:[\w.]+\.(?:parse|safeParse|parseAsync|safeParseAsync)\(\s*" + source + r"\s*\)|\(?\s*" + source + r"\s*\)?)"
            r"(?:\.data)?(?:\s+as\s+[\w.<>\[\], ]+)?\s*;?\s*$", re.M)
        for m in pattern.finditer(code):
            if m.group(1) not in tainted:
                tainted.add(m.group(1))
                changed = True
    return tainted


def role_from_request_body(ctx: Context) -> list[Hit]:
    """A permission decision made on a value the caller typed into the request."""
    hits = []
    for src in ctx.routes():
        code = src.code
        body_vars = _body_vars(code)
        names = "|".join(re.escape(v) for v in sorted(body_vars)) or r"(?!x)x"
        body_expr = r"(?:\(?\s*(?:await\s+)?(?:" + names + r"|" + _JSON_CALL + r")\s*\)?(?:\.data)?)"
        found = None      # (offset of the read, expression or local name to follow, field name)
        # const { amount, role } = body   /   = await request.json()
        for m in re.finditer(r"(?:const|let|var)\s*\{([^}]*)\}\s*(?::[^=]+)?=\s*" + body_expr + r"\s*(?:as\s+[\w.<>\[\], ]+)?\s*;?\s*$", code, re.M):
            field = re.search(r"(?:^|,)\s*" + _PRIVILEGE + r"\s*(?::\s*(\w+))?\s*(?:=[^,]+)?\s*(?=,|$)", m.group(1).strip())
            if field:
                found = (m.start(), field.group(2) or field.group(1), field.group(1))
                break
        if not found:
            m = re.search(r"\b(?:" + names + r")(?:\.data)?\??(?:\.|\[\s*[\"'])" + _PRIVILEGE + r"\b", code)
            if m:
                found = (m.start(), re.escape(m.group(0)), m.group(1))
                # const role = body.role ?? session.role
                line_start = code.rfind("\n", 0, m.start()) + 1
                local = re.match(r"\s*(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=", code[line_start:m.start()])
                if local:
                    found = (m.start(), local.group(1), m.group(1))
        if not found:
            continue
        offset, follow, field_name = found
        name = follow if "\\" in follow else re.escape(follow)
        decision = None
        for d in re.finditer(
            r"(?<![\w.])" + name + r"\s*[!=]==?|[!=]==?\s*" + name + r"(?![\w(])|\.includes\(\s*" + name + r"\s*\)"
            r"|\bif\s*\(\s*!?\s*" + name + r"\s*[)&|]", code):
            if d.start() >= offset or "\\" not in follow:
                decision = d
                break
        if not decision:
            continue
        read_line, decision_line = src.line(offset), src.line(decision.start())
        first, last = min(read_line, decision_line), max(read_line, decision_line)
        hits.append(Hit(
            rule="role-from-request-body", file=src.path, line=first, end_line=last, status=LIKELY,
            how=(f"The handler takes \"{field_name}\" from the request body on line {read_line} and uses it to decide "
                 f"what the caller may do on line {decision_line}. The caller writes the request body."),
            highlight=sorted({read_line, decision_line}),
            params={"field": field_name},
        ))
    return hits


def cron_no_secret(ctx: Context) -> list[Hit]:
    """A scheduled-job route that anyone on the internet can call."""
    hits = []
    for src in ctx.routes():
        if not ctx.is_cron(src):
            continue
        code = src.code
        reads_secret = re.search(r"process\.env\.\w*(?:SECRET|TOKEN|KEY)\w*", code)
        reads_header = re.search(r"headers\b[\s\S]{0,40}?(?:get\(|\[)\s*[\"'`](?:authorization|x-[\w-]+)[\"'`]", code, re.I)
        rejects = re.search(r"\b40[13]\b", code)
        if reads_secret and reads_header and rejects:
            continue
        handlers = handler_extents(src)
        line = src.line(handlers[0][1])
        hits.append(Hit(
            rule="cron-no-secret", file=src.path, line=line, end_line=line, status=LIKELY,
            how=("The scheduled-job handler starts its work straight away. "
                 "It does not compare a secret from the request with one held on the server, so any visitor who knows the address can start it."),
            highlight=[line],
        ))
    return hits


_TIME_BUDGET = re.compile(r"\bmaxDuration\b|AbortController|AbortSignal\.timeout|\bdeadline\b|\btimeBudget\b|Date\.now\(\)\s*-\s*\w+\s*>", re.I)


def unbounded_loop_no_timeout(ctx: Context) -> list[Hit]:
    """A loop that does slow work for every row of a query that has no row limit,
    is not limited to one organisation, and runs with no time budget."""
    hits = []
    for path in sorted(ctx.sources):
        src = ctx.sources[path]
        if src.is_client() or _TIME_BUDGET.search(src.code):
            continue
        code = src.code
        for q in re.finditer(r"(?:const|let|var)\s*\{\s*data(?:\s*:\s*(\w+))?[^}]*\}\s*=\s*await\s+", code):
            var = q.group(1) or "data"
            stmt_end = _statement_end(src, q.end())
            chain = code[q.end():stmt_end]
            if ".from(" not in chain or ".select(" not in chain:
                continue
            if re.search(r"\.(limit|range|single|maybeSingle)\(", chain) or ORG_SCOPE.search(chain):
                continue    # bounded, or limited to one organisation's rows
            if re.search(r"""\.eq\(\s*["'`](?:id|user_id)["'`]""", chain):
                continue
            loop = re.search(
                r"for\s+(?:await\s+)?\(\s*(?:const|let|var)\s+[\w{}\[\],\s]+\s+of\s+\(?\s*" + re.escape(var) + r"\b[^)]*\)\s*\{"
                r"|\b" + re.escape(var) + r"\b[!?]?\s*(?:\?\?\s*\[\]\s*\)?|\|\|\s*\[\]\s*\)?)?\s*\.\s*(?:forEach|map)\(",
                code[stmt_end:],
            )
            if not loop:
                continue
            loop_at = stmt_end + loop.start()
            loop_end = match_close(src.bare, stmt_end + loop.end() - 1)
            if not re.search(r"\bawait\b|\basync\b", code[loop_at:loop_end]):
                continue
            table = re.search(r"\.from\(\s*[\"'`](\w+)[\"'`]", chain)
            q_line, loop_line = src.line(q.start()), src.line(loop_at)
            hits.append(Hit(
                rule="unbounded-loop-no-timeout", file=src.path, line=q_line, end_line=loop_line, status=LIKELY,
                how=(f"The query on line {q_line} loads every matching row"
                     f"{' of ' + table.group(1) if table else ''} across all organisations with no limit, and the loop on line {loop_line} "
                     "waits on slow work for each row. The file sets no time budget and no batch size."),
                highlight=sorted({q_line, loop_line}),
                params={"table": table.group(1) if table else "rows"},
            ))
            break
    return hits


def _statement_end(src: Source, offset: int) -> int:
    depth = 0
    bare = src.bare
    for i in range(offset, len(bare)):
        ch = bare[i]
        if ch in "({[":
            depth += 1
        elif ch in ")}]":
            depth -= 1
            if depth < 0:
                return i
        elif ch == ";" and depth == 0:
            return i
        elif ch == "\n" and depth == 0:
            nxt = bare[i + 1:i + 200].lstrip()
            if not nxt.startswith((".", "?.")):
                return i
    return len(bare)


def stack_trace_in_response(ctx: Context) -> list[Hit]:
    """An error's stack trace placed in the body of a response."""
    hits = []
    call = re.compile(r"\b(?:NextResponse\.json|Response\.json|new\s+(?:Next)?Response|res(?:ponse)?\.(?:status\([^)]*\)\.)?(?:json|send))\s*\(")
    for path in sorted(ctx.sources):
        src = ctx.sources[path]
        lines = []
        for m in call.finditer(src.code):
            open_index = m.end() - 1
            close = match_close(src.bare, open_index)
            for s in re.finditer(r"\b\w+(?:\?)?\.stack\b", src.bare[open_index:close]):
                lines.append(src.line(open_index + s.start()))
        if not lines:
            continue
        lines = sorted(set(lines))
        hits.append(Hit(
            rule="stack-trace-in-response", file=src.path, line=lines[0], end_line=lines[0], status=CONFIRMED,
            how=("The code shows it directly: the error's stack trace is placed in the response body"
                 f" on line{'s' if len(lines) > 1 else ''} {', '.join(str(n) for n in lines[:-1]) + ' and ' + str(lines[-1]) if len(lines) > 1 else lines[0]}."),
            highlight=[lines[0]],
            more_code=[(src.path, n, n, [n]) for n in lines[1:4]],
        ))
    return hits
