"""Canonical forms for the identifiers and profile links a person record carries.

Pure string functions: no network, and no imports from the rest of the
package, so the module can be read and tested alone.

Each `normalize_<kind>` takes what a person typed or pasted (a bare iD or
handle, a URL with a tracking query, a URL wrapped by a mail gateway's link
rewriting) and returns the canonical URL:

| kind       | canonical form                                  |
|------------|-------------------------------------------------|
| `orcid`    | `https://orcid.org/0000-0002-1825-0097`         |
| `scholar`  | `https://scholar.google.com/citations?user=<id>`|
| `linkedin` | `https://www.linkedin.com/in/<slug>`            |
| `bluesky`  | `https://bsky.app/profile/<handle>`             |
| `threads`  | `https://www.threads.com/@<handle>`             |
| `twitter`  | `https://x.com/<handle>`                        |
| `website`  | any absolute `http(s)://` URL                   |

A value that cannot be parsed comes back **unchanged**, never as `None`: a
caller that writes results back over its own data would otherwise blank a
value a person typed. Only an explicit not-applicable token (`n/a`, `none`,
`-`) becomes `None`.

`valid_orcid` checks an iD's ISO 7064 MOD 11-2 check digit offline.
`misplaced` names the kind a URL belongs to when it is not the one it was
given as. `unwrap_defended` recovers the original URL from a mail gateway's
rewritten one.
"""

from __future__ import annotations

import base64
import re
import string
from collections.abc import Callable
from urllib.parse import quote, unquote, urlsplit

__all__ = [
    "CANONICAL_PREFIXES",
    "KIND_HOSTS",
    "KINDS",
    "NORMALIZERS",
    "is_na",
    "misplaced",
    "normalize",
    "normalize_bluesky",
    "normalize_linkedin",
    "normalize_orcid",
    "normalize_scholar",
    "normalize_threads",
    "normalize_twitter",
    "normalize_website",
    "orcid_check_digit",
    "orcid_id",
    "unwrap_defended",
    "valid_orcid",
]

# Tokens that say "there isn't one"; these become None.
_NA_TOKENS = frozenset({"", "n/a", "na", "n.a.", "none", "null", "-", "--", "tbd"})

# Sixteen digits in four groups, the last possibly `X`; dashes optional.
# `[0-9]`, not `\d`, which also matches digits of other scripts.
_ORCID_RE = re.compile(r"([0-9]{4})-?([0-9]{4})-?([0-9]{4})-?([0-9]{3}[0-9Xx])")
_ORCID_URL_PREFIX = re.compile(r"(?i)^(?:https?://)?(?:www\.)?orcid\.org/")
# A Twitter/X handle is 1-15 of [A-Za-z0-9_]; a typed value may name the
# service first ("X: @handle", "Twitter - handle").
_TWITTER_PREFIX_RE = re.compile(r"(?i)^(?:x|twitter)\s*[:\-]\s*")
_TWITTER_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
# A Google Scholar profile is keyed by `?user=<id>`: 12 characters of the
# URL-safe base64 alphabet.
_SCHOLAR_USER_RE = re.compile(r"(?i)[?&]user=([A-Za-z0-9_-]{12})(?![A-Za-z0-9_-])")
_SCHEME_RE = re.compile(r"(?i)^https?://")
_PORT_RE = re.compile(r"(?::[0-9]+)?")


def _host_re(hosts: str) -> re.Pattern[str]:
    """A pattern for one of `hosts` (a regex alternation) as a whole host.

    The host must start the value or follow a `/`, `.`, or `@`, and must end
    there, so a subdomain matches (`uk.linkedin.com`) and a look-alike does
    not (`notlinkedin.com`, `my-x.com`, `x.com.example.org`).
    """
    return re.compile(rf"(?i)(?<![a-z0-9-])(?:{hosts})(?![a-z0-9.-])")


# Scholar on any of Google's domains: `.com`, a country code (`.de`),
# `.co.uk`, `.com.au`, and `.cat`, the one three-letter domain Google lists.
_SCHOLAR_HOST_RE = _host_re(r"scholar\.google\.(?:com?\.[a-z]{2}|com|cat|[a-z]{2})")
_LINKEDIN_HOST_RE = _host_re(r"linkedin\.com")
_BLUESKY_HOST_RE = _host_re(r"bsky\.app")
_THREADS_HOST_RE = _host_re(r"threads\.(?:com|net)")
_TWITTER_HOST_RE = _host_re(r"(?:twitter|x)\.com")

