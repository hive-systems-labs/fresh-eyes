"""Secrets: the service-role key in browser code, and secret values in committed files."""

from __future__ import annotations

import posixpath
import re

from .base import CONFIRMED, Context, Hit

_ENV_FILE = re.compile(r"^\.env(\.[\w.-]+)?$")
_ENV_TEMPLATE = re.compile(r"\.(example|sample|template|dist|defaults)$")
_SECRET_NAME = re.compile(r"SECRET|SERVICE_ROLE|PRIVATE|PASSWORD|PASSWD|TOKEN|(?:^|_)KEY$")
_PUBLIC_NAME = re.compile(r"ANON|PUBLISHABLE|PUBLIC_KEY")
_SECRET_VALUE = re.compile(r"^(sk|rk)_(live|test)_|^whsec_|^eyJ[\w-]{10,}\.")
_PLACEHOLDER = re.compile(r"^$|^(your|my|xxx+|changeme|change-me|replace|todo|example|placeholder|\.\.\.|<)|<[^>]+>|^\$\{", re.I)
_HARDCODED = re.compile(r"""["'`]((?:sk|rk)_(?:live|test)_[A-Za-z0-9_]{8,}|whsec_[A-Za-z0-9_]{8,}|eyJ[\w-]{20,}\.[\w-]{10,}\.[\w-]{10,})["'`]""")


def mask(value: str) -> str:
    """Keep enough of a secret to recognise it, never the whole value."""
    shown = value[:8] if len(value) > 12 else value[:2]
    return shown + "...[redacted]"


def service_key_in_client(ctx: Context) -> list[Hit]:
    """The service-role key is read from a NEXT_PUBLIC_ variable, or the module
    that reads it is imported by a "use client" component."""
    hits = []
    public_read = re.compile(r"process\.env\.(NEXT_PUBLIC_\w*(?:SERVICE_ROLE|SERVICE_KEY|SECRET)\w*)")
    candidates = set(ctx.service_modules())
    for path, src in ctx.sources.items():
        if public_read.search(src.code):
            candidates.add(path)
    clients = sorted(path for path, src in ctx.sources.items() if src.is_client())
    for path in sorted(candidates):
        src = ctx.sources[path]
        exposed = public_read.search(src.code)
        key_read = exposed or re.search(r"process\.env\.\w*SERVICE_ROLE\w*", src.code)
        key_line = src.line(key_read.start())
        importers = []
        if src.is_client():
            importers.append((path, 1))
        for client in clients:
            chain = ctx.reaches(client, {path})
            if chain:
                importers.append((client, chain[0][1]))
        if not exposed and not importers:
            continue
        reasons = []
        if exposed:
            reasons.append(f"{path} reads the key from {exposed.group(1)}, and Next.js copies every "
                           "NEXT_PUBLIC_ variable into the JavaScript sent to the browser")
        if importers:
            names = ", ".join(file for file, _ in importers[:3])
            reasons.append(f"the module is imported by browser code marked \"use client\" ({names})")
        hits.append(Hit(
            rule="service-key-in-client", file=path, line=key_line, end_line=key_line,
            status=CONFIRMED,
            how="The code shows it directly: " + "; and ".join(reasons) + ".",
            highlight=[key_line],
            more_code=[(file, line, line, [line]) for file, line in importers[:3] if file != path],
            data={"importers": [file for file, _ in importers]},
        ))
    return hits


def secrets_committed(ctx: Context) -> list[Hit]:
    """An env file with real-looking secret values, or a secret written into source code."""
    hits = []
    ignore = ctx.files.get(".gitignore")
    for path in sorted(ctx.files):
        name = posixpath.basename(path)
        info = ctx.files[path]
        if _ENV_FILE.match(name) and not _ENV_TEMPLATE.search(name):
            secret_lines, names, masked = [], [], {}
            for number, raw in enumerate(info.lines, start=1):
                m = re.match(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", raw)
                if not m:
                    continue
                key, value = m.group(1), m.group(2).strip().strip("\"'")
                if value:   # every value of an env file is shortened in the excerpt, public ones too
                    masked[number] = f"{key}={mask(value)}"
                if (_SECRET_NAME.search(key) and not _PUBLIC_NAME.search(key)) or _SECRET_VALUE.search(value):
                    if not _PLACEHOLDER.search(value):
                        secret_lines.append(number)
                        names.append(key)
            if not secret_lines:
                continue
            listed = bool(ignore and re.search(r"^\s*/?\.env(\*|\.\*|\.local)?\s*$|^\s*/?" + re.escape(name) + r"\s*$", ignore.text, re.M))
            notes = [
                ("The .gitignore file lists this file, yet the file is in the code we were given."
                 if listed else "The .gitignore file does not exclude this file.")
                if ignore else "There is no .gitignore file in the code we were given.",
                "Values are shortened in this report on purpose.",
            ]
            hits.append(Hit(
                rule="secrets-committed", file=path, line=secret_lines[0], end_line=secret_lines[-1],
                status=CONFIRMED,
                how=(f"The file {path} is part of the code we were given and holds {len(names)} secret "
                     f"value{'s' if len(names) != 1 else ''}: {', '.join(names)}."),
                highlight=secret_lines, masked=masked, notes=notes,
                params={"file": path, "count": len(names)},
            ))
    for path in sorted(ctx.sources):
        if re.search(r"\.(test|spec)\.|(^|/)__tests__/|(^|/)tests?/", path):
            continue
        src = ctx.sources[path]
        found = list(_HARDCODED.finditer(src.code))
        if not found:
            continue
        lines = sorted({src.line(m.start()) for m in found})
        masked = {}
        for m in found:
            number = src.line(m.start())
            masked[number] = src.lines[number - 1].replace(m.group(1), mask(m.group(1)))
        hits.append(Hit(
            rule="secrets-committed", file=path, line=lines[0], end_line=lines[-1], status=CONFIRMED,
            how=f"The file {path} contains {len(found)} secret value{'s' if len(found) != 1 else ''} written directly in the code.",
            highlight=lines, masked=masked, notes=["Values are shortened in this report on purpose."],
            params={"file": path, "count": len(found)},
        ))
    return hits
