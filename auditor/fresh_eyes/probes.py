"""Stage 3: probe a running copy of the app against the app owner's access statement.

Implements the vocabulary documented at the top of docs/planted-flaws.md:
role-by-resource rules read with `allow_when`, and scenarios made of steps and
checks. The reset request is sent before every probe.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import time
import urllib.parse

from .errors import AuditError

TIMEOUT_SECONDS = 5
# After this many requests in a row fail to connect, the server is taken to be gone
# and the remaining probes are recorded as not run instead of waiting on each one.
MAX_CONSECUTIVE_FAILURES = 3
CANARY_PATH = "/__fresh-eyes-no-such-path__"
ROLES_EXPECT = ("allow", "deny")


class Inconclusive(Exception):
    """A response that cannot count as evidence: a server error or a body that is not JSON."""


def load_access(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise AuditError(f"cannot read the access file {path}: {exc.strerror or exc}") from exc
    except ValueError as exc:
        raise AuditError(f"the access file {path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("roles"), list) or not isinstance(data.get("rules"), list):
        raise AuditError(f"the access file {path} needs a \"roles\" list and a \"rules\" list")
    roles = data["roles"]
    if not roles or not all(isinstance(r, str) and r for r in roles):
        raise AuditError(f"the access file {path}: \"roles\" must be a list of names")
    auth = data.setdefault("auth", {})
    if not isinstance(auth, dict) or not all(isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, str) for k, x in v.items())
                                             for v in auth.values()):
        raise AuditError(f"the access file {path}: \"auth\" must map each role to an object of header names and values")
    if data.get("reset") is not None and not isinstance(data.get("reset"), dict):
        raise AuditError(f"the access file {path}: \"reset\" must be a request object")
    seen_ids = set()
    for rule in data["rules"]:
        if not isinstance(rule, dict) or not isinstance(rule.get("request"), dict) or not isinstance(rule.get("expect"), dict):
            raise AuditError(f"the access file {path} has a rule without \"request\" or \"expect\"")
        rid = rule.get("id")
        if not isinstance(rid, str) or not rid or rid in seen_ids:
            raise AuditError(f"the access file {path}: every rule needs its own id (problem at {rid!r})")
        seen_ids.add(rid)
        if rule.get("allow_when") not in ("rows>0", "status_2xx"):
            raise AuditError(f"rule {rid}: unknown allow_when {rule.get('allow_when')!r}")
        for role in roles:
            if rule["expect"].get(role) not in ROLES_EXPECT:
                raise AuditError(f"rule {rid}: expect for {role} must be \"allow\" or \"deny\", "
                                 f"got {rule['expect'].get(role)!r}")
        _check_request(rule["request"], f"rule {rid}")
    scenarios = data.setdefault("scenarios", [])
    if not isinstance(scenarios, list):
        raise AuditError(f"the access file {path}: \"scenarios\" must be a list")
    for scenario in scenarios:
        sid = scenario.get("id") if isinstance(scenario, dict) else None
        if not isinstance(sid, str) or not sid or sid in seen_ids:
            raise AuditError(f"the access file {path}: every scenario needs its own id (problem at {sid!r})")
        seen_ids.add(sid)
        steps, checks = scenario.get("steps"), scenario.get("assert")
        if not isinstance(steps, list) or not steps or not isinstance(checks, list) or not checks:
            raise AuditError(f"scenario {sid}: needs a list of steps and a list of checks (\"assert\")")
        step_ids = set()
        for step in steps:
            if not isinstance(step, dict) or not isinstance(step.get("id"), str) or not isinstance(step.get("request"), dict):
                raise AuditError(f"scenario {sid}: every step needs an id and a request")
            if step.get("as") not in roles:
                raise AuditError(f"scenario {sid}, step {step['id']}: \"as\" must be one of the roles")
            _check_request(step["request"], f"scenario {sid}, step {step['id']}")
            step_ids.add(step["id"])
        for item in checks:
            if (not isinstance(item, dict) or item.get("step") not in step_ids or item.get("op") not in ("eq", "ne")
                    or not isinstance(item.get("field"), str)):
                raise AuditError(f"scenario {sid}: every check needs a known step, a field, and op \"eq\" or \"ne\"")
    return data


def _check_request(request: dict, where: str) -> None:
    headers = request.get("headers")
    if headers is not None and not (isinstance(headers, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items())):
        raise AuditError(f"{where}: request headers must be an object of strings")
    if not isinstance(request.get("path", "/"), str) or not str(request.get("path", "/")).startswith("/"):
        raise AuditError(f"{where}: request path must start with /")


class Response:
    def __init__(self, status: int, body: bytes):
        self.status = status
        self.body = body
        self.sha256 = hashlib.sha256(body).hexdigest()
        try:
            self.json = json.loads(body.decode("utf-8"))
            self.is_json = True
        except (ValueError, UnicodeDecodeError):
            self.json = None
            self.is_json = False

    @property
    def rows(self):
        return len(self.json) if self.is_json and isinstance(self.json, list) else None


class Client:
    def __init__(self, base_url: str):
        try:
            parsed = urllib.parse.urlsplit(base_url)
            parsed.port  # raises ValueError for a port that is not a number or out of range
        except ValueError:
            parsed = None
        if parsed is None or parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise AuditError(f"--base-url must look like http://127.0.0.1:8787, got {base_url!r}")
        self.parsed = parsed
        self.prefix = parsed.path.rstrip("/")

    def send(self, request: dict, headers: dict, sign: dict | None = None) -> Response:
        method = str(request.get("method", "GET")).upper()
        path = self.prefix + str(request.get("path", "/"))
        all_headers = dict(headers)
        all_headers.update(request.get("headers") or {})
        body = None
        if "body" in request:
            body = json.dumps(request["body"], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            all_headers["Content-Type"] = "application/json"
        if sign:
            # The timestamp uses the real clock; it never reaches the log or the report.
            ts = int(time.time()) + int(sign.get("offset_seconds", 0))
            digest = hmac.new(str(sign.get("secret", "")).encode("utf-8"),
                              f"{ts}.".encode("utf-8") + (body or b""), hashlib.sha256).hexdigest()
            all_headers["Stripe-Signature"] = f"t={ts},v1={digest}"
        cls = http.client.HTTPSConnection if self.parsed.scheme == "https" else http.client.HTTPConnection
        conn = cls(self.parsed.hostname, self.parsed.port, timeout=TIMEOUT_SECONDS)
        try:
            conn.request(method, path, body=body, headers=all_headers)
            reply = conn.getresponse()
            return Response(reply.status, reply.read())
        finally:
            conn.close()


def usable(response: Response) -> None:
    """Only a JSON answer below 500 counts as the app's answer. Anything else says nothing about access."""
    if response.status >= 500:
        raise Inconclusive(f"status {response.status}")
    if response.body.strip() and not response.is_json:
        raise Inconclusive(f"status {response.status} with a body that is not JSON")


