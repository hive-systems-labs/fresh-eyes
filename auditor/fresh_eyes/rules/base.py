"""Shared pieces for the static rules: the context a rule reads and the hit it yields."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .. import sqlmodel
from ..source import Source, is_code, is_route, resolve_import, url_of_route

CONFIRMED = "confirmed"
LIKELY = "likely"

_TENANT_WORD = r"(?:org_?id|orgId|organi[sz]ation_?[iI]d|tenant_?[iI]d|team_?[iI]d|workspace_?[iI]d)"

# Signs that a piece of code limits a query or a decision to the caller's organisation.
ORG_SCOPE = re.compile(
    r"""\.(?:eq|match|in|filter)\(\s*["'`]""" + _TENANT_WORD + r"""["'`]"""
    r"""|\.match\(\s*\{[^}]*""" + _TENANT_WORD +
    r"""|""" + _TENANT_WORD + r"""\s*[!=]==?"""
    r"""|[!=]==?\s*[\w.?!\[\]"']*""" + _TENANT_WORD + r"""\b"""
    r"""|\b(?:require|assert|ensure|check|verify)\w*(?:Org|Member|Tenant|Access)\w*\("""
)

SERVICE_KEY = re.compile(r"\b[A-Z0-9_]*SERVICE_ROLE[A-Z0-9_]*\b|\bservice_role\b")


@dataclass
class Hit:
    rule: str
    file: str
    line: int
    end_line: int
    status: str                      # confirmed: the line itself is the proof. likely: behaviour, needs a probe.
    how: str                         # one or two sentences: how we know
    highlight: list[int] = field(default_factory=list)
    params: dict = field(default_factory=dict)       # values for the catalogue text
    more_code: list[tuple] = field(default_factory=list)   # (file, first, last, highlight)
    notes: list[str] = field(default_factory=list)
    masked: dict = field(default_factory=dict)       # line number -> replacement text for the excerpt
    data: dict = field(default_factory=dict)         # facts other stages use (table, tool name)


class Context:
    """Everything a rule may read. Built once per run from the inventory."""

    def __init__(self, inventory):
        self.inventory = inventory
        self.paths = inventory.paths()
        self.files = {info.path: info for info in inventory.readable()}
        self.sources: dict[str, Source] = {
            path: Source(path, info.text) for path, info in self.files.items() if is_code(path)
        }
        self.sql = sqlmodel.load(
            [(path, info.text) for path, info in self.files.items() if path.endswith(".sql")]
        )
        self._imports: dict[str, list[tuple[str, int, list[str]]]] = {}

    # -- import graph -----------------------------------------------------
    def local_imports(self, path: str) -> list[tuple[str, int, list[str]]]:
        """(resolved path, line, names) for the local modules a file imports."""
        if path not in self._imports:
            resolved = []
            for spec, line, names in self.sources[path].imports():
                target = resolve_import(spec, path, self.paths)
                if target and target in self.sources:
                    resolved.append((target, line, names))
            self._imports[path] = resolved
        return self._imports[path]

    def reaches(self, start: str, wanted: set[str]) -> list[tuple[str, int]] | None:
        """Import chain from start to any module in wanted: [(file, import line), ...]."""
        seen = {start}
        queue = [(start, [])]
        while queue:
            current, chain = queue.pop(0)
            for target, line, _names in self.local_imports(current):
                step = chain + [(current, line)]
                if target in wanted:
                    return step + [(target, 0)]
                if target not in seen:
                    seen.add(target)
                    queue.append((target, step))
        return None

    def service_modules(self) -> set[str]:
        """Modules that read the Supabase service-role key."""
        return {
            path for path, src in self.sources.items()
            if re.search(r"process\.env\.\w*SERVICE_ROLE\w*|process\.env\[\s*[\"']\w*SERVICE_ROLE", src.code)
        }

    def admin_names(self, path: str) -> set[str]:
        """Names in a file that refer to a service-role (admin) client."""
        names: set[str] = set()
        modules = self.service_modules()
        for target, _line, imported in self.local_imports(path):
            if target in modules:
                names.update(imported)
        if path in modules:
            names.add("createClient")
        return names

    # -- route classification ---------------------------------------------
    def routes(self) -> list[Source]:
        return [self.sources[p] for p in sorted(self.sources) if is_route(p)]

    def cron_urls(self) -> set[str]:
        """Paths listed under "crons" in vercel.json, if the file is present."""
        info = self.files.get("vercel.json")
        if not info:
            return set()
        return set(re.findall(r'"path"\s*:\s*"([^"?]+)', info.text))

    def is_cron(self, src: Source) -> bool:
        url = url_of_route(src.path) or ""
        return url in self.cron_urls() or "/cron/" in url + "/"

    def is_webhook(self, src: Source) -> bool:
        """A handler that receives payment events from Stripe."""
        code = src.code
        if not re.search(r"export\s+(?:async\s+function|const)\s+POST\b", src.bare):
            return False
        if re.search(r"stripe-signature", code, re.I):
            return True
        if re.search(r"""["'`](?:checkout\.session|payment_intent|invoice|charge|customer\.subscription)\.[a-z_.]+["'`]""", code):
            return True
        return bool(re.search(r"\bconstructEvent(?:Async)?\(", code))


def handler_extents(src: Source) -> list[tuple[str, int, int]]:
    extents = src.handlers()
    return extents or [("*", 0, len(src.text))]
