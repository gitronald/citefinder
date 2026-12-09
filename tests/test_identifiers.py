"""Tests for `citefinder.identifiers` (pure string functions, no network)."""

from collections.abc import Callable

import pytest

from citefinder.identifiers import (
    CANONICAL_PREFIXES,
    KINDS,
    NORMALIZERS,
    is_na,
    misplaced,
    normalize,
    normalize_bluesky,
    normalize_linkedin,
    normalize_orcid,
    normalize_scholar,
    normalize_threads,
    normalize_twitter,
    normalize_website,
    orcid_check_digit,
    orcid_id,
    unwrap_defended,
    valid_orcid,
)

ALL: list[Callable[[str | None], str | None]] = list(NORMALIZERS.values())

# iDs ORCID publishes as examples of the format and its check digit.
EXAMPLE_ORCIDS = ("0000-0002-1825-0097", "0000-0001-5109-3700", "0000-0002-1694-233X")


# --- ORCID --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("0000-0002-1825-0097", "https://orcid.org/0000-0002-1825-0097"),
        ("  0000-0002-1825-0097 \n", "https://orcid.org/0000-0002-1825-0097"),
        ("0000000218250097", "https://orcid.org/0000-0002-1825-0097"),
        ("0000-0002-1694-233x", "https://orcid.org/0000-0002-1694-233X"),
        ("orcid.org/0000-0002-1825-0097/", "https://orcid.org/0000-0002-1825-0097"),
        (
            "http://orcid.org/0000-0002-1825-0097?lang=en",
            "https://orcid.org/0000-0002-1825-0097",
        ),
        (
            "https://orcid.org/0000-0002-1825-0097",
            "https://orcid.org/0000-0002-1825-0097",
        ),
    ],
)
def test_normalize_orcid(raw: str, canonical: str) -> None:
    assert normalize_orcid(raw) == canonical


def test_normalize_orcid_keeps_a_value_with_no_id() -> None:
    assert normalize_orcid("will send it later") == "will send it later"


@pytest.mark.parametrize("orcid", EXAMPLE_ORCIDS)
def test_valid_orcid_accepts_the_published_examples(orcid: str) -> None:
    assert valid_orcid(orcid)
    assert valid_orcid(f"https://orcid.org/{orcid}")
    assert valid_orcid(orcid.replace("-", ""))


@pytest.mark.parametrize(
    "orcid",
    [
        "0000-0002-1825-0098",  # check digit off by one
        "0000-0002-1852-0097",  # two digits swapped
        "0000-0002-1825-009",  # too short
        "see 0000-0002-1825-0097",  # an iD inside other text
        "",
    ],
)
def test_valid_orcid_rejects(orcid: str) -> None:
    assert not valid_orcid(orcid)


def test_orcid_check_digit_writes_ten_as_x() -> None:
    assert orcid_check_digit("000000021694233") == "X"
    assert orcid_check_digit("000000021825009") == "7"


def test_orcid_id_reads_the_shape_only() -> None:
    assert orcid_id("www.orcid.org/0000-0002-1825-0098") == "0000-0002-1825-0098"
    assert orcid_id("Jane Doe") is None


