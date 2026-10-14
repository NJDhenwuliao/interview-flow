"""Validated OpenAI-compatible base URLs and DNS-pinned public HTTPS requests."""
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import httpx
from pydantic import AfterValidator
from typing import Annotated

from backend.core.errors import ApiError

_SEGMENT = re.compile(r"^[A-Za-z0-9_~.-]+$")
_HOST = re.compile(r"^[a-z0-9-]+(?:\.[a-z0-9-]+)+$")


def validate_base_url(value: str) -> str:
    if not isinstance(value, str) or len(value) > 512 or value != value.strip():
        raise ValueError("invalid base URL")
    try:
        url = urlsplit(value)
        host = url.hostname
        port = url.port
    except ValueError:
        raise ValueError("invalid base URL") from None
    if (url.scheme != "https" or not host or url.username or url.password
            or port not in (None, 443) or url.query or url.fragment or "\\" in value
            or any(ord(c) < 33 or ord(c) > 126 for c in value)):
        raise ValueError("public HTTPS base URL required")
    try:
        ascii_host = host.encode("idna").decode("ascii").lower()
        ipaddress.ip_address(ascii_host)
    except ValueError:
        pass
    else:
        raise ValueError("IP addresses are not accepted")
    if (not _HOST.fullmatch(ascii_host) or ascii_host.endswith(".local")
            or ascii_host.endswith(".localhost") or ascii_host.endswith(".internal")
            or ascii_host.endswith(".test") or ascii_host.endswith(".invalid")
            or any(len(part) > 63 or part.startswith("-") or part.endswith("-")
                   for part in ascii_host.split("."))):
        raise ValueError("public hostname required")
    path = url.path.rstrip("/")
    if path and (not path.startswith("/") or any(
            part in ("", ".", "..") or not _SEGMENT.fullmatch(part)
            for part in path[1:].split("/"))):
        raise ValueError("invalid base URL path")
    return f"https://{ascii_host}{path}"


BaseURL = Annotated[str, AfterValidator(validate_base_url)]


def endpoint(base_url: str, resource: str) -> str:
    return f"{validate_base_url(base_url)}/{resource}"


def pinned_request(url: str, transport=None) -> tuple[str, dict, dict]:
    """Resolve once per call; HTTPX connects to that IP with original Host and TLS SNI.

    Offline mock transports receive the original URL so no DNS or network is needed.
    """
    parsed = urlsplit(url)
    host = parsed.hostname
    if transport is not None:
        return url, {}, {}
    try:
        addresses = {ipaddress.ip_address(item[4][0]) for item in
                     socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)}
    except (OSError, ValueError):
        raise ApiError(422, "MODEL_ENDPOINT_UNSAFE", "模型地址无法解析为公共网络地址") from None
    if not addresses or any(not ip.is_global or getattr(ip, "ipv4_mapped", None) for ip in addresses):
        raise ApiError(422, "MODEL_ENDPOINT_UNSAFE", "模型地址解析到了非公网地址")
    ip = sorted(addresses, key=lambda item: (item.version, int(item)))[0]
    address = f"[{ip}]" if ip.version == 6 else str(ip)
    return f"https://{address}{parsed.path}", {"Host": host}, {"sni_hostname": host}