# A URL Defense v3 wrapper: the original URL between `__` and `__;`, then the
# bytes the gateway swapped out of it (base64url) and its own signature.
_DEFENDED_RE = re.compile(
    r"(?i)https://urldefense\.(?:com|proofpoint\.com)/v3/__(.+?)__;([^!\s]*)!\S*"
)
# In the wrapped URL, `*` stands for one swapped-out byte and `**X` for a run
# of them, X's position in this alphabet plus 2 bytes long.
_DEFENDED_ESCAPE_RE = re.compile(r"\*(?:\*(.))?")
_DEFENDED_RUNS = {
    c: i + 2
    for i, c in enumerate(
        string.ascii_uppercase + string.ascii_lowercase + string.digits + "-_"
    )
}


def is_na(value: str) -> bool:
    """Whether `value` is a token for "there isn't one" (`N/A`, `none`, `-`)."""
    return value.strip().casefold() in _NA_TOKENS


# --- mail-gateway wrappers ----------------------------------------------------


def _decode_defended(match: re.Match[str]) -> str | None:
    """The original URL inside one wrapper; `None` if it cannot be decoded."""
    url, token = match.groups()
    try:
        stored = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4))
    except ValueError:
        return None
    out = bytearray()
    pos = used = 0
    for escape in _DEFENDED_ESCAPE_RE.finditer(url):
        run = escape.group(1)
        size = 1 if run is None else _DEFENDED_RUNS.get(run, 0)
        if not size or used + size > len(stored):
            return None
        out += url[pos : escape.start()].encode() + stored[used : used + size]
        used += size
        pos = escape.end()
    out += url[pos:].encode()
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return None


def unwrap_defended(value: str) -> str | None:
    """`value` with each mail-gateway wrapper replaced by the URL inside it.

    Reads URL Defense v3 links (`https://urldefense.com/v3/__<url>__;...`).
    A value with no wrapper comes back as it is. `None` means a wrapper was
    found that cannot be decoded: keep the value as typed rather than parse a
    profile out of the gateway's own text.
    """
    failed = False

    def sub(match: re.Match[str]) -> str:
        nonlocal failed
        decoded = _decode_defended(match)
        if decoded is None:
            failed = True
            return match.group(0)
        return decoded

    out = _DEFENDED_RE.sub(sub, value)
    return None if failed else out


# --- shared front half -------------------------------------------------------


def _pct_encode(segment: str) -> str:
    """Percent-encode a URL path segment, idempotently.

    Non-ASCII characters become their UTF-8 escapes so the URL is ASCII-only;
    decoding first keeps an already-encoded `mar%C3%ADa` from double-encoding.
    """
    return quote(unquote(segment), safe="-._~")


def _clean(value: str, *, drop_query: bool = True) -> str:
    """Trim whitespace, drop the query and fragment (unless told not to), strip
    a trailing `/`.

    The query is tracking noise on a handle-shaped value (`?utm_source=`) but
    can be the identity on a website (`.../people.html?id=62`). A fragment
    (`#about`) goes the same way: it is never part of a handle, and a website
    can be addressed by one.
    """
    cleaned = value.strip()
    if drop_query:
        cleaned = re.split(r"[?#]", cleaned, maxsplit=1)[0]
    return cleaned.rstrip("/")


def _after_host(value: str, host: re.Pattern[str]) -> str | None:
    """The path after the host when `value` is a URL on `host`, else `None`.

    Only the URL's own host counts (the text before its first `/`, a port
    allowed), so a service's name inside another site's path is not read as
    the service (`example.org/archive/linkedin.com/in/jane`).
    """
    authority, slash, path = _SCHEME_RE.sub("", value).partition("/")
    match = host.search(authority)
    if match is None or not _PORT_RE.fullmatch(authority, match.end()):
        return None
    return slash + path


def _guard(
    value: str | None, *, drop_query: bool = True
) -> tuple[str | None, str | None]:
    """The front half every normalizer shares.

    Returns `(kept, text)`. `kept` is what to return when nothing can be
    parsed: the value as typed (surrounding whitespace aside), or `None` for
    a missing or not-applicable one. `text` is the cleaned string to parse,
    or `None` when there is nothing to parse: a not-applicable token, a
    gateway wrapper that cannot be decoded, or a value that is only a query
    or fragment.

    A token counts as not applicable as typed or once cleaned (`none/`,
    `n/a?x=1`), so it is never parsed as a handle. A value that cleans to
    nothing (`/`, `#`) is not one, and is kept as typed.
    """
    if value is None:
        return None, None
    kept = value.strip()
    if is_na(kept):
        return None, None
    unwrapped = unwrap_defended(kept)
    if unwrapped is None:
        return kept, None
    text = _clean(unwrapped, drop_query=drop_query)
    if not text:
        return kept, None
    if is_na(text):
        return None, None
    return kept, text


def _url_in_text(text: str, host: re.Pattern[str]) -> str | None:
    """`text` itself when it is one word, else its first word on `host`.

    Free text ("will send later") holds no word on `host` and gives `None`.
    """
    if " " not in text:
        return text
    words = [word for word in text.split() if _after_host(word, host) is not None]
    return _clean(words[0]) if words else None


