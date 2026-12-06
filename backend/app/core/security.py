"""URL clean-up and safety checks: unwrap encoded links, allow-list domains, block internal addresses, follow short links safely."""
import base64
import ipaddress
import re
import socket
import urllib.error
import urllib.request
from urllib.parse import unquote, urlparse

from .config import settings


class UrlError(ValueError):
    """User-facing problem with a submitted link."""


_B64 = re.compile(r"^[A-Za-z0-9+/_-]{16,}={0,2}$")


def unwrap_url(raw: str) -> str:
    """Turn whatever the user pasted into a plain http(s) URL.
    Handles: surrounding junk/whitespace, percent-encoded links, base64 links, missing scheme."""
    s = (raw or "").strip().strip("<>\"'")
    if not s:
        raise UrlError("Empty link.")
    if "://" not in s and _B64.match(s):
        try:
            pad = s + "=" * (-len(s) % 4)
            dec = base64.urlsafe_b64decode(pad).decode("utf-8")
            if "." in dec and " " not in dec:
                s = dec
        except Exception:
            pass
    if re.match(r"^https?%3A", s, re.I) or "%2F" in s[:40].upper():
        s = unquote(s)
    if "://" not in s:
        head = s.split("/", 1)[0]
        if ":" in head and not re.match(r"^[\w.-]+:\d+$", head):
            raise UrlError("That does not look like a web link.")   # e.g. javascript:, mailto:, data:
        s = "https://" + s
    p = urlparse(s)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise UrlError("That does not look like a web link.")
    return s


def host_allowed(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in settings.allowed_domains)


def assert_public_host(host: str) -> None:
    """Refuse hosts that resolve to private / loopback / link-local addresses (SSRF guard)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        raise UrlError("Could not look up that website.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise UrlError("That address is not allowed.")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # noqa: D401
        return None


def expand_short_url(url: str, max_hops: int = 5, timeout: float = 8.0) -> str:
    """Follow redirect-only hosts hop by hop, re-checking every hop against the allow-list and public-IP rule."""
    opener = urllib.request.build_opener(_NoRedirect)
    cur = url
    for _ in range(max_hops):
        host = urlparse(cur).hostname or ""
        if host not in settings.short_hosts:
            return cur
        assert_public_host(host)
        req = urllib.request.Request(cur, method="GET", headers={"User-Agent": "Mozilla/5.0"})
        try:
            opener.open(req, timeout=timeout)
            return cur  # no redirect: nothing to expand
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
            if e.code in (301, 302, 303, 307, 308) and loc:
                nxt = urlparse(loc)
                cur = loc if nxt.scheme else urllib.request.urljoin(cur, loc)
                h = urlparse(cur).hostname or ""
                if not host_allowed(h):
                    raise UrlError("That link redirects to an unsupported website.")
                continue
            return cur
        except (urllib.error.URLError, TimeoutError):
            raise UrlError("Could not open that short link.")
    raise UrlError("Too many redirects.")


def normalize_url(raw: str, expand: bool = True) -> str:
    """Full pipeline used by the API: unwrap -> allow-list -> (expand short link) -> allow-list again -> public host."""
    url = unwrap_url(raw)
    host = urlparse(url).hostname or ""
    if not host_allowed(host):
        raise UrlError("This website is not supported yet.")
    if expand and host in settings.short_hosts:
        url = expand_short_url(url)
        host = urlparse(url).hostname or ""
        if not host_allowed(host):
            raise UrlError("This website is not supported yet.")
    if expand:
        assert_public_host(host)
    return url