# --- profiles -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        (
            "https://scholar.google.com/citations?user=AbCdEfGhIjK_&hl=en",
            "https://scholar.google.com/citations?user=AbCdEfGhIjK_",
        ),
        (
            "scholar.google.co.uk/citations?hl=en&user=AbCdEfGhIjK-",
            "https://scholar.google.com/citations?user=AbCdEfGhIjK-",
        ),
        ("AbCdEfGhIjK_", "AbCdEfGhIjK_"),  # a bare id is kept as typed
    ],
)
def test_normalize_scholar(raw: str, canonical: str) -> None:
    assert normalize_scholar(raw) == canonical


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("jane-doe", "https://www.linkedin.com/in/jane-doe"),
        ("@jane-doe", "https://www.linkedin.com/in/jane-doe"),
        ("linkedin.com/in/jane-doe/", "https://www.linkedin.com/in/jane-doe"),
        (
            "https://uk.linkedin.com/in/jane-doe?utm_source=share",
            "https://www.linkedin.com/in/jane-doe",
        ),
        (
            "https://www.linkedin.com/in/maría-doe",
            "https://www.linkedin.com/in/mar%C3%ADa-doe",
        ),
        (
            "https://www.linkedin.com/in/mar%C3%ADa-doe",
            "https://www.linkedin.com/in/mar%C3%ADa-doe",
        ),
        (
            "profile: https://www.linkedin.com/in/jane-doe thanks",
            "https://www.linkedin.com/in/jane-doe",
        ),
        # Kept as typed: a company page, another site, free text.
        (
            "https://www.linkedin.com/company/example",
            "https://www.linkedin.com/company/example",
        ),
        ("https://example.org/jane", "https://example.org/jane"),
        ("will send later", "will send later"),
    ],
)
def test_normalize_linkedin(raw: str, canonical: str) -> None:
    assert normalize_linkedin(raw) == canonical


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("janedoe", "https://bsky.app/profile/janedoe.bsky.social"),
        ("@janedoe.bsky.social", "https://bsky.app/profile/janedoe.bsky.social"),
        ("example.org", "https://bsky.app/profile/example.org"),
        (
            "https://bsky.app/profile/janedoe",
            "https://bsky.app/profile/janedoe.bsky.social",
        ),
        ("see bsky.app/profile/example.org", "https://bsky.app/profile/example.org"),
        ("https://example.org/jane", "https://example.org/jane"),
        ("no account yet", "no account yet"),
    ],
)
def test_normalize_bluesky(raw: str, canonical: str) -> None:
    assert normalize_bluesky(raw) == canonical


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("@janedoe", "https://www.threads.com/@janedoe"),
        ("https://www.threads.net/@janedoe", "https://www.threads.com/@janedoe"),
        ("threads.com/janedoe/", "https://www.threads.com/@janedoe"),
        ("at threads.net/@janedoe", "https://www.threads.com/@janedoe"),
        ("https://www.instagram.com/janedoe", "https://www.instagram.com/janedoe"),
        ("no account", "no account"),
    ],
)
def test_normalize_threads(raw: str, canonical: str) -> None:
    assert normalize_threads(raw) == canonical


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("@jane_doe", "https://x.com/jane_doe"),
        ("jane_doe", "https://x.com/jane_doe"),
        ("X: @jane_doe", "https://x.com/jane_doe"),
        ("Twitter - jane_doe", "https://x.com/jane_doe"),
        ("https://twitter.com/jane_doe?s=20", "https://x.com/jane_doe"),
        ("x.com/@jane_doe/", "https://x.com/jane_doe"),
        ("https://example.org/jane", "https://example.org/jane"),
        ("not a handle at all", "not a handle at all"),
    ],
)
def test_normalize_twitter(raw: str, canonical: str) -> None:
    assert normalize_twitter(raw) == canonical


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        # A host that only ends in the service's name is another site.
        ("twitter", "https://www.dropbox.com/janedoe"),
        ("twitter", "https://box.com/jane"),
        ("twitter", "see https://dropbox.com/jane"),
        ("twitter", "https://my-x.com/jane"),
        ("twitter", "https://x.com.example.org/jane"),
        ("threads", "https://mythreads.com/jane"),
        ("bluesky", "https://notbsky.app/profile/jane"),
        ("linkedin", "https://notlinkedin.com/in/jane"),
    ],
)
def test_a_look_alike_host_is_kept_as_typed(kind: str, value: str) -> None:
    assert normalize(kind, value) == value


@pytest.mark.parametrize(
    ("kind", "raw", "canonical"),
    [
        ("linkedin", "uk.linkedin.com/in/jane", "https://www.linkedin.com/in/jane"),
        ("twitter", "https://mobile.twitter.com/jane", "https://x.com/jane"),
        ("threads", "www.threads.net/@jane", "https://www.threads.com/@jane"),
    ],
)
def test_a_subdomain_of_the_service_is_read(
    kind: str, raw: str, canonical: str
) -> None:
    assert normalize(kind, raw) == canonical


