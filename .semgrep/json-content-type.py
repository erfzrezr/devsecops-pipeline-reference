"""Test cases for json-content-type.yml, run in CI with `semgrep --test`. Never imported."""

import json

from flask import request


def forced():
    # ruleid: flask-json-skips-content-type
    return request.get_json(force=True)


def forced_and_silent():
    # ruleid: flask-json-skips-content-type
    return request.get_json(silent=True, force=True)


def raw_attribute():
    # ruleid: flask-json-skips-content-type
    return json.loads(request.data)


def raw_through_variable():
    body = request.get_data(as_text=True)
    # todoruleid: flask-json-skips-content-type
    return json.loads(body)


def raw_method():
    # ruleid: flask-json-skips-content-type
    return json.loads(request.get_data(as_text=True))


def checked():
    # ok: flask-json-skips-content-type
    return request.get_json()


def explicit_default():
    # ok: flask-json-skips-content-type
    return request.get_json(force=False)


def unrelated(text):
    # ok: flask-json-skips-content-type
    return json.loads(text)
