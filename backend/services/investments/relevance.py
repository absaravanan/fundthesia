"""Fund relevance helpers. Direction describes a finding, not predictive confidence."""


def finding_direction(paths, ticker):
    signs = {str(path.get("direction", "")).lower() for path in paths if path.get("ticker") == ticker}
    # "long"/"short" are stated read-throughs; relationship labels such as "supplier" or "investor" carry no sign.
    up = bool(signs & {"+", "up", "positive", "long"})
    down = bool(signs & {"-", "−", "down", "negative", "short"})
    if up and down:
        return "mixed"
    if up:
        return "up"
    if down:
        return "down"
    if signs & {"flat", "neutral", "0"}:
        return "neutral"
    return "unknown"