def observed(allow_when: str, response: Response) -> str:
    ok_status = 200 <= response.status <= 299
    if allow_when == "rows>0":
        return "allow" if ok_status and (response.rows or 0) > 0 else "deny"
    return "allow" if ok_status else "deny"


def resolve_field(field: str, response: Response):
    """Return (found, value) for a check field: status, rows or json.<path>."""
    if field == "status":
        return True, response.status
    if field == "rows":
        return (response.rows is not None), response.rows
    if field.startswith("json.") and response.is_json:
        value = response.json
        for part in field[5:].split("."):
            if isinstance(value, list) and part.isdigit() and int(part) < len(value):
                value = value[int(part)]
            elif isinstance(value, dict) and part in value:
                value = value[part]
            else:
                return False, None
        return True, value
    return False, None


def check(assertion: dict, responses: dict) -> bool:
    """True or False for a check that could be read; Inconclusive when the field is not in the response."""
    response = responses.get(assertion.get("step"))
    if response is None:
        raise Inconclusive(f"no response for step {assertion.get('step')}")
    found, value = resolve_field(str(assertion.get("field", "")), response)
    if not found:
        raise Inconclusive(f"{assertion.get('field')} is not in the response to step {assertion.get('step')}")
    same = value == assertion.get("value") and type(value) is type(assertion.get("value"))
    if assertion.get("op") == "eq":
        return same
    if assertion.get("op") == "ne":
        return not same
    return False


def describe(rule: dict, response: Response, seen: str, expected: str) -> str:
    """Plain result text for one rule probe."""
    rows = response.rows
    if rule.get("allow_when") == "rows>0" and rows is not None and 200 <= response.status <= 299:
        got = f"{rows} row{'s' if rows != 1 else ''} returned"
    else:
        got = f"status {response.status}"
    want = "expected none" if expected == "deny" and got.endswith("returned") else (
        "expected a refusal" if expected == "deny" else "expected to be allowed")
    if seen == expected:
        return got + (", as expected")
    return f"{got}, {want}"


