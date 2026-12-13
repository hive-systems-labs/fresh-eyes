"""Stand-in server for the invented Hodwick sample app.

It is not Supabase and not Next.js. It hand-implements the access rules of the
two variants of the sample app so that probes have something local to call.
"""

from .server import make_server, start_in_thread  # noqa: F401
