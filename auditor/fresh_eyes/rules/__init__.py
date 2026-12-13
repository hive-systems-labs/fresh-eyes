"""Static rules. One function per rule; RULES fixes the order they run in."""

from __future__ import annotations

from . import assistant, money, rls, routes, secrets
from .base import CONFIRMED, LIKELY, Context, Hit

RULES = [
    ("rls-policy-always-true", rls.rls_policy_always_true),
    ("rls-not-enabled", rls.rls_not_enabled),
    ("rls-update-without-check", rls.rls_update_without_check),
    ("service-key-in-client", secrets.service_key_in_client),
    ("secrets-committed", secrets.secrets_committed),
    ("webhook-no-signature", routes.webhook_no_signature),
    ("webhook-not-idempotent", routes.webhook_not_idempotent),
    ("route-admin-client-no-org-check", routes.route_admin_client_no_org_check),
    ("role-from-request-body", routes.role_from_request_body),
    ("cron-no-secret", routes.cron_no_secret),
    ("unbounded-loop-no-timeout", routes.unbounded_loop_no_timeout),
    ("assistant-tool-not-scoped", assistant.assistant_tool_not_scoped),
    ("no-rate-limit", assistant.no_rate_limit),
    ("float-money", money.float_money),
    ("stack-trace-in-response", routes.stack_trace_in_response),
]

__all__ = ["RULES", "Context", "Hit", "CONFIRMED", "LIKELY", "run_rules"]


def run_rules(ctx: Context, log) -> list[Hit]:
    """Run every rule. A rule that fails is logged and skipped, never fatal."""
    hits: list[Hit] = []
    for rule_id, function in RULES:
        try:
            found = function(ctx)
        except Exception as exc:  # a rule must never stop the review
            log.add("rule", "error", rule=rule_id, error=f"{type(exc).__name__}: {exc}")
            continue
        found.sort(key=lambda h: (h.file, h.line))
        log.add("rule", "ran", rule=rule_id, hits=len(found))
        for hit in found:
            log.add("rule", "hit", rule=rule_id, file=hit.file, line=hit.line, status=hit.status)
        hits.extend(found)
    return hits
