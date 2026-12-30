"""Remediation deadline API: a deliberately small service for the pipeline to scan.

Given a finding's severity, discovery date and exposure, it returns the date by
which the finding should be fixed. The policy values are examples.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from flask import Flask, Response, abort, jsonify, request
from werkzeug.exceptions import HTTPException, MethodNotAllowed

POLICY_DAYS = {"critical": 7, "high": 30, "medium": 90, "low": 180}
REQUIRED_FIELDS = {"severity", "found_on", "internet_facing"}

SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": (
        "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}

INDEX_HTML = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Remediation deadline API</title></head>
<body>
<h1>Remediation deadline API</h1>
<ul>
<li><a href="/healthz">GET /healthz</a></li>
<li><a href="/v1/policy">GET /v1/policy</a></li>
<li>POST /v1/deadlines</li>
</ul>
</body>
</html>
"""

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 1024


def parse_finding(payload: object) -> tuple[str, date, bool]:
    """Validate a request body, aborting with 400 on anything unexpected.

    Messages name the field but never echo the submitted value.
    """
    if not isinstance(payload, dict) or payload.keys() != REQUIRED_FIELDS:
        abort(400, f"body must be an object with exactly: {', '.join(sorted(REQUIRED_FIELDS))}")

    severity = payload["severity"]
    if not isinstance(severity, str) or severity not in POLICY_DAYS:
        abort(400, f"severity must be one of: {', '.join(POLICY_DAYS)}")

    raw_date = payload["found_on"]
    try:
        found_on = date.fromisoformat(raw_date)
    except (TypeError, ValueError):
        abort(400, "found_on must be a date formatted as YYYY-MM-DD")
    # fromisoformat also accepts 20260131 and 2026-W05-6; only one spelling is allowed here.
    if found_on.isoformat() != raw_date:
        abort(400, "found_on must be a date formatted as YYYY-MM-DD")
    if found_on > datetime.now(UTC).date():
        abort(400, "found_on must not be in the future")

    internet_facing = payload["internet_facing"]
    if not isinstance(internet_facing, bool):
        abort(400, "internet_facing must be true or false")

    return severity, found_on, internet_facing


def allowed_days(severity: str, internet_facing: bool) -> int:
    """Return the days allowed for a fix; exposure to the internet halves them."""
    days = POLICY_DAYS[severity]
    return days // 2 if internet_facing else days


@app.get("/")
def index() -> Response:
    return Response(INDEX_HTML, mimetype="text/html")


@app.get("/healthz")
def healthz() -> Response:
    return jsonify(status="ok")


@app.get("/v1/policy")
def policy() -> Response:
    return jsonify(days_by_severity=POLICY_DAYS, internet_facing_divisor=2)


@app.post("/v1/deadlines")
def deadlines() -> Response:
    # A chunked body has no declared length, and Werkzeug would silently cut it at the limit.
    if request.content_length is None:
        abort(411)
    severity, found_on, internet_facing = parse_finding(request.get_json())
    days = allowed_days(severity, internet_facing)
    return jsonify(days_allowed=days, due_on=(found_on + timedelta(days=days)).isoformat())


@app.errorhandler(HTTPException)
def json_error(error: HTTPException) -> Response:
    """Return every error, including unhandled exceptions, as JSON without a traceback."""
    response = jsonify(error=error.name, detail=error.description)
    response.status_code = error.code or 500
    if isinstance(error, MethodNotAllowed):
        response.allow.update(error.valid_methods or ())  # A 405 must say what is allowed.
    return response


@app.after_request
def add_security_headers(response: Response) -> Response:
    response.headers.update(SECURITY_HEADERS)
    return response
