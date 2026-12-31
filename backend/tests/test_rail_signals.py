"""Right-rail helpers: holdings direction from exposure paths, and why a source is stale."""
from api.intel.feed import stale_reason
from services.investments.relevance import finding_direction


def test_stated_read_throughs_have_a_direction_but_relationships_do_not():
    assert finding_direction([{"ticker": "NVDA", "direction": "short"}], "NVDA") == "down"
    assert finding_direction([{"ticker": "AVGO", "direction": "long"}], "AVGO") == "up"
    assert finding_direction([{"ticker": "NVDA", "direction": "supplier"}], "NVDA") == "unknown"


def test_stale_reason_names_the_fix():
    assert stale_reason("HTTP 403 for https://x.ai/news: <html>") == "site blocks automated access"
    assert stale_reason("stooq: API key missing or invalid?; yahoo: HTTP 429") == "needs an API key"
    assert stale_reason("HTTP 429 for https://api.gdeltproject.org/api/v2/doc/doc").startswith("rate limited")
    assert stale_reason(None) == "no successful sync yet"
