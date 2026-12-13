"""Row level security rules. They read the migrations through sqlmodel."""

from __future__ import annotations

import re

from ..sqlmodel import normalise_expr, trivially_true
from .base import LIKELY, Context, Hit


def _a_row(table: str) -> str:
    """'an invoice' for invoices, 'a customer' for customers; 'a row of x' when the singular is not simple."""
    word = table[:-1] if table.endswith("s") and not table.endswith("ss") else None
    if not word or "_" in word:
        return f"a row of {table}"
    return ("an " if word[0] in "aeiou" else "a ") + word


def _anon_grants(ctx: Context, table: str) -> list[tuple[str, int]]:
    """Lines of the .sql files that grant table to anon, directly or through "all tables in schema public"."""
    found = []
    target = re.compile(
        r"^\s*grant\s+[^;]*?\bon\s+(?:table\s+)?(?:all\s+tables\s+in\s+schema\s+public|[^;]*?\b(?:public\.)?"
        + re.escape(table) + r"\b)[^;]*?\bto\b[^;]*?\b(?:anon|public)\b", re.I)
    for path in sorted(ctx.files):
        if not path.endswith(".sql"):
            continue
        for number, text in enumerate(ctx.files[path].lines, start=1):
            if not text.lstrip().startswith("--") and target.search(text):
                found.append((path, number))
    return found


def _mentions(expr: str | None, columns) -> list[str]:
    text = normalise_expr(expr)
    return [c for c in columns if c in text]


def rls_policy_always_true(ctx: Context) -> list[Hit]:
    """A policy whose condition is always true on a table that holds per-organisation rows."""
    hits = []
    for policy in ctx.sql.policies:
        table = ctx.sql.tables.get(policy.table)
        if table is not None and (not table.rls or not table.tenant_columns()):
            continue  # no RLS: rls-not-enabled reports it. No tenant column: shared data.
        if not policy.permissive:
            continue
        if policy.command == "insert":
            kind, clause_line = trivially_true(policy.check), policy.check_line
        else:
            kind, clause_line = trivially_true(policy.using), policy.using_line
        if not kind:
            continue
        anyone = kind == "true" and any(r in ("public", "anon") for r in policy.roles)
        who = "anyone holding the public key" if anyone else "any signed-in user"
        verb = {"select": "read", "insert": "add", "update": "change", "delete": "delete", "all": "read and change"}[policy.command]
        hits.append(Hit(
            rule="rls-policy-always-true", file=policy.file, line=policy.line, end_line=policy.end_line,
            status=LIKELY,
            how=(f"The policy \"{policy.name}\" on the table {policy.table} has a condition that is always true"
                 f"{' for signed-in users' if kind == 'signed_in' else ''}, so it does not compare the row's organisation with the caller's."),
            highlight=[clause_line or policy.line],
            params={"table": policy.table, "who": who, "Who": who[0].upper() + who[1:], "verb": verb},
            data={"table": policy.table, "command": policy.command},
        ))
    return hits


def rls_not_enabled(ctx: Context) -> list[Hit]:
    """A table that is created but never has row level security switched on."""
    hits = []
    for name in sorted(ctx.sql.tables):
        table = ctx.sql.tables[name]
        if table.rls or not table.columns:
            continue
        grants = _anon_grants(ctx, name)
        how = (f"The migrations create the table {name} and no migration contains "
               f"\"alter table {name} enable row level security\".")
        if grants:
            file, number = grants[0]
            how += (f" {file} line {number} grants the table to anon, the role of every request that carries only "
                    "the public key, so nothing stands between that key and the rows.")
        else:
            how += (" Without row level security every role the table is granted to reaches all its rows. We found no grant "
                    "to anon in the migrations; whether the project grants new tables to anon by default depends on "
                    "how it was set up, which we could not see.")
        hits.append(Hit(
            rule="rls-not-enabled", file=table.file, line=table.line, end_line=table.end_line,
            status=LIKELY,
            how=how,
            highlight=[table.line],
            more_code=[(f, n, n, [n]) for f, n in grants[:2]],
            params={"table": name, "reach": ("Anyone holding the public key, which every visitor's browser receives,"
                                             if grants else "Every signed-in user, and possibly anyone holding the public key,")},
            data={"table": name, "anon_grant": bool(grants)},
        ))
    return hits


def rls_update_without_check(ctx: Context) -> list[Hit]:
    """An UPDATE policy that limits which rows may be changed but not what they may be changed to.

    Postgres reuses the USING expression as the check when WITH CHECK is left
    out ("If only a USING clause is specified, then that clause will be used
    for both USING and WITH CHECK cases", CREATE POLICY documentation). So a
    missing WITH CHECK is safe and is not reported. The flaw is an explicit
    WITH CHECK that is always true, or one that no longer mentions the
    organisation column that USING restricts.
    """
    hits = []
    for policy in ctx.sql.policies:
        if policy.command not in ("update", "all") or not policy.permissive:
            continue
        if policy.check is None or policy.using is None:
            continue
        table = ctx.sql.tables.get(policy.table)
        if table is not None and not table.rls:
            continue
        if trivially_true(policy.using):
            continue  # reported by rls-policy-always-true
        tenant = table.tenant_columns() if table is not None else []
        from ..sqlmodel import TENANT_COLUMNS
        scoped_by = _mentions(policy.using, tenant or TENANT_COLUMNS)
        weak = None
        if trivially_true(policy.check):
            weak = "is always true"
        elif scoped_by and not _mentions(policy.check, scoped_by):
            weak = f"does not mention {scoped_by[0]}"
        if not weak or not scoped_by:
            continue
        how = (f"The policy \"{policy.name}\" on {policy.table} limits which rows may be updated by "
               f"{scoped_by[0]}, but its \"with check\" {weak}, so the new value of {scoped_by[0]} is not checked.")
        open_select = [p for p in ctx.sql.policies if p.table == policy.table and p.permissive
                       and p.command in ("select", "all") and trivially_true(p.using)]
        if open_select:
            how += (f" Postgres also applies the table's SELECT policies to the new row, so with a scoped SELECT policy the "
                    f"change would be refused; here it goes through because \"{open_select[0].name}\" is always true as well. "
                    "Fixing that policy closes this path too, but the check should still say what it means.")
        hits.append(Hit(
            rule="rls-update-without-check", file=policy.file, line=policy.line, end_line=policy.end_line,
            status=LIKELY,
            how=how,
            highlight=[policy.check_line or policy.line],
            params={"table": policy.table, "column": scoped_by[0], "a_row": _a_row(policy.table)},
            data={"table": policy.table},
        ))
    return hits