@pytest.mark.parametrize(
    ("kind", "raw", "canonical"),
    [
        (
            "linkedin",
            "https://www.linkedin.com/in/jane-doe#about",
            "https://www.linkedin.com/in/jane-doe",
        ),
        ("twitter", "https://x.com/jane#top", "https://x.com/jane"),
        (
            "bluesky",
            "https://bsky.app/profile/jane.example.org#posts",
            "https://bsky.app/profile/jane.example.org",
        ),
        ("threads", "https://www.threads.com/@jane#a", "https://www.threads.com/@jane"),
        # A website can be addressed by its fragment, so it keeps one.
        (
            "website",
            "https://example.org/#/people/jane",
            "https://example.org/#/people/jane",
        ),
    ],
)
def test_a_fragment_is_dropped_from_a_handle(
    kind: str, raw: str, canonical: str
) -> None:
    assert normalize(kind, raw) == canonical


def test_normalize_twitter_with_only_a_prefix_is_none() -> None:
    assert normalize_twitter("X: n/a") is None


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("example.org", "https://example.org"),
        ("example.org/people/jane/", "https://example.org/people/jane"),
        ("http://example.org", "http://example.org"),
        (
            "https://example.org/people.html?id=62",
            "https://example.org/people.html?id=62",
        ),
        ("my homepage", "my homepage"),
        ("localhost/jane", "localhost/jane"),
    ],
)
def test_normalize_website(raw: str, canonical: str) -> None:
    assert normalize_website(raw) == canonical


def test_normalize_dispatches_by_kind() -> None:
    assert normalize("twitter", "@jane_doe") == "https://x.com/jane_doe"
    with pytest.raises(KeyError):
        normalize("myspace", "jane")


def test_every_kind_has_a_canonical_prefix() -> None:
    assert set(CANONICAL_PREFIXES) == set(KINDS)


@pytest.mark.parametrize("fn", ALL)
@pytest.mark.parametrize("value", [None, "", "  ", "N/A", "none", "-", "TBD"])
def test_not_applicable_becomes_none(
    fn: Callable[[str | None], str | None], value: str | None
) -> None:
    assert fn(value) is None


@pytest.mark.parametrize("fn", ALL)
@pytest.mark.parametrize("value", ["n/a/", "none/", "N/A /", "tbd//"])
def test_not_applicable_with_a_trailing_slash_becomes_none(
    fn: Callable[[str | None], str | None], value: str
) -> None:
    # Cleaned, each is a not-applicable token, not a handle called `none`.
    assert fn(value) is None


@pytest.mark.parametrize(
    "fn",
    [normalize_orcid, normalize_linkedin, normalize_bluesky, normalize_threads],
)
@pytest.mark.parametrize("value", ["none?x=1", "n/a#about"])
def test_not_applicable_under_a_dropped_query_becomes_none(
    fn: Callable[[str | None], str | None], value: str
) -> None:
    assert fn(value) is None


@pytest.mark.parametrize("fn", ALL)
@pytest.mark.parametrize("value", ["/", "#", "?x=1"])
def test_a_value_that_cleans_to_nothing_is_returned_unchanged(
    fn: Callable[[str | None], str | None], value: str
) -> None:
    # Not a not-applicable token, and nothing to parse: as typed.
    assert fn(value) == value


@pytest.mark.parametrize("fn", ALL)
def test_canonical_values_are_fixed_points(
    fn: Callable[[str | None], str | None],
) -> None:
    samples = {
        "orcid": "0000-0002-1825-0097",
        "scholar": "https://scholar.google.com/citations?user=AbCdEfGhIjK_",
        "linkedin": "jane-doe",
        "bluesky": "janedoe",
        "threads": "@janedoe",
        "twitter": "@jane_doe",
        "website": "example.org/jane",
    }
    kind = next(k for k, f in NORMALIZERS.items() if f is fn)
    once = fn(samples[kind])
    assert once is not None and once.startswith(CANONICAL_PREFIXES[kind])
    assert fn(once) == once


def test_is_na() -> None:
    assert is_na(" None ")
    assert not is_na("jane")


# --- mail-gateway wrappers ------------------------------------------------------

# A synthetic signature in the shape the gateway appends.
SIGNATURE = "!!AbCdEf123!GhIjKl456$"


def defended(url: str, token: str = "") -> str:
    return f"https://urldefense.com/v3/__{url}__;{token}{SIGNATURE}"


