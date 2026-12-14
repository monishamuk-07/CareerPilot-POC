"""External URL validation and canonicalisation.

CareerPilot never fetches a job's application URL: it only stores it and shows
it as a link. Validation therefore guards the browser (no ``javascript:`` or
``data:`` links, no embedded credentials) and keeps obviously internal
addresses out of shared data. Provider API hosts are fixed in code, so user
input never decides where the server sends requests (no SSRF surface).
"""

import hashlib
import ipaddress
import re
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

MAX_URL_LENGTH = 2000
_UNSAFE_CHARS = re.compile(r"[\s\x00-\x1f\x7f<>\"\\^`{|}]")
_INTERNAL_SUFFIXES = (".local", ".localhost", ".internal", ".intranet", ".lan", ".home.arpa", ".corp")
# Query parameters that identify a click, not a posting.
_TRACKING_PARAMS = re.compile(
    r"^(utm_[a-z]+|gh_src|gh_jid_src|source|src|ref|referrer|lever-source(\[\])?|lever-origin|"
    r"fbclid|gclid|mc_cid|mc_eid|trk|trackingid|_hsenc|_hsmi|iis|iisn)$",
    re.IGNORECASE,
)


class UnsafeUrlError(ValueError):
    """The value is not an acceptable public http(s) URL."""


def _is_internal_host(host: str) -> bool:
    if host in {"localhost"} or host.endswith(_INTERNAL_SUFFIXES) or "." not in host:
        return True
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return not address.is_global


def validate_public_url(value: str | None) -> str | None:
    """Return a cleaned public http(s) URL, or raise ``UnsafeUrlError``. ``None``/blank pass through."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > MAX_URL_LENGTH:
        raise UnsafeUrlError("The link is too long")
    if _UNSAFE_CHARS.search(value):
        raise UnsafeUrlError("The link contains characters that are not allowed")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise UnsafeUrlError("The link is not a valid URL") from None
    if parts.scheme.lower() not in {"http", "https"}:
        raise UnsafeUrlError("Only http and https links are allowed")
    if parts.username is not None or parts.password is not None:
        raise UnsafeUrlError("Links must not contain a username or password")
    host = (parts.hostname or "").lower()
    if not host:
        raise UnsafeUrlError("The link has no host")
    if _is_internal_host(host):
        raise UnsafeUrlError("The link must point to a public website")
    if port is not None and port not in {80, 443}:
        raise UnsafeUrlError("Links with non-standard ports are not allowed")
    netloc = host if port is None else f"{host}:{port}"
    return urlunsplit((parts.scheme.lower(), netloc, parts.path or "", parts.query, parts.fragment))


def safe_public_url(value: str | None) -> str | None:
    """Like ``validate_public_url`` but drops invalid values (used for provider data)."""
    try:
        return validate_public_url(value)
    except UnsafeUrlError:
        return None


def canonical_url(value: str | None) -> str | None:
    """A normalised form used to recognise the same posting across sources.

    Lower-case scheme and host, no ``www.``, no fragment, no tracking parameters,
    sorted remaining parameters, and no trailing slash. URLs without a
    meaningful path (a bare careers homepage) return ``None``: they cannot
    identify one posting.
    """
    cleaned = safe_public_url(value)
    if cleaned is None:
        return None
    parts = urlsplit(cleaned)
    host = (parts.hostname or "").removeprefix("www.")
    path = re.sub(r"/{2,}", "/", parts.path).rstrip("/")
    if path.endswith("/apply"):
        path = path[: -len("/apply")]
    query = urlencode(
        sorted((key, item) for key, item in parse_qsl(parts.query, keep_blank_values=False)
               if not _TRACKING_PARAMS.match(key))
    )
    # "/careers" alone is a listing page; a posting needs a deeper path or an id parameter.
    if len([segment for segment in path.split("/") if segment]) < 2 and not query:
        return None
    return urlunsplit(("https", host, quote(path, safe="/%:@-._~!$&'()*+,;="), query, ""))


def url_hash(value: str | None) -> str | None:
    return hashlib.sha256(value.encode("utf-8")).hexdigest() if value else None