# --- ORCID ------------------------------------------------------------------


def orcid_check_digit(base15: str) -> str:
    """The ISO 7064 MOD 11-2 check digit for the first 15 digits of an iD.

    `base15` is the iD with its dashes and last character removed. A result of
    10 is written `X`.
    """
    total = 0
    for digit in base15:
        total = (total + int(digit)) * 2
    result = (12 - total % 11) % 11
    return "X" if result == 10 else str(result)


def orcid_id(value: str) -> str | None:
    """The dashed iD when `value` is exactly one well-formed iD, else `None`.

    Takes the bare iD (dashed or not) or an `orcid.org` URL. Anything else,
    an iD inside other text included, is `None`. The shape only: the check
    digit is `valid_orcid`'s job.
    """
    text = _ORCID_URL_PREFIX.sub("", value.strip()).rstrip("/")
    match = _ORCID_RE.fullmatch(text)
    return "-".join(match.groups()).upper() if match else None


def valid_orcid(value: str) -> bool:
    """Whether `value` is one well-formed iD whose check digit agrees.

    A typo in any one digit changes the check digit, so this catches every
    single-character error without a network call.
    """
    orcid = orcid_id(value)
    if orcid is None:
        return False
    digits = orcid.replace("-", "")
    return orcid_check_digit(digits[:15]) == digits[15]


def normalize_orcid(value: str | None) -> str | None:
    """Canonical `https://orcid.org/0000-0000-0000-000X`.

    Accepts a bare iD (dashed or not) and an `orcid.org` URL; the check digit
    is upper-cased. A value with no iD in it is returned unchanged. The check
    digit is not checked (`valid_orcid`).
    """
    kept, text = _guard(value)
    if text is None:
        return kept
    match = _ORCID_RE.search(text)
    if not match:
        return kept
    return "https://orcid.org/" + "-".join(match.groups()).upper()


# --- profiles -----------------------------------------------------------------


def normalize_scholar(value: str | None) -> str | None:
    """Canonical `https://scholar.google.com/citations?user=<id>`.

    A profile is addressed by its `user` parameter alone, so the rest of the
    query (`&hl=en`) and a regional host are dropped. Only a URL on a Scholar
    host is read: a bare 12-character word is returned unchanged, since any
    word that long would pass for an id, and so is a `user` parameter that is
    not exactly 12 characters.
    """
    kept, text = _guard(value, drop_query=False)
    if text is None:
        return kept
    for word in text.split():
        if _after_host(word, _SCHOLAR_HOST_RE) is None:
            continue
        if match := _SCHOLAR_USER_RE.search(word):
            return f"https://scholar.google.com/citations?user={match.group(1)}"
    return kept


def normalize_linkedin(value: str | None) -> str | None:
    """Canonical `https://www.linkedin.com/in/<slug>`.

    Accepts a URL (with or without a scheme or a regional host), a bare slug,
    and an `@handle`. A LinkedIn URL that is not an `/in/` profile (a
    `/company/` page) is returned unchanged.
    """
    kept, text = _guard(value)
    if text is None:
        return kept
    found = _url_in_text(text, _LINKEDIN_HOST_RE)
    if found is None:
        return kept
    path = _after_host(found, _LINKEDIN_HOST_RE)
    if path is not None:
        match = re.match(r"/in/([^/]+)", path, flags=re.IGNORECASE)
        if not match:
            return kept
        return f"https://www.linkedin.com/in/{_pct_encode(match.group(1))}"
    if "/" in found:
        return kept
    return f"https://www.linkedin.com/in/{_pct_encode(found.lstrip('@'))}"


def normalize_bluesky(value: str | None) -> str | None:
    """Canonical `https://bsky.app/profile/<handle>`.

    A handle with no dot gains `.bsky.social`; a handle on a domain of its own
    (`example.org`) is kept. A `bsky.app` URL that is not a `/profile/` page
    is returned unchanged.
    """
    kept, text = _guard(value)
    if text is None:
        return kept
    found = _url_in_text(text, _BLUESKY_HOST_RE)
    if found is None:
        return kept
    path = _after_host(found, _BLUESKY_HOST_RE)
    if path is not None:
        match = re.match(r"/profile/([^/]+)", path)
        if not match:
            return kept
        handle = match.group(1)
    elif "/" in found:
        return kept
    else:
        handle = found.lstrip("@")
    if "." not in handle:
        handle += ".bsky.social"
    return f"https://bsky.app/profile/{_pct_encode(handle)}"


