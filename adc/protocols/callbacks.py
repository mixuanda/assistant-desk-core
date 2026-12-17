"""HTTPS delivery to an exact operator allowlist, with TLS and DNS pinning per request."""

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlsplit

import httpx

from ..config import callback_host


class CallbackError(Exception):
    """The category is safe for logs. Do not retain the endpoint or upstream response."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def parse_host(url, *, query=False):
    """Syntax only. Never connect without checking the operator allowlist in endpoint."""
    if not isinstance(url, str) or not re.fullmatch(r"[\x21-\x7e]{10,2048}", url):
        raise CallbackError("invalid_url")
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if (
            not url.startswith("https://")
            or parts.netloc not in (host, host + ":443")
            or not callback_host(host)
            or "\\" in url
            or "#" in url
            or ("?" in url and not query)
            or re.search(r"%(?![0-9a-fA-F]{2})", url)
            or httpx.URL(url).host != host
        ):
            raise CallbackError("invalid_url")
        return host
    except (ValueError, httpx.InvalidURL):
        raise CallbackError("invalid_url") from None


def endpoint(url, hosts, *, query=False):
    host = parse_host(url, query=query)
    if host not in hosts:
        raise CallbackError("invalid_url")
    return host


def public(address):
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        # Avoid tunnel or translation addresses with an embedded alternate destination.
        if ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96"):
            return False
    return ip.is_global and not (
        ip.is_multicast or ip.is_link_local or ip.is_reserved or ip.is_unspecified or ip.is_loopback
    )


async def resolve(host):
    answers = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = {answer[4][0] for answer in answers}
    if not addresses or not all(public(ip) for ip in addresses):
        raise CallbackError("invalid_address")
    return sorted(addresses, key=lambda ip: (":" in ip, ip))


async def post(url, hosts, body, headers, *, query=False, verify=False, guard=None):
    """Use the validated IP as the transport address and the DNS name for Host and TLS."""
    host = endpoint(url, hosts, query=query)
    try:
        async with asyncio.timeout(10):
            addresses = await resolve(host)
            async with httpx.AsyncClient(
                timeout=6, follow_redirects=False, trust_env=False, http2=False
            ) as client:
                # A connection failure can be retried before sending any application bytes.
                for ip in addresses[:3]:
                    pinned = httpx.URL(url).copy_with(host=ip)
                    if guard and not guard():
                        raise CallbackError("inactive")
                    try:
                        async with client.stream(
                            "POST",
                            pinned,
                            content=body,
                            headers={**headers, "Host": host, "Accept-Encoding": "identity"},
                            extensions={"sni_hostname": host},
                        ) as response:
                            output = bytearray()
                            if verify and response.is_success:
                                async for part in response.aiter_raw():
                                    if len(output) + len(part) > 4096:
                                        raise CallbackError("challenge_failed")
                                    output.extend(part)
                            return response.status_code, bytes(output)
                    except httpx.ConnectError:
                        continue
                raise CallbackError("connection_failed")
    except (httpx.TimeoutException, TimeoutError):
        raise CallbackError("timeout") from None
    except (OSError, httpx.HTTPError, ValueError):
        raise CallbackError("connection_failed") from None
