"""Rules about the support assistant: tool scoping and request limits."""

from __future__ import annotations

import re

from ..source import is_route
from ..sqlmodel import TENANT_COLUMNS
from .base import LIKELY, ORG_SCOPE, Context, Hit
from .routes import _statement_end

_TOOL_FILE = re.compile(r"\bdescription\s*:|\bparameters\s*:|input_schema|inputSchema|\bexecute\s*[:(]")
_LLM = re.compile(
    r"""@anthropic-ai/sdk|["'`]openai["'`]|["'`]ai["'`]|@ai-sdk/|api\.anthropic\.com|api\.openai\.com"""
    r"""|\b(?:generateText|streamText)\(|\.messages\.create\(|\.chat\.completions\.create\("""
    r"""|JSON\.stringify\(\s*\{[^}]*\bmessages\b"""
)
_LIMITER = re.compile(r"rate[-_ ]?limit|\bRatelimit\b|\blimiter\b|\bthrottle|\b429\b", re.I)


def assistant_tool_not_scoped(ctx: Context) -> list[Hit]:
    """An assistant tool that looks up a record by id without limiting the lookup to the caller's organisation."""
    hits = []
    for path in sorted(ctx.sources):
        src = ctx.sources[path]
        if is_route(path) or src.is_client():
            continue
        if not (re.search(r"tool", path + "\n" + src.code, re.I) and _TOOL_FILE.search(src.code)):
            continue    # not a file that declares tools for a language model
        reported = set()
        for q in re.finditer(r"\.from\(\s*[\"'`](\w+)[\"'`]\s*\)", src.code):
            table_name = q.group(1)
            table = ctx.sql.tables.get(table_name)
            if table is not None and not table.tenant_columns():
                continue
            chain = src.code[q.start():_statement_end(src, q.end())]
            if not re.search(r"\.select\(", chain):
                continue
            start, end = src.enclosing_function(q.start())
            if ORG_SCOPE.search(src.code, start, end):
                continue
            tool = _tool_name(src, q.start(), start)
            if (tool, table_name) in reported:
                continue
            reported.add((tool, table_name))
            line = src.line(q.start())
            end_line = src.line(q.start() + len(chain.rstrip()))
            column = (table.tenant_columns()[0] if table else TENANT_COLUMNS[0])
            hits.append(Hit(
                rule="assistant-tool-not-scoped", file=path, line=line, end_line=end_line, status=LIKELY,
                how=(f"The tool {tool} reads from {table_name} by the id it is given and does not filter by {column}. "
                     "The id comes from the conversation, so the person chatting chooses it."),
                highlight=list(range(line, end_line + 1)),
                params={"tool": tool, "table": table_name},
                data={"tool": tool, "table": table_name},
            ))
    return hits


def _tool_name(src, offset: int, fn_start: int) -> str:
    before = src.code[:offset]
    candidates = []
    for pattern in (
        r"""name\s*:\s*["'`](\w+)["'`]""",
        r"""(?:async\s+)?function\s+(\w+)\s*\(""",
        r"""\b(\w+)\s*:\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>""",
        r"""(?:const|let)\s+(\w+)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*(?::[^=]+)?=>""",
        r"""\b(?:async\s+)?(\w+)\s*\([^)]*\)\s*(?::[^{]+)?\{""",
        r"""case\s+["'`](\w+)["'`]\s*:""",
    ):
        found = None
        for found in re.finditer(pattern, before):
            pass
        if found and found.group(1) not in ("if", "for", "while", "switch", "catch", "function", "execute", "handler", "run", "call"):
            candidates.append((found.start(), found.group(1)))
    if not candidates:
        return "in this file"
    name = max(candidates)[1]
    # Prefer the name the model sees, when a declared tool matches the function (lookupInvoice -> lookup_invoice).
    plain = name.replace("_", "").lower()
    for declared in re.findall(r"""(?:name\s*:|case)\s*["'`](\w+)["'`]""", src.code):
        if declared.replace("_", "").lower() == plain:
            return declared
    return name


def _calls_model(ctx: Context, start: str):
    """Does this file, or a local module it imports, call a language model?
    Returns (found, via, limited): via is the module that makes the call."""
    seen = {start}
    queue = [start]
    while queue:
        current = queue.pop(0)
        code = ctx.sources[current].code
        if _LIMITER.search(code):
            return False, None, True
        if _LLM.search(code):
            return True, (current if current != start else None), False
        for target, _line, _names in ctx.local_imports(current):
            if target not in seen:
                seen.add(target)
                queue.append(target)
    return False, None, False


def no_rate_limit(ctx: Context) -> list[Hit]:
    """A route that calls a paid language model for every request with no limit per caller."""
    hits = []
    middleware = [src for path, src in ctx.sources.items() if re.search(r"(^|/)middleware\.\w+$", path)]
    if any(_LIMITER.search(src.code) for src in middleware):
        return hits
    for src in ctx.routes():
        found, via, _limited = _calls_model(ctx, src.path)
        if not found:
            continue
        handlers = src.handlers()
        line = src.line(handlers[0][1]) if handlers else 1
        hits.append(Hit(
            rule="no-rate-limit", file=src.path, line=line, end_line=line, status=LIKELY,
            how=("Each request to this route calls the language model"
                 + (f" (through {via})" if via else "")
                 + ". Neither the route, the modules it imports nor a middleware file counts requests per caller "
                   "or answers with \"too many requests\". A limit may still exist outside the code, at the host or CDN."),
            highlight=[line],
        ))
    return hits
