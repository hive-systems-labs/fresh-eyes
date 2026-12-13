"""A small reader for Postgres migrations: tables, row level security, policies.

It splits statements, then recognises `create table`, `alter table ... enable row
level security`, `create policy`, `alter policy`, `drop policy` and `drop table`.
Migrations are applied in file-name order, so a later file can replace an
earlier policy. Anything else is ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TENANT_COLUMNS = (
    "org_id", "organization_id", "organisation_id", "tenant_id", "team_id",
    "workspace_id", "account_id", "company_id",
)


@dataclass
class Table:
    name: str
    file: str
    line: int
    end_line: int
    columns: list[str] = field(default_factory=list)
    rls: bool = False
    rls_file: str | None = None
    rls_line: int | None = None
    body: str = ""          # text between the parentheses of create table

    def tenant_columns(self) -> list[str]:
        return [c for c in self.columns if c in TENANT_COLUMNS]


@dataclass
class Policy:
    name: str
    table: str
    command: str            # select, insert, update, delete, all
    roles: list[str]
    permissive: bool
    using: str | None
    check: str | None
    file: str
    line: int
    end_line: int
    using_line: int | None = None
    check_line: int | None = None


@dataclass
class SqlModel:
    tables: dict = field(default_factory=dict)      # name -> Table
    policies: list = field(default_factory=list)
    functions: dict = field(default_factory=dict)   # name -> full statement text
    unique_indexes: list = field(default_factory=list)  # (table, [columns])

    def policies_for(self, table: str) -> list[Policy]:
        return [p for p in self.policies if p.table == table]


def blank_sql(text: str) -> str:
    """Blank comments, keep offsets. Quoted strings and dollar-quoted bodies stay."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        two = text[i:i + 2]
        ch = text[i]
        if two == "--":
            j = text.find("\n", i)
            j = n if j == -1 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif two == "/*":
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            for k in range(i, j):
                if text[k] != "\n":
                    out[k] = " "
            i = j
        elif ch == "'":
            j = i + 1
            while j < n:
                if text[j] == "'" and text[j + 1:j + 2] == "'":
                    j += 2
                elif text[j] == "'":
                    break
                else:
                    j += 1
            i = j + 1
        elif ch == '"':
            j = text.find('"', i + 1)
            i = (n if j == -1 else j) + 1
        elif ch == "$":
            m = re.match(r"\$[A-Za-z_]*\$", text[i:])
            if m:
                tag = m.group(0)
                j = text.find(tag, i + len(tag))
                i = (n if j == -1 else j) + len(tag)
            else:
                i += 1
        else:
            i += 1
    return "".join(out)


def split_statements(text: str) -> list[tuple[int, int]]:
    """(start, end) offsets of each statement in already blanked text."""
    spans = []
    start = 0
    i, n = 0, len(text)
    depth = 0
    while i < n:
        ch = text[i]
        if ch == "'":
            j = i + 1
            while j < n:
                if text[j] == "'" and text[j + 1:j + 2] == "'":
                    j += 2
                elif text[j] == "'":
                    break
                else:
                    j += 1
            i = j + 1
            continue
        if ch == '"':
            j = text.find('"', i + 1)
            i = (n if j == -1 else j) + 1
            continue
        if ch == "$":
            m = re.match(r"\$[A-Za-z_]*\$", text[i:])
            if m:
                tag = m.group(0)
                j = text.find(tag, i + len(tag))
                i = (n if j == -1 else j) + len(tag)
                continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            spans.append((start, i))
            start = i + 1
        i += 1
    if text[start:].strip():
        spans.append((start, n))
    trimmed = []
    for a, b in spans:
        while a < b and text[a].isspace():
            a += 1
        if a < b:
            trimmed.append((a, b))
    return trimmed


def _ident(raw: str) -> str:
    """A policy name as Postgres stores it: exact when quoted, folded to lower case when not."""
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        return raw[1:-1]
    return raw.lower()


def _name(raw: str) -> str:
    raw = raw.strip()
    parts = re.findall(r'"[^"]+"|[^.\s]+', raw)
    last = parts[-1] if parts else raw
    return last.strip('"').lower()


_IDENT = r'(?:"[^"]+"|[A-Za-z_][\w$]*)'
_QUALIFIED = rf"(?:{_IDENT}\.)?{_IDENT}"


