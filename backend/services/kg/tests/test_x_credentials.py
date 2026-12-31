"""Environment credentials activate X without exposing tokens in source config."""

import pytest

from infra.connectors.secrets import decrypt_value
from services.kg.reconcile import resolve_config


@pytest.mark.parametrize(
    "legacy,twitter,expected",
    [(None, "twitter-token", "twitter-token"),
     ("legacy-token", "twitter-token", "legacy-token"),
     ("  ", " twitter-token ", "twitter-token"),
     (None, None, None)],
)
def test_x_environment_credentials(monkeypatch, legacy, twitter, expected):
    for key, value in (("X_BEARER_TOKEN", legacy), ("TWITTER_BEARER_TOKEN", twitter)):
        monkeypatch.delenv(key, raising=False)
        if value is not None:
            monkeypatch.setenv(key, value)
    # Consumer credentials alone must not enable a bearer-authenticated source.
    monkeypatch.setenv("TWITTER_CONSUMER_KEY", "consumer-key")
    monkeypatch.setenv("TWITTER_CONSUMER_KEY_SECRET", "consumer-secret")
    config, secrets, runnable = resolve_config("x", {"usernames": ["configured_account"]})
    assert config == {"usernames": ["configured_account"]}
    assert runnable is (expected is not None)
    if expected is None:
        assert secrets == {}
    else:
        assert secrets["bearer_token"] != expected
        assert decrypt_value(secrets["bearer_token"]) == expected