def test_unwrap_leaves_a_plain_value_alone() -> None:
    assert unwrap_defended("linkedin.com/in/jane-doe") == "linkedin.com/in/jane-doe"


def test_unwrap_gives_back_the_url() -> None:
    url = "https://uk.linkedin.com/in/jane-doe"
    assert unwrap_defended(defended(url)) == url


def test_unwrap_reads_the_proofpoint_host() -> None:
    wrapped = defended("https://x.com/jane").replace(
        "urldefense.com", "urldefense.proofpoint.com"
    )
    assert unwrap_defended(wrapped) == "https://x.com/jane"


def test_unwrap_restores_swapped_out_bytes() -> None:
    # `Iw` is base64url for `#`, the byte the `*` stands for.
    wrapped = defended("https://example.org/people.html?id=62*top", "Iw")
    assert unwrap_defended(wrapped) == "https://example.org/people.html?id=62#top"


def test_unwrap_restores_a_run_of_bytes() -> None:
    # `**A` is a run of two bytes; `IyM` is base64url for `##`.
    wrapped = defended("https://example.org/a**Ab", "IyM")
    assert unwrap_defended(wrapped) == "https://example.org/a##b"


@pytest.mark.parametrize(
    ("url", "token"),
    [
        ("https://example.org/a*b*c", "Iw"),  # two escapes, one stored byte
        ("https://example.org/a**!b", "IyM"),  # an unknown run length
        ("https://example.org/a*b", "A"),  # not a whole base64 byte
        ("https://example.org/a*b", "_w"),  # a byte that is not UTF-8
    ],
)
def test_unwrap_gives_none_for_a_wrapper_it_cannot_decode(url: str, token: str) -> None:
    assert unwrap_defended(defended(url, token)) is None


@pytest.mark.parametrize(
    ("fn", "url", "expected"),
    [
        (
            normalize_linkedin,
            "https://www.linkedin.com/in/jane-doe/",
            "https://www.linkedin.com/in/jane-doe",
        ),
        (
            normalize_bluesky,
            "https://bsky.app/profile/jane.bsky.social",
            "https://bsky.app/profile/jane.bsky.social",
        ),
        (
            normalize_threads,
            "https://www.threads.com/@jane",
            "https://www.threads.com/@jane",
        ),
        (normalize_twitter, "https://twitter.com/jane", "https://x.com/jane"),
        (
            normalize_orcid,
            "https://orcid.org/0000-0002-1825-0097",
            "https://orcid.org/0000-0002-1825-0097",
        ),
        (normalize_website, "https://example.org/jane", "https://example.org/jane"),
        (
            normalize_scholar,
            "https://scholar.google.com/citations?user=AbCdEfGhIjK_&hl=en",
            "https://scholar.google.com/citations?user=AbCdEfGhIjK_",
        ),
    ],
)
def test_every_normalizer_unwraps(
    fn: Callable[[str | None], str | None], url: str, expected: str
) -> None:
    assert fn(defended(url)) == expected


@pytest.mark.parametrize("fn", ALL)
def test_an_undecodable_wrapper_is_kept_as_typed(
    fn: Callable[[str | None], str | None],
) -> None:
    wrapped = defended("https://www.linkedin.com/in/a*b*c", "Iw")
    assert fn(wrapped) == wrapped


# --- placement ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("orcid", "https://orcid.org/0000-0002-1825-0097"),
        ("linkedin", "https://uk.linkedin.com/in/jane-doe"),
        ("twitter", "https://twitter.com/jane"),
        ("threads", "https://www.threads.net/@jane"),
        ("scholar", "https://scholar.google.co.uk/citations?user=AbCdEfGhIjK_"),
        ("website", "https://example.org/jane"),
    ],
)
def test_a_value_on_its_own_host_is_placed(kind: str, value: str) -> None:
    assert misplaced(kind, value) is None