def _balanced(text: str, open_index: int) -> int:
    depth = 0
    i, n = open_index, len(text)
    while i < n:
        ch = text[i]
        if ch == "'":
            j = text.find("'", i + 1)
            i = (n if j == -1 else j) + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return n - 1


def _clause(stmt: str, keyword: str) -> tuple[str | None, int | None]:
    """Find `keyword (expr)` at parenthesis depth 0. Returns (expr, offset)."""
    depth = 0
    i, n = 0, len(stmt)
    pattern = re.compile(keyword + r"\s*\(", re.I)
    while i < n:
        ch = stmt[i]
        if ch == "'":
            j = stmt.find("'", i + 1)
            i = (n if j == -1 else j) + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and (i == 0 or not (stmt[i - 1].isalnum() or stmt[i - 1] == "_")):
            m = pattern.match(stmt, i)
            if m:
                open_index = m.end() - 1
                close = _balanced(stmt, open_index)
                return stmt[open_index + 1:close].strip(), i
        i += 1
    return None, None


def _columns(body: str) -> list[str]:
    columns = []
    depth = 0
    part = ""
    pieces = []
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            pieces.append(part)
            part = ""
        else:
            part += ch
    pieces.append(part)
    for piece in pieces:
        m = re.match(rf"\s*({_IDENT})", piece)
        if not m:
            continue
        word = m.group(1).strip('"').lower()
        if word in ("constraint", "primary", "foreign", "unique", "check", "like", "exclude"):
            continue
        columns.append(word)
    return columns


def normalise_expr(expr: str | None) -> str:
    if expr is None:
        return ""
    text = re.sub(r"\s+", " ", expr.strip().lower())
    while text.startswith("(") and _balanced(text, 0) == len(text) - 1:
        text = text[1:-1].strip()
    return text


_ALWAYS_TRUE = re.compile(r"^(true|1 ?= ?1|'t'(::boolean)?|true::boolean)$")
_ANY_SIGNED_IN = re.compile(
    r"^(auth\.role\(\) ?= ?'authenticated'|auth\.uid\(\) is not null|\(select auth\.uid\(\)\) is not null)$"
)


def trivially_true(expr: str | None) -> str | None:
    """Return 'true' for a literal truth, 'signed_in' for a check that only asks
    whether the caller is signed in, otherwise None."""
    text = normalise_expr(expr)
    if _ALWAYS_TRUE.match(text):
        return "true"
    if _ANY_SIGNED_IN.match(text):
        return "signed_in"
    return None


