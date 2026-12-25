"""What every request over the network has in common here."""

from __future__ import annotations

import ipaddress
import urllib.request
from typing import Any


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the key along to wherever it points."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


opener = urllib.request.build_opener(_NoRedirects)


def is_nearby(host: str) -> bool:
    """On this machine or the local network, as far as the name can tell."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host or host.endswith(
            (".local", ".lan", ".home", ".internal", ".home.arpa")
        )
    # 100.64/10 is what Tailscale and the like hand out.
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or (address.version == 4 and address in ipaddress.ip_network("100.64.0.0/10"))
    )
