"""One exception type for problems the user can fix (bad path, bad JSON)."""


class AuditError(Exception):
    """A clear, user-facing error. The CLI prints the message and exits with 2."""