def load(files: list[tuple[str, str]]) -> SqlModel:
    """Build the model from (path, text) pairs, applied in path order."""
    model = SqlModel()
    for path, text in sorted(files):
        clean = blank_sql(text)

        def line(offset: int) -> int:
            return clean.count("\n", 0, offset) + 1

        for start, end in split_statements(clean):
            stmt = clean[start:end]
            head = re.sub(r"\s+", " ", stmt[:200]).lower()
            if re.match(r"create (?:unlogged |temp |temporary )?table\b", head):
                m = re.match(
                    rf"create\s+(?:unlogged\s+|temp\s+|temporary\s+)?table\s+(?:if\s+not\s+exists\s+)?({_QUALIFIED})\s*\(",
                    stmt, re.I,
                )
                if not m:
                    continue
                open_index = m.end() - 1
                close = _balanced(stmt, open_index)
                name = _name(m.group(1))
                model.tables[name] = Table(
                    name=name, file=path, line=line(start), end_line=line(end),
                    columns=_columns(stmt[open_index + 1:close]),
                    body=stmt[open_index + 1:close],
                )
            elif head.startswith("alter table"):
                m = re.match(
                    rf"alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?({_QUALIFIED})\s+(enable|disable)\s+row\s+level\s+security",
                    stmt, re.I,
                )
                if m:
                    table = model.tables.get(_name(m.group(1)))
                    if table is None:
                        table = Table(name=_name(m.group(1)), file=path, line=line(start), end_line=line(end))
                        model.tables[table.name] = table
                    table.rls = m.group(2).lower() == "enable"
                    table.rls_file, table.rls_line = path, line(start)
                    continue
                m = re.match(
                    rf"alter\s+table\s+(?:if\s+exists\s+)?(?:only\s+)?({_QUALIFIED})\s+add\s+(?:column\s+)?(?:if\s+not\s+exists\s+)?({_IDENT})",
                    stmt, re.I,
                )
                if m and _name(m.group(1)) in model.tables:
                    word = m.group(2).strip('"').lower()
                    if word not in ("constraint", "primary", "foreign", "unique", "check"):
                        model.tables[_name(m.group(1))].columns.append(word)
            elif re.match(r"create (?:or replace )?function\b", head):
                m = re.match(rf"create\s+(?:or\s+replace\s+)?function\s+({_QUALIFIED})", stmt, re.I)
                if m:
                    model.functions[_name(m.group(1))] = stmt
            elif re.match(r"create unique index\b", head):
                m = re.search(rf"\bon\s+(?:only\s+)?({_QUALIFIED})\s*(?:using\s+\w+\s*)?\(([^)]*)\)", stmt, re.I)
                if m:
                    model.unique_indexes.append((_name(m.group(1)), [c.strip().strip('"').lower() for c in m.group(2).split(",")]))
            elif head.startswith("drop table"):
                for raw in re.findall(_QUALIFIED, re.sub(r"(?i)drop\s+table\s+(if\s+exists\s+)?", "", stmt)):
                    name = _name(raw)
                    if name in ("cascade", "restrict"):
                        continue
                    model.tables.pop(name, None)
                    model.policies = [p for p in model.policies if p.table != name]
            elif head.startswith("drop policy"):
                m = re.match(rf"drop\s+policy\s+(?:if\s+exists\s+)?({_IDENT})\s+on\s+({_QUALIFIED})", stmt, re.I)
                if m:
                    pname, table = _ident(m.group(1)), _name(m.group(2))
                    model.policies = [p for p in model.policies if not (p.name == pname and p.table == table)]
            elif head.startswith("create policy") or head.startswith("alter policy"):
                m = re.match(rf"(create|alter)\s+policy\s+({_IDENT})\s+on\s+({_QUALIFIED})", stmt, re.I)
                if not m:
                    continue
                pname, table = _ident(m.group(2)), _name(m.group(3))
                rest = stmt[m.end():]
                rest_offset = start + m.end()
                using, using_at = _clause(rest, "using")
                check, check_at = _clause(rest, r"with\s+check")
                # Options are read from the part before the first clause only.
                cut = min([x for x in (using_at, check_at) if x is not None], default=len(rest))
                options = re.sub(r"\s+", " ", rest[:cut]).lower()
                cmd = re.search(r"\bfor (all|select|insert|update|delete)\b", options)
                roles = re.search(r"\bto ([\w\", ]+?)(?: for | as |$)", options + " ")
                role_list = [r.strip().strip('"') for r in roles.group(1).split(",")] if roles else ["public"]
                using_line = line(rest_offset + using_at) if using_at is not None else None
                check_line = line(rest_offset + check_at) if check_at is not None else None
                if m.group(1).lower() == "alter":
                    for policy in model.policies:
                        if policy.name == pname and policy.table == table:
                            if using is not None:
                                policy.using, policy.using_line = using, using_line
                            if check is not None:
                                policy.check, policy.check_line = check, check_line
                            if roles:
                                policy.roles = role_list
                            if using is not None or check is not None:
                                policy.file, policy.line, policy.end_line = path, line(start), line(end)
                    continue
                model.policies.append(Policy(
                    name=pname, table=table, command=cmd.group(1) if cmd else "all",
                    roles=role_list, permissive="as restrictive" not in options,
                    using=using, check=check, file=path, line=line(start), end_line=line(end),
                    using_line=using_line, check_line=check_line,
                ))
    return model


def has_unique(model: SqlModel, table: str, column: str) -> bool:
    """True when the column alone is unique or the primary key of the table."""
    info = model.tables.get(table)
    if info is not None:
        body = re.sub(r"\s+", " ", info.body.lower())
        if re.search(r"(?:^|,)\s*\"?" + re.escape(column) + r"\"?\s[^,]*\b(?:unique|primary key)\b", body):
            return True
        if re.search(r"\b(?:unique|primary key)\s*\(\s*\"?" + re.escape(column) + r"\"?\s*\)", body):
            return True
    return any(t == table and cols == [column] for t, cols in model.unique_indexes)
