"""Small helpers for reading TypeScript and JavaScript source as text.

This is not a parser. It blanks comments (and optionally string contents) while
keeping every character offset and line break in place, so a match found in the
blanked view points at the right line of the original file.
"""

from __future__ import annotations

import posixpath
import re

CODE_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
_RESOLVE_SUFFIXES = ("", ".ts", ".tsx", ".js", ".jsx", ".mjs", "/index.ts", "/index.tsx", "/index.js")


def is_code(path: str) -> bool:
    return path.endswith(CODE_EXTENSIONS) and not path.endswith(".d.ts")


def blank(text: str, strings: bool = False) -> str:
    """Return text with comments replaced by spaces. With strings=True the
    contents of string and template literals are blanked too (quotes stay)."""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            j = text.find("\n", i)
            j = n if j == -1 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif ch == "/" and nxt == "*":
            j = text.find("*/", i + 2)
            j = n if j == -1 else j + 2
            for k in range(i, j):
                if text[k] != "\n":
                    out[k] = " "
            i = j
        elif ch in "\"'`":
            j = i + 1
            while j < n and text[j] != ch:
                if text[j] == "\\":
                    j += 1
                elif text[j] == "\n" and ch != "`":
                    break
                j += 1
            if strings:
                for k in range(i + 1, min(j, n)):
                    if text[k] != "\n":
                        out[k] = " "
            i = min(j, n) + 1
        else:
            i += 1
    return "".join(out)


def line_of(text: str, offset: int) -> int:
    """1-based line number of a character offset."""
    return text.count("\n", 0, max(0, offset)) + 1


def match_close(bare: str, open_index: int) -> int:
    """Index of the bracket closing the one at open_index, in a view where
    strings and comments are blanked. Returns len(bare) - 1 if unbalanced."""
    pairs = {"(": ")", "{": "}", "[": "]"}
    opener = bare[open_index]
    closer = pairs[opener]
    depth = 0
    for i in range(open_index, len(bare)):
        if bare[i] == opener:
            depth += 1
        elif bare[i] == closer:
            depth -= 1
            if depth == 0:
                return i
    return len(bare) - 1


class Source:
    """One source file with its blanked views."""

    def __init__(self, path: str, text: str):
        self.path = path
        self.text = text
        self.lines = text.split("\n")
        self.code = blank(text)                 # comments blanked, strings kept
        self.bare = blank(text, strings=True)   # comments and string contents blanked

    def line(self, offset: int) -> int:
        return line_of(self.text, offset)

    def is_client(self) -> bool:
        """True when the first statement is the "use client" directive."""
        head = self.code.lstrip()
        return bool(re.match(r"""(["'])use client\1""", head))

    def imports(self) -> list[tuple[str, int, list[str]]]:
        """(specifier, line, imported local names) for each static import."""
        found = []
        pattern = re.compile(
            r"""^[ \t]*import\s+(?:type\s+)?(?P<names>[^'";]*?)\s*(?:from\s*)?(?P<q>["'])(?P<spec>[^"']+)(?P=q)""",
            re.M,
        )
        for m in pattern.finditer(self.code):
            if re.match(r"\s*import\s+type\b", m.group(0)):
                continue
            names = re.findall(r"[A-Za-z_$][\w$]*", re.sub(r"\b\w+\s+as\s+", "", m.group("names")))
            names = [name for name in names if name not in ("type", "from")]
            found.append((m.group("spec"), self.line(m.start("spec")), names))
        for m in re.finditer(r"""\b(?:require|import)\(\s*(["'])([^"']+)\1\s*\)""", self.code):
            found.append((m.group(2), self.line(m.start()), []))
        return found

    def handlers(self) -> list[tuple[str, int, int]]:
        """Exported HTTP handlers: (METHOD, start offset, end offset of the body)."""
        result = []
        pattern = re.compile(
            r"export\s+(?:async\s+)?function\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\b"
            r"|export\s+const\s+(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS)\s*(?::[^=]+)?="
        )
        for m in pattern.finditer(self.bare):
            method = m.group(1) or m.group(2)
            paren = self.bare.find("(", m.end())
            if paren == -1:
                continue
            close = match_close(self.bare, paren)
            brace = self.bare.find("{", close)
            if brace == -1:
                continue
            result.append((method, m.start(), match_close(self.bare, brace)))
        return result

    def enclosing_function(self, offset: int) -> tuple[int, int]:
        """Best-effort extent of the innermost braces block that starts a
        function around offset. Falls back to the whole file."""
        best = (0, len(self.text))
        pattern = re.compile(
            r"(?:\bfunction\b[^({]*\([^)]*\)[^{]*|=>\s*|\b[A-Za-z_$][\w$]*\s*\([^)]*\)\s*(?::[^={]+)?)\{"
        )
        for m in pattern.finditer(self.bare):
            start = m.start()
            end = match_close(self.bare, m.end() - 1)
            if start <= offset <= end and (end - start) < (best[1] - best[0]):
                best = (start, end)
        return best


def is_route(path: str) -> bool:
    """Next.js route handlers: app/**/route.ts or pages/api/**."""
    return bool(
        re.search(r"(^|/)app/(.+/)?route\.(ts|js|tsx|jsx|mjs)$", path)
        or re.search(r"(^|/)pages/api/.+\.(ts|js|tsx|jsx)$", path)
    )


def url_of_route(path: str) -> str | None:
    """URL path served by a route file, with route groups removed."""
    m = re.search(r"(?:^|/)app/(.*?)/?route\.\w+$", path)
    if m:
        parts = [p for p in m.group(1).split("/") if p and not (p.startswith("(") and p.endswith(")"))]
        return "/" + "/".join(parts)
    m = re.search(r"(?:^|/)pages(/api/.+)\.\w+$", path)
    if m:
        return m.group(1)
    return None


def resolve_import(spec: str, from_path: str, all_paths) -> str | None:
    """Resolve a local import to a file in the target, or None for packages."""
    paths = set(all_paths)
    candidates = []
    if spec.startswith("."):
        base = posixpath.normpath(posixpath.join(posixpath.dirname(from_path), spec))
        candidates.append(base)
    elif spec.startswith(("@/", "~/")):
        rest = spec[2:]
        candidates.extend([rest, "src/" + rest])
        # the alias may be relative to a nested project root
        parts = from_path.split("/")
        for depth in range(1, len(parts)):
            candidates.append("/".join(parts[:depth]) + "/" + rest)
    else:
        return None
    for base in candidates:
        for suffix in _RESOLVE_SUFFIXES:
            if base + suffix in paths:
                return base + suffix
    return None


def excerpt(lines: list[str], first: int, last: int, context: int = 2, limit: int = 16, width: int = 180):
    """Return (start_line, excerpt_lines) around lines first..last (1-based)."""
    first = max(1, first)
    last = max(first, min(last, len(lines)))
    start = max(1, first - context)
    end = min(len(lines), last + context)
    if end - start + 1 > limit:
        end = start + limit - 1
    chosen = []
    for text in lines[start - 1:end]:
        text = text.replace("\t", "  ")
        if len(text) > width:
            text = text[: width - 3] + "..."
        chosen.append(text)
    return start, chosen
