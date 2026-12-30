"""Behaviour of the API: arithmetic, input validation, headers and error handling."""

from datetime import UTC, datetime, timedelta

import pytest

import app as service

VALID = {"severity": "high", "found_on": "2026-01-10", "internet_facing": False}


@pytest.fixture
def client():
    return service.app.test_client()


def test_health_and_policy(client):
    assert client.get("/healthz").get_json() == {"status": "ok"}
    assert client.get("/v1/policy").get_json()["days_by_severity"]["critical"] == 7


@pytest.mark.parametrize(
    ("severity", "internet_facing", "days", "due_on"),
    [
        ("critical", False, 7, "2026-01-17"),
        ("critical", True, 3, "2026-01-13"),
        ("high", False, 30, "2026-02-09"),
        ("medium", True, 45, "2026-02-24"),
        ("low", False, 180, "2026-07-09"),
    ],
)
def test_deadline(client, severity, internet_facing, days, due_on):
    body = VALID | {"severity": severity, "internet_facing": internet_facing}
    response = client.post("/v1/deadlines", json=body)
    assert response.status_code == 200
    assert response.get_json() == {"days_allowed": days, "due_on": due_on}


def test_today_is_accepted_and_tomorrow_is_not(client):
    today = datetime.now(UTC).date()
    for day, status in ((today, 200), (today + timedelta(days=1), 400)):
        body = VALID | {"found_on": day.isoformat()}
        assert client.post("/v1/deadlines", json=body).status_code == status


@pytest.mark.parametrize(
    "body",
    [
        [],
        {},
        {"severity": "high", "found_on": "2026-01-10"},
        VALID | {"extra": 1},
        VALID | {"severity": "HIGH"},
        VALID | {"severity": ["high"]},
        VALID | {"found_on": 20260110},
        VALID | {"found_on": "20260110"},
        VALID | {"found_on": "2026-02-30"},
        VALID | {"found_on": "9999-12-31"},
        VALID | {"internet_facing": "false"},
        VALID | {"internet_facing": 1},
    ],
)
def test_invalid_input_is_rejected(client, body):
    response = client.post("/v1/deadlines", json=body)
    assert response.status_code == 400
    assert response.get_json()["error"] == "Bad Request"


def test_rejected_value_is_not_echoed(client):
    body = VALID | {"severity": "<script>alert(1)</script>"}
    assert b"script" not in client.post("/v1/deadlines", json=body).data


@pytest.mark.parametrize("raw", [b"null", b"{", b"\xff\xfe", b"[" * 1024])
def test_malformed_json_is_a_client_error(client, raw):
    response = client.post("/v1/deadlines", data=raw, content_type="application/json")
    assert response.status_code == 400


def test_content_type_and_size_are_enforced(client):
    plain = client.post("/v1/deadlines", data="{}", content_type="text/plain")
    assert plain.status_code == 415
    large = client.post("/v1/deadlines", data=b" " * 1025, content_type="application/json")
    assert large.status_code == 413


def test_body_without_declared_length_is_rejected(client):
    chunked = {"Transfer-Encoding": "chunked"}
    assert client.post("/v1/deadlines", json=VALID, headers=chunked).status_code == 411


@pytest.mark.parametrize("path", ["/", "/healthz", "/missing"])
def test_security_headers_are_on_every_response(client, path):
    headers = client.get(path).headers
    for name, value in service.SECURITY_HEADERS.items():
        assert headers[name] == value


def test_wrong_method_says_what_is_allowed(client):
    response = client.get("/v1/deadlines")
    assert response.status_code == 405
    assert "POST" in response.headers["Allow"]
    assert response.get_json()["error"] == "Method Not Allowed"


def test_unhandled_exception_returns_generic_json(client, monkeypatch):
    def boom(*_args):
        raise RuntimeError("internal detail")

    monkeypatch.setattr(service, "allowed_days", boom)
    response = client.post("/v1/deadlines", json=VALID)
    assert response.status_code == 500
    assert b"internal detail" not in response.data
    assert response.headers["X-Content-Type-Options"] == "nosniff"