def normalize_threads(value: str | None) -> str | None:
    """Canonical `https://www.threads.com/@<handle>` (`threads.net` too)."""
    kept, text = _guard(value)
    if text is None:
        return kept
    found = _url_in_text(text, _THREADS_HOST_RE)
    if found is None:
        return kept
    path = _after_host(found, _THREADS_HOST_RE)
    if path is not None:
        match = re.match(r"/@?([^/@]+)", path)
        if not match:
            return kept
        handle = match.group(1)
    elif "/" in found:
        return kept
    else:
        handle = found.lstrip("@")
    return f"https://www.threads.com/@{_pct_encode(handle)}"


def normalize_twitter(value: str | None) -> str | None:
    """Canonical `https://x.com/<handle>`.

    Accepts `@handle`, a bare handle, an `x.com` or `twitter.com` URL, and a
    value that names the service first (`X: @handle`). A value that is not a
    valid handle is returned unchanged.
    """
    kept, text = _guard(value)
    if text is None:
        return kept
    text = _clean(_TWITTER_PREFIX_RE.sub("", text))
    if is_na(text):
        return None
    path = _after_host(text, _TWITTER_HOST_RE)
    if path is not None:
        match = re.match(r"/@?([^/]+)", path)
        if not match:
            return kept
        return f"https://x.com/{_pct_encode(match.group(1))}"
    if "/" in text:
        return kept
    handle = text.lstrip("@")
    if not _TWITTER_HANDLE_RE.match(handle):
        return kept
    return f"https://x.com/{handle}"


def normalize_website(value: str | None) -> str | None:
    """A website as an absolute URL.

    A domain with no scheme gains `https://`; a scheme already there
    (`http://` included) is kept. The query string is kept too, since a
    profile page can be addressed by one. A value with no dot before its first
    `/` is not a domain and is returned unchanged.
    """
    kept, text = _guard(value, drop_query=False)
    if text is None:
        return kept
    if _SCHEME_RE.match(text):
        return text
    if "." not in text.split("/")[0] or " " in text:
        return kept
    return f"https://{text}"


NORMALIZERS: dict[str, Callable[[str | None], str | None]] = {
    "orcid": normalize_orcid,
    "scholar": normalize_scholar,
    "linkedin": normalize_linkedin,
    "bluesky": normalize_bluesky,
    "threads": normalize_threads,
    "twitter": normalize_twitter,
    "website": normalize_website,
}
"""Kind -> the function that gives its canonical form."""

KINDS: tuple[str, ...] = tuple(NORMALIZERS)

CANONICAL_PREFIXES: dict[str, tuple[str, ...]] = {
    "orcid": ("https://orcid.org/",),
    "scholar": ("https://scholar.google.com/citations?user=",),
    "linkedin": ("https://www.linkedin.com/in/",),
    "bluesky": ("https://bsky.app/profile/",),
    "threads": ("https://www.threads.com/@",),
    "twitter": ("https://x.com/",),
    "website": ("https://", "http://"),
}
"""Kind -> the prefixes a canonical value starts with.

A value a normalizer returned unchanged lacks its kind's prefix, which is how a
caller finds the values that did not parse.
"""

KIND_HOSTS: dict[str, tuple[str, ...]] = {
    "orcid": ("orcid.org",),
    "scholar": ("scholar.google.com",),
    "linkedin": ("linkedin.com",),
    "bluesky": ("bsky.app",),
    "threads": ("threads.com", "threads.net"),
    "twitter": ("x.com", "twitter.com"),
}
"""Kind -> the hosts its URLs live on. `website` takes any other host."""


def normalize(kind: str, value: str | None) -> str | None:
    """`value` in `kind`'s canonical form; `KeyError` for an unknown kind."""
    return NORMALIZERS[kind](value)


def _url_host(value: str) -> str | None:
    """The lower-cased host of an absolute http(s) URL, else `None`."""
    if not _SCHEME_RE.match(value):
        return None
    return urlsplit(value).hostname


def _host_kind(host: str) -> str | None:
    """The kind whose service `host` belongs to, if it is a known one.

    Regional and `www` subdomains count (`uk.linkedin.com`), as do
    country-code Scholar hosts (`scholar.google.co.uk`).
    """
    for kind, hosts in KIND_HOSTS.items():
        if any(host == h or host.endswith("." + h) for h in hosts):
            return kind
    if _SCHOLAR_HOST_RE.search(host):
        return "scholar"
    return None


def misplaced(kind: str, value: str | None) -> str | None:
    """The kind `value` belongs to when it is not `kind`, else `None`.

    A placement check, not an identity one: a LinkedIn URL given as a website
    gives `"linkedin"`, and a URL on an unknown host given as a LinkedIn
    profile gives `"website"`. Only an absolute URL is judged: a bare handle or
    a note gives `None`, as does a `kind` this module does not know.
    """
    if value is None or kind not in NORMALIZERS:
        return None
    host = _url_host(value.strip())
    if host is None:
        return None
    owner = _host_kind(host) or "website"
    return None if owner == kind else owner
