"""Shared URL policy for untrusted fetch targets. Deployment config cannot widen it."""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit


class UnsafeURL(ValueError):
    pass


def validate_url(url: str, *, resolve: bool = True) -> str:
    try:
        parsed = urlsplit(url)
        host, port = parsed.hostname, parsed.port
    except ValueError as exc:
        raise UnsafeURL("malformed fetch URL") from exc
    if parsed.scheme not in ("http", "https") or not host or parsed.username or parsed.password:
        raise UnsafeURL("only http(s) targets without credentials are permitted")
    if port is not None and port not in (80, 443):
        raise UnsafeURL("fetch target uses a non-public service port")
    host = host.rstrip(".").lower()
    if host in ("localhost", "metadata.google.internal") or host.endswith((".localhost", ".local", ".internal")):
        raise UnsafeURL("local/metadata target denied")
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        if not resolve:
            return url
        try:
            addresses = [ipaddress.ip_address(a[4][0]) for a in socket.getaddrinfo(
                host, port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)]
        except OSError as exc:
            raise UnsafeURL("target address cannot be verified") from exc
    if not addresses or any(not a.is_global for a in addresses):
        raise UnsafeURL("private, reserved, loopback or metadata address denied")
    return url