def planned(access: dict) -> int:
    return len(access["rules"]) * len(access["roles"]) + len(access["scenarios"])


def not_run_matrix(access: dict) -> dict:
    rows = []
    for rule in access["rules"]:
        rows.append({
            "id": rule.get("id"), "resource": rule.get("resource"), "action": rule.get("action"),
            "cells": [{"role": role, "expected": rule["expect"].get(role), "observed": "not_run", "ok": None,
                       "probe_id": f"{rule.get('id')}:{role}"} for role in access["roles"]],
        })
    scenarios = [{"id": s.get("id"), "title": s.get("title"), "expected": s.get("expected"),
                  "observed": "not_run", "ok": None} for s in access["scenarios"]]
    return {"roles": list(access["roles"]), "rows": rows, "scenarios": scenarios}


class ProbeResult:
    def __init__(self):
        self.ran = False
        self.reason = ""               # why probes did not run
        self.total = 0
        self.contradictions: list[dict] = []   # {probe_id, confirms, evidence, ...}
        self.matrix: dict | None = None
        self.passed_by_key: dict[str, list[str]] = {}   # confirms key -> probe ids that passed
        self.errors = 0
        self.problems: list[str] = []          # one line per probe that could not be completed
        self.stopped_early = False


def run_probes(access: dict, base_url: str, log) -> ProbeResult:
    result = ProbeResult()
    client = Client(base_url)
    reset = access.get("reset")
    auth = access.get("auth") or {}

    def do_reset():
        if isinstance(reset, dict):
            answer = client.send(reset, {})
            if not 200 <= answer.status <= 299:
                raise Inconclusive(f"the reset request answered status {answer.status}")

    try:
        do_reset()
        if not isinstance(reset, dict):
            first = client.send({"method": "GET", "path": "/"}, {})
            if first.status >= 500:
                raise Inconclusive(f"the first request answered status {first.status}")
        # A server that says yes to everything would contradict every "deny" in the statement. Ask for a
        # path no app has: the app answers 4xx, a catch-all answers 2xx and cannot count as evidence.
        canary = client.send({"method": "GET", "path": CANARY_PATH}, {})
        log.add("probe", "server_check", path=CANARY_PATH, status=canary.status)
        if not 400 <= canary.status <= 499:
            raise Inconclusive(f"it answered status {canary.status} to {CANARY_PATH}, a path the app does not have")
    except (OSError, http.client.HTTPException) as exc:
        result.reason = f"the server at {base_url} could not be reached ({type(exc).__name__})"
        result.matrix = not_run_matrix(access)
        log.add("probe", "not_run", base_url=base_url, reason=result.reason, planned=planned(access))
        return result
    except Inconclusive as exc:
        result.reason = (f"the server at {base_url} did not answer like the app ({exc}), so it may be another "
                         "program on that address")
        result.matrix = not_run_matrix(access)
        log.add("probe", "not_run", base_url=base_url, reason=result.reason, planned=planned(access))
        return result

    failures_in_a_row = 0

    def failed(probe_id, exc):
        nonlocal failures_in_a_row
        result.errors += 1
        connection = isinstance(exc, (OSError, http.client.HTTPException))
        failures_in_a_row = failures_in_a_row + 1 if connection else 0
        detail = type(exc).__name__ if connection else str(exc)
        result.problems.append(f"{probe_id}: {detail}")
        log.add("probe", "error", probe=probe_id, error=detail)
        if failures_in_a_row >= MAX_CONSECUTIVE_FAILURES and not result.stopped_early:
            result.stopped_early = True
            log.add("probe", "stopped", reason=f"{MAX_CONSECUTIVE_FAILURES} requests in a row could not connect")

    result.ran = True
    log.add("probe", "start", base_url=base_url, planned=planned(access))
    rows = []
    for rule in access["rules"]:
        cells = []
        for role in access["roles"]:
            probe_id = f"{rule.get('id')}:{role}"
            expected = rule["expect"].get(role)
            request = rule["request"]
            if result.stopped_early:
                result.errors += 1
                cells.append({"role": role, "expected": expected, "observed": "not_run", "ok": None, "probe_id": probe_id})
                continue
            try:
                do_reset()
                response = client.send(request, auth.get(role) or {})
                usable(response)
            except (OSError, http.client.HTTPException, Inconclusive) as exc:
                failed(probe_id, exc)
                cells.append({"role": role, "expected": expected, "observed": "not_run", "ok": None, "probe_id": probe_id})
                continue
            failures_in_a_row = 0
            seen = observed(rule["allow_when"], response)
            ok = seen == expected
            text = describe(rule, response, seen, expected)
            seq = log.add("probe", "request", probe=probe_id, role=role, method=str(request.get("method", "GET")).upper(),
                          path=request.get("path"), status=response.status, rows=response.rows,
                          body_sha256=response.sha256, expected=expected, observed=seen, ok=ok)
            result.total += 1
            cells.append({"role": role, "expected": expected, "observed": seen, "ok": ok, "probe_id": probe_id})
            confirms = rule.get("confirms")
            if ok:
                if confirms:
                    result.passed_by_key.setdefault(confirms, []).append(probe_id)
            else:
                result.contradictions.append({
                    "probe_id": probe_id, "confirms": confirms, "kind": "rule", "rule_id": rule.get("id"),
                    "role": role, "resource": rule.get("resource"), "action": rule.get("action"),
                    "expected": expected, "observed": seen, "rows": response.rows,
                    "evidence": {"kind": "probe", "probe_id": probe_id, "as": role,
                                 "method": str(request.get("method", "GET")).upper(), "path": request.get("path"),
                                 "status": response.status, "result": text, "log_seq": seq},
                })
        rows.append({"id": rule.get("id"), "resource": rule.get("resource"), "action": rule.get("action"), "cells": cells})

    scenarios = []
    for scenario in access["scenarios"]:
        sid = scenario.get("id")
        responses: dict[str, Response] = {}
        steps = {}
        seqs = {}
        failed_step = None
        if result.stopped_early:
            result.errors += 1
            scenarios.append({"id": sid, "title": scenario.get("title"), "expected": scenario.get("expected"),
                              "observed": "not_run", "ok": None})
            continue
        checks = []
        try:
            do_reset()
            for step in scenario.get("steps", []):
                request = step["request"]
                response = client.send(request, auth.get(step.get("as")) or {}, step.get("sign"))
                usable(response)
                responses[step.get("id")] = response
                steps[step.get("id")] = step
                seqs[step.get("id")] = log.add(
                    "probe", "step", probe=sid, step=step.get("id"), role=step.get("as"),
                    method=str(request.get("method", "GET")).upper(), path=request.get("path"),
                    signed=bool(step.get("sign")), status=response.status, rows=response.rows,
                    body_sha256=response.sha256)
            for assertion in scenario.get("assert", []):
                held = check(assertion, responses)
                checks.append(held)
                if not held and failed_step is None:
                    failed_step = assertion.get("step")
        except (OSError, http.client.HTTPException, KeyError, TypeError, Inconclusive) as exc:
            failed(sid, exc)
            scenarios.append({"id": sid, "title": scenario.get("title"), "expected": scenario.get("expected"),
                              "observed": "not_run", "ok": None})
            continue
        failures_in_a_row = 0
        ok = all(checks)
        seen_text = scenario.get("observed_if_ok") if ok else scenario.get("observed_if_violated")
        seq = log.add("probe", "scenario", probe=sid, ok=ok, checks=checks, expected=scenario.get("expected"), observed=seen_text)
        result.total += 1
        scenarios.append({"id": sid, "title": scenario.get("title"), "expected": scenario.get("expected"),
                          "observed": seen_text, "ok": ok})
        confirms = scenario.get("confirms")
        if ok:
            if confirms:
                result.passed_by_key.setdefault(confirms, []).append(sid)
        else:
            step = steps.get(failed_step) or (scenario.get("steps") or [{}])[0]
            response = responses.get(step.get("id"))
            request = step.get("request", {})
            result.contradictions.append({
                "probe_id": sid, "confirms": confirms, "kind": "scenario", "title": scenario.get("title"),
                "expected": scenario.get("expected"), "observed": seen_text,
                "evidence": {"kind": "probe", "probe_id": sid, "as": step.get("as"),
                             "method": str(request.get("method", "GET")).upper(), "path": request.get("path"),
                             "status": response.status if response else None,
                             "result": f"{seen_text}; expected: {scenario.get('expected')}",
                             "log_seq": seqs.get(step.get("id"), seq)},
            })
    result.matrix = {"roles": list(access["roles"]), "rows": rows, "scenarios": scenarios}
    log.add("probe", "done", total=result.total, contradictions=len(result.contradictions), errors=result.errors)
    return result
