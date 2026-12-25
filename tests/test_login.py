"""Tests for the vendored pyBYD login request."""

from __future__ import annotations

import json

from pybyd._api.login import build_login_request
from pybyd._crypto.aes import aes_decrypt_utf8
from pybyd._crypto.hashing import compute_checkcode, md5_hex, pwd_login_key, sha1_mixed
from pybyd._crypto.signing import build_sign_string
from pybyd.config import BydConfig


def test_login_omits_app_name() -> None:
    """BYD answers code=1033 when the login carries ``appName`` (since 24 Dec 2026)."""
    config = BydConfig(username="user@example.com", password="pw")
    request = build_login_request(config, 0)
    assert "appName" not in request

    # The signature has to cover exactly the fields that are sent.
    inner = json.loads(aes_decrypt_utf8(request["encryData"], pwd_login_key("pw")))
    assert "appName" not in inner
    outer_keys = ("countryCode", "functionType", "identifier", "identifierType", "language", "reqTimestamp")
    signed = {**inner, **{key: request[key] for key in outer_keys}}
    assert request["sign"] == sha1_mixed(build_sign_string(signed, md5_hex("pw")))
    unchecked = {key: value for key, value in request.items() if key != "checkcode"}
    assert request["checkcode"] == compute_checkcode(unchecked)
