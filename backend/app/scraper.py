import ipaddress
import math
import re
import socket
from datetime import datetime, timezone
from html import escape
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode

import httpx
import nh3
import trafilatura
from lxml import html

LIMIT = 5_000_000
ALLOWED = set(
    "p h1 h2 h3 h4 blockquote ul ol li pre code em strong a img figure figcaption br hr".split()
)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15"


def canonical(url):
    u = urlsplit(url.strip())
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or "\\" in u.netloc
    ):
        raise ValueError("Use an HTTP or HTTPS URL without credentials")
    host = u.hostname.encode("idna").decode()
    if ":" in host:
        host = f"[{host}]"
    if u.port and u.port != {"https": 443, "http": 80}[u.scheme]:
        host += f":{u.port}"
    query = urlencode(
        [
            (k, v)
            for k, v in parse_qsl(u.query, keep_blank_values=True)
            if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")
        ]
    )
    return urlunsplit((u.scheme, host, u.path.rstrip("/") or "/", query, ""))


def public_address(host, port):
    try:
        answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError("Could not resolve article host") from None
    ips = [ipaddress.ip_address(a[4][0]) for a in answers]
    if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
        raise ValueError("Only public article addresses are supported")
    return str(next((ip for ip in ips if ip.version == 4), ips[0]))


def download(url):
    # Pin each validated address, including redirects, while retaining TLS hostname checks.
    for _ in range(6):
        canonical(url)
        target = httpx.URL(url)
        host = target.raw_host.decode()
        ip = public_address(host, target.port or (443 if target.scheme == "https" else 80))
        try:
            with (
                httpx.Client(timeout=12, trust_env=False) as client,
                client.stream(
                    "GET",
                    target.copy_with(host=ip),
                    headers={
                        "User-Agent": UA,
                        "Host": target.netloc.decode(),
                        "Accept": "text/html,application/xhtml+xml",
                    },
                    extensions={"sni_hostname": host},
                ) as r,
            ):
                if r.is_redirect and "location" in r.headers:
                    url = urljoin(url, r.headers["location"])
                    continue
                r.raise_for_status()
                data = bytearray()
                for chunk in r.iter_bytes(chunk_size=65536):
                    if len(data) + len(chunk) > LIMIT:
                        raise ValueError("Article exceeds 5 MB")
                    data.extend(chunk)
                return bytes(data), url
        except httpx.HTTPError as exc:
            raise ValueError("Could not fetch article: " + type(exc).__name__) from None
    raise ValueError("Too many redirects")


