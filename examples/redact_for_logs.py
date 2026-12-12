"""Redact credentials before logging (Batch AO).

Pure functions, no network, no quota. Copy-paste into your service:

    from redact_for_logs import redact_headers, redact_url
    log.info("%s %s", redact_url(url), redact_headers(headers))

Masking is by NAME, not by value shape: any header or query parameter
whose name looks like a credential is replaced, whatever its value.
That is deliberate -- key formats change, names are stable, and a
value-pattern scanner misses the one format it has never seen.
"""
import urllib.parse

MASK = "***REDACTED***"

# Header names (lower-case) that must never reach a log line.
SENSITIVE_HEADERS = frozenset({
    "x-rapidapi-key", "x-rapidapi-proxy-secret", "authorization",
    "proxy-authorization", "cookie", "set-cookie", "x-api-key",
    "api-key", "x-auth-token",
})

# Query parameter names (lower-case) that must never reach a log line.
SENSITIVE_PARAMS = frozenset({
    "rapidapi-key", "api_key", "apikey", "key", "token",
    "access_token", "authorization", "secret", "password",
})


def redact_headers(headers):
    """Return a copy of a header mapping with credential values masked.

    Name matching is case-insensitive. Non-string values under a
    sensitive name are masked too (a bytes key is still a key); other
    values pass through unchanged. The input mapping is not mutated.
    """
    out = {}
    for name, value in dict(headers).items():
        # Bytes names occur in raw HTTP layers; normalise before
        # matching. Unknown name types fail closed (masked), never
        # echoed -- an unrecognised name might be a credential.
        if isinstance(name, bytes):
            key = name.decode("latin-1").lower()
        elif isinstance(name, str):
            key = name.lower()
        else:
            key = None
        out[name] = MASK if key is None or key in SENSITIVE_HEADERS else value
    return out


def redact_url(url):
    """Return `url` with credential query-parameter values masked.

    Non-sensitive parameters, their order, and repeated parameters are
    preserved. Userinfo (user:password@) is always masked and the
    fragment is always dropped -- fragments carry OAuth-style tokens
    and are never needed in a log line. Unparseable input is returned
    as the mask rather than echoed -- when in doubt, do not log it.
    """
    if not isinstance(url, str):
        return MASK
    try:
        parts = urllib.parse.urlsplit(url)
        pairs = urllib.parse.parse_qsl(parts.query, keep_blank_values=True)
    except ValueError:
        return MASK
    netloc = parts.netloc
    if "@" in netloc:  # userinfo present: mask it wholesale
        netloc = MASK + "@" + netloc.rsplit("@", 1)[1]
    redacted = [
        (name, MASK if name.lower() in SENSITIVE_PARAMS else value)
        for name, value in pairs
    ]
    query = urllib.parse.urlencode(redacted, safe="*")
    return urllib.parse.urlunsplit(
        parts._replace(netloc=netloc, query=query, fragment=""))
