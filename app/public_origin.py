"""Normalize an operator-supplied HTTP origin to the browser's usual ASCII form."""
from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlsplit


# Keep the operator-facing preflight usable before installing dependencies.
# International domains can be specified using the registrar/browser's ASCII
# (xn--) hostname. Do not silently map Unicode with a different IDNA version.
_ERROR = ("Use one HTTP or HTTPS origin with an ASCII hostname (use the xn-- "
          "form for international domains), optional port and no path except /. "
          "Credentials, query strings and fragments are not accepted.")
_AUTHORITY = re.compile(r"(?:\[([0-9A-Fa-f:.]+)\]|([A-Za-z0-9._-]+))(?::([0-9]+))?\Z")
_LABEL = re.compile(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\Z")


def normalize(value: str) -> str:
    """Return an HTTP(S) origin; empty means the installation has no fixed origin."""
    if value == "":
        return ""
    if not isinstance(value, str) or any(ord(c) < 33 or ord(c) >= 127 for c in value) or any(c in value for c in ("\\", "?", "#", "%", "@")):
        raise ValueError(_ERROR)
    try:
        u = urlsplit(value)
        if u.scheme not in ("http", "https") or u.path not in ("", "/"):
            raise ValueError
        parts = _AUTHORITY.fullmatch(u.netloc)
        if not parts:
            raise ValueError
        ipv6, name, raw_port = parts.groups()
        if ipv6 is not None:
            address = ipaddress.IPv6Address(ipv6)
            # Python may use dotted decimal for IPv4-mapped IPv6. Browser
            # URL serialization instead writes the final two 16-bit pieces.
            if address.ipv4_mapped is not None:
                tail = int(address.ipv4_mapped)
                host = f"[::ffff:{tail >> 16:x}:{tail & 0xffff:x}]"
            else:
                host = "[" + address.compressed + "]"
        else:
            host = name.lower()
            name_part = host[:-1] if host.endswith(".") else host
            labels = name_part.split(".")
            if len(name_part) > 253 or not all(_LABEL.fullmatch(label) for label in labels):
                raise ValueError
            # Numeric-ended hostnames have browser-specific IPv4 parsing rules.
            # Accept only familiar explicit dotted decimal IPv4 to avoid aliases.
            if re.fullmatch(r"(?:[0-9]+|0x[0-9a-f]*)", labels[-1]):
                host = str(ipaddress.IPv4Address(name_part))
                if host != name_part or name_part != name.lower():
                    raise ValueError
        port = int(raw_port) if raw_port is not None else None
        if port is not None and not 1 <= port <= 65535:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError(_ERROR) from None
    default = 443 if u.scheme == "https" else 80
    return f"{u.scheme}://{host}" + (f":{port}" if port not in (None, default) else "")


def configured() -> str:
    return normalize(os.environ.get("FOLIORILL_PUBLIC_ORIGIN", ""))


def for_host(scheme: str, host: str) -> str:
    """Normalize the authority as seen by the application/proxy, never a URL path."""
    if not _AUTHORITY.fullmatch(host):
        raise ValueError(_ERROR)
    return normalize(f"{scheme}://{host}")
