"""Fetch a job description from a URL and strip it to plain text.

Stdlib only (urllib + html.parser) — no new dependency for one HTTP GET.
Job boards that block bots (LinkedIn, Indeed, anything behind a JS wall)
fail with a clear instruction to paste the JD into a file and use ``--jd``
instead — never a crash, never a silent empty gap analysis.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from html.parser import HTMLParser

from receipts.errors import ReceiptsError

#: Below this many characters of extracted text, assume the page didn't
#: actually serve the JD (bot wall, JS-rendered shell, login redirect).
_MIN_TEXT_CHARS = 200

_MAX_BYTES = 2_000_000

_FALLBACK_HINT = (
    "  Copy the job description text into a file and pass it with --jd"
    " instead — that path always works."
)

_SKIP_TAGS = {"script", "style", "noscript", "head", "svg", "template"}


class _TextExtractor(HTMLParser):
    """Collect visible text, skipping script/style and collapsing whitespace."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._chunks: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data.strip():
            self._chunks.append(data.strip())

    def text(self) -> str:
        return "\n".join(self._chunks)


def html_to_text(html: str) -> str:
    """Strip HTML to readable plain text."""
    parser = _TextExtractor()
    parser.feed(html)
    return parser.text()


def fetch_jd_text(url: str, *, timeout: float = 20.0) -> str:
    """Fetch ``url`` and return the page's visible text.

    Raises ReceiptsError with an actionable message on every failure mode:
    bad URL, HTTP error, bot-blocked page, or a page with almost no text.
    """
    if not url.startswith(("http://", "https://")):
        raise ReceiptsError(f"'{url}' is not an http(s) URL.\n{_FALLBACK_HINT}")

    request = urllib.request.Request(
        url,
        # A plain-browser UA: some boards 403 the default Python UA outright.
        headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) receipts-cli"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            raw = resp.read(_MAX_BYTES)
            charset = resp.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as exc:
        blocked = exc.code in (401, 403, 429, 451, 999)
        why = (
            "the site is blocking automated access"
            if blocked
            else f"the server returned HTTP {exc.code}"
        )
        raise ReceiptsError(
            f"Could not fetch the JD from {url} — {why}.\n{_FALLBACK_HINT}"
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ReceiptsError(
            f"Could not fetch the JD from {url} — {exc}.\n{_FALLBACK_HINT}"
        ) from None

    text = html_to_text(raw.decode(charset, errors="replace"))
    if len(text) < _MIN_TEXT_CHARS:
        raise ReceiptsError(
            f"The page at {url} returned almost no text — it is probably"
            " JS-rendered or behind bot protection.\n" + _FALLBACK_HINT
        )
    return text
