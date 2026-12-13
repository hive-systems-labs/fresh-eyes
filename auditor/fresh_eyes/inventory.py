"""Stage 1: walk the target read-only and record every file."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

from .errors import AuditError

SKIP_DIRS = {
    ".git", "node_modules", ".next", ".vercel", ".turbo", "dist", "build", "out",
    "coverage", "__pycache__", ".venv", "venv",
}
MAX_TEXT_BYTES = 1_000_000
MAX_LINE_CHARS = 20_000


@dataclass
class FileInfo:
    path: str            # relative to the target, forward slashes
    size: int
    sha256: str
    text: str | None = None      # None when rules cannot read it
    lines: list[str] = field(default_factory=list)
    skip_reason: str | None = None


@dataclass
class Inventory:
    root: str
    files: list[FileInfo]
    tree_sha256: str
    total_lines: int
    unlisted: list = field(default_factory=list)   # (path, reason) for folders or files that could not be opened

    def get(self, path: str) -> FileInfo | None:
        for info in self.files:
            if info.path == path:
                return info
        return None

    def readable(self) -> list[FileInfo]:
        return [info for info in self.files if info.text is not None]

    def paths(self) -> list[str]:
        return [info.path for info in self.files]


def _decode(data: bytes) -> tuple[str | None, str | None]:
    if len(data) > MAX_TEXT_BYTES:
        return None, f"larger than {MAX_TEXT_BYTES} bytes"
    if b"\x00" in data:
        return None, "binary content"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "not UTF-8 text"
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if any(len(line) > MAX_LINE_CHARS for line in text.split("\n")):
        return None, f"a line is longer than {MAX_LINE_CHARS} characters (generated or minified)"
    return text, None


def take_inventory(root: str, log) -> Inventory:
    if not os.path.isdir(root):
        raise AuditError(f"target folder not found: {root}")
    files: list[FileInfo] = []
    unlisted: list = []
    found_any = False

    def cannot_list(exc):
        # os.walk skips a folder it cannot open without a word; we record it, so the report can say so.
        rel = os.path.relpath(getattr(exc, "filename", None) or root, root).replace(os.sep, "/")
        reason = f"{exc.strerror or type(exc).__name__}"
        unlisted.append((rel + "/", reason))
        log.add("inventory", "skip", path=rel + "/", reason=f"folder could not be opened: {reason}")

    for current, dirnames, filenames in os.walk(root, followlinks=False, onerror=cannot_list):
        rel_dir = os.path.relpath(current, root).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        kept = []
        for name in sorted(dirnames):
            full = os.path.join(current, name)
            if name in SKIP_DIRS:
                log.add("inventory", "skip", path=rel_dir + name + "/", reason="tooling or dependency folder")
            elif os.path.islink(full):
                log.add("inventory", "skip", path=rel_dir + name + "/", reason="symbolic link, not followed")
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            found_any = True
            rel = rel_dir + name
            full = os.path.join(current, name)
            if os.path.islink(full):
                log.add("inventory", "skip", path=rel, reason="symbolic link, not followed")
                continue
            try:
                # Hash in blocks and keep the bytes only while the file is small enough to read as text,
                # so a very large file costs time but not memory.
                hasher, kept_bytes, size = hashlib.sha256(), bytearray(), 0
                with open(full, "rb") as handle:
                    for block in iter(lambda: handle.read(1 << 20), b""):
                        hasher.update(block)
                        size += len(block)
                        if size <= MAX_TEXT_BYTES:
                            kept_bytes += block
                        else:
                            kept_bytes = None if kept_bytes is None else bytearray()
            except OSError as exc:
                log.add("inventory", "skip", path=rel, reason=f"unreadable: {exc.strerror or type(exc).__name__}")
                unlisted.append((rel, f"{exc.strerror or type(exc).__name__}"))
                continue
            digest = hasher.hexdigest()
            if size > MAX_TEXT_BYTES:
                text, reason = None, f"larger than {MAX_TEXT_BYTES} bytes"
            else:
                text, reason = _decode(bytes(kept_bytes))
            info = FileInfo(path=rel, size=size, sha256=digest, text=text, skip_reason=reason)
            if text is not None:
                info.lines = text.split("\n")
                if info.lines and info.lines[-1] == "":
                    info.lines.pop()
            files.append(info)
    files.sort(key=lambda info: info.path)
    if not files:
        if found_any:
            raise AuditError(f"no file in {root} could be read")
        raise AuditError(f"target folder is empty, nothing to review: {root}")
    tree = hashlib.sha256()
    total_lines = 0
    for info in files:
        tree.update(f"{info.path}\x00{info.sha256}\n".encode("utf-8"))
        total_lines += len(info.lines)
        log.add("inventory", "file", path=info.path, size=info.size, sha256=info.sha256, lines=len(info.lines))
        if info.skip_reason:
            log.add("inventory", "skip", path=info.path, reason=f"hashed but not read by the rules: {info.skip_reason}")
    inventory = Inventory(root=root, files=files, tree_sha256=tree.hexdigest(), total_lines=total_lines,
                          unlisted=sorted(unlisted))
    log.add("inventory", "done", files=len(files), lines=total_lines, tree_sha256=inventory.tree_sha256,
            not_read=sum(1 for info in files if info.text is None))
    return inventory