@pytest.mark.parametrize(
    ("kind", "value", "owner"),
    [
        ("website", "https://www.linkedin.com/in/jane-doe", "linkedin"),
        ("linkedin", "https://bsky.app/profile/jane.bsky.social", "bluesky"),
        ("twitter", "https://www.threads.net/@jane", "threads"),
        ("linkedin", "https://example.org/jane", "website"),
    ],
)
def test_misplaced_names_the_kind_a_value_belongs_to(
    kind: str, value: str, owner: str
) -> None:
    assert misplaced(kind, value) == owner


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("linkedin", "jane-doe"),  # not a URL
        ("linkedin", None),
        ("myspace", "https://example.org/jane"),  # an unknown kind
    ],
)
def test_misplaced_judges_only_urls_of_known_kinds(
    kind: str, value: str | None
) -> None:
    assert misplaced(kind, value) is None


# --- a value that does not parse comes back as typed ------------------------------


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        # A query, a fragment, or a trailing slash on a value that is not the kind's.
        ("linkedin", "https://example.org/people?id=62"),
        ("bluesky", "https://example.org/people#jane"),
        ("twitter", "https://example.org/jane/"),
        ("threads", "https://example.org/jane/?tab=1"),
        ("orcid", "https://example.org/jane/?tab=1"),
        ("orcid", "#pending"),
        ("linkedin", "?"),
        ("website", "localhost/jane/"),
        # Part of a longer text is not returned in place of the text.
        ("linkedin", "see linkedin.com/company/example thanks"),
        ("twitter", "X: not a handle at all"),
        # A page on the service that is not a profile.
        ("linkedin", "https://www.linkedin.com/company/example/"),
        ("bluesky", "https://bsky.app/settings"),
        # The service's name in another site's path is not its host.
        ("linkedin", "https://example.org/archive/linkedin.com/in/jane"),
        ("twitter", "https://example.org/x.com/jane"),
        ("bluesky", "https://example.org/bsky.app/profile/jane"),
        ("threads", "https://example.org/threads.net/@jane"),
        ("linkedin", "see https://example.org/linkedin.com/in/jane"),
        # Scholar: a `user` on another host, and one that is too long.
        ("scholar", "https://example.org/citations?user=AbCdEfGhIjK_"),
        ("scholar", "https://scholar.google.com/citations?user=AbCdEfGhIjK_XY"),
        # A host that only starts like Scholar's, and a port that is not one.
        (
            "scholar",
            "https://scholar.google.com.example.org/citations?user=AbCdEfGhIjK_",
        ),
        ("scholar", "https://scholar.google.example/citations?user=AbCdEfGhIjK_"),
        ("scholar", "https://scholar.google.net/citations?user=AbCdEfGhIjK_"),
        ("scholar", "scholar.google.com:abc/citations?user=AbCdEfGhIjK_"),
    ],
)
def test_an_unparsed_value_is_returned_as_typed(kind: str, value: str) -> None:
    assert normalize(kind, value) == value


def test_a_host_with_a_port_is_still_the_service() -> None:
    assert normalize_twitter("https://x.com:443/jane") == "https://x.com/jane"


@pytest.mark.parametrize(
    "host",
    [
        "scholar.google.com",
        "scholar.google.de",
        "scholar.google.co.uk",
        "scholar.google.com.au",
        "scholar.google.cat",
        "www.scholar.google.com",
        "scholar.google.com:443",
        "SCHOLAR.GOOGLE.CO.UK",
    ],
)
def test_scholar_regional_hosts_are_read(host: str) -> None:
    url = f"https://{host}/citations?user=AbCdEfGhIjK_"
    canonical = "https://scholar.google.com/citations?user=AbCdEfGhIjK_"
    assert normalize_scholar(url) == canonical
    assert misplaced("website", url) == "scholar"


@pytest.mark.parametrize(
    "host",
    [
        "scholar.google.com.example.org",
        "scholar.google.example",
        "scholar.google.net",
        "notscholar.google.com",
    ],
)
def test_a_scholar_lookalike_host_is_a_website(host: str) -> None:
    url = f"https://{host}/citations?user=AbCdEfGhIjK_"
    assert misplaced("scholar", url) == "website"
    assert misplaced("website", url) is None


def test_scholar_is_read_from_inside_a_sentence() -> None:
    text = "mine is scholar.google.com/citations?user=AbCdEfGhIjK_ thanks"
    assert (
        normalize_scholar(text)
        == "https://scholar.google.com/citations?user=AbCdEfGhIjK_"
    )
