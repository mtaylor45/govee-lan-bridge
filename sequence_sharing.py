"""Sequence sharing — import a sequence from a URL (Sprint 5, worker C).

``POST /api/sequences/import-url`` (see ``docs/sprint5-patches/
worker-c-patch.md``) fetches a sequence JSON document from an HTTPS
URL — a gist, a raw file in a repo, any public JSON endpoint — and
imports it through the existing :func:`sequences.SequencesStore.
import_data` path, so the imported document gets a fresh id and the
same validation as a hand-written one.

Safety rules, all enforced here so the route stays thin:

* **HTTPS only.** Plain ``http`` is rejected (the fetch itself would
  leak the request to a network the user did not choose, and a
  redirect to ``http`` is rejected the same way). ``allow_http`` is
  a test-only escape hatch for a local stub server — the route never
  passes it.
* **JSON only.** The response body must parse as JSON and be an
  object. The content-type gate accepts ``application/json``,
  ``*+json`` and ``text/plain`` — raw GitHub / gist URLs serve
  ``text/plain`` — and rejects anything else (notably ``text/html``,
  which is what an error page or a login wall looks like).
* **Size cap.** Responses over ~1 MB are rejected without being
  read in full (chunked read, stops at cap + 1 byte).
* **Timeout.** ~10 s for the whole fetch.
* **Strobe opt-in.** A sequence that uses a flashing pattern
  (``strobe`` / ``flashes`` / ``lightning``, see
  ``patterns.FLASHING_PATTERNS``) imports only when the caller
  passes ``allow_strobe=True``; otherwise the import is rejected
  with an error naming the opt-in. The engine's own caps still
  apply at play time — this gate only decides whether the document
  may enter the store at all.

The fetch is injectable (``fetcher``) so tests never touch the
network: ``fetcher(url) -> (content_type, body_bytes, final_url)``
or raise :class:`SequenceFetchError`. The default fetcher is stdlib
``urllib`` only — no new dependency.
"""

import json
import urllib.error
import urllib.parse
import urllib.request

from patterns import FLASHING_PATTERNS
from sequences import validate_sequence

DEFAULT_TIMEOUT = 10.0
MAX_RESPONSE_BYTES = 1_048_576  # ~1 MB
USER_AGENT = "govee-lan-bridge sequence import"


class SequenceFetchError(Exception):
    """A fetch failed (network, HTTP status, size, content-type)."""


def _is_json_content_type(content_type):
    """True for content types a sequence JSON document may arrive as.

    ``application/json`` and any ``*+json`` type, plus ``text/plain``
    (raw GitHub / gist URLs serve plain text). Anything else —
    notably ``text/html`` error pages — is not JSON. A missing
    content-type is accepted; the body still has to parse as JSON.
    """
    if not content_type:
        return True
    main = content_type.split(";")[0].strip().lower()
    if main in ("application/json", "text/plain"):
        return True
    if main.endswith("+json"):
        return True
    return False


def _default_fetch(url, timeout=DEFAULT_TIMEOUT):
    """Fetch ``url`` with stdlib urllib.

    Returns ``(content_type, body_bytes, final_url)`` — ``final_url``
    is the URL after redirects. Raises :class:`SequenceFetchError`
    on HTTP errors, oversize bodies, or network failures.
    """
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT,
                      "Accept": "application/json, */*;q=0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            content_type = resp.headers.get_content_type() \
                if hasattr(resp.headers, "get_content_type") else \
                resp.headers.get("Content-Type")
            # Chunked read with a hard cap: never buffer more than
            # cap + 1 byte, so an unbounded response cannot grow
            # memory.
            chunks = []
            total = 0
            while True:
                chunk = resp.read(min(65536, MAX_RESPONSE_BYTES + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise SequenceFetchError(
                        "response larger than %d bytes"
                        % MAX_RESPONSE_BYTES)
            return content_type, b"".join(chunks), resp.geturl()
    except SequenceFetchError:
        raise
    except urllib.error.HTTPError as e:
        raise SequenceFetchError("HTTP %s fetching %s" % (e.code, url))
    except urllib.error.URLError as e:
        raise SequenceFetchError("could not fetch %s: %s" % (url, e.reason))
    except (TimeoutError, OSError) as e:
        raise SequenceFetchError("could not fetch %s: %s" % (url, e))


def _check_url(url, allow_http=False):
    """Validate the URL shape before any fetch. Returns error or None."""
    if not isinstance(url, str) or not url.strip():
        return "url required"
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("https", "http"):
        return "url must be https"
    if parsed.scheme == "http" and not allow_http:
        return "url must be https (http is not allowed)"
    if not parsed.netloc:
        return "url must have a host"
    if parsed.username or parsed.password:
        return "url must not contain credentials"
    return None


def fetch_sequence_json(url, fetcher=None, timeout=DEFAULT_TIMEOUT,
                        allow_http=False):
    """Fetch and JSON-parse a sequence document from ``url``.

    Returns ``(data, error)`` — ``data`` is the parsed JSON object,
    ``error`` is None on success. ``fetcher`` is an injectable
    ``fetcher(url) -> (content_type, body_bytes, final_url)`` (or
    raising :class:`SequenceFetchError`); the default is the stdlib
    urllib fetch. ``allow_http`` is test-only (local stub servers);
    the route never passes it.
    """
    err = _check_url(url, allow_http=allow_http)
    if err:
        return None, err
    fetch = fetcher or (lambda u: _default_fetch(u, timeout=timeout))
    try:
        content_type, body, final_url = fetch(url.strip())
    except SequenceFetchError as e:
        return None, str(e)
    except Exception as e:  # noqa: BLE001 - any fetcher failure is a 400
        return None, "could not fetch %s: %s" % (url, e)
    # A redirect to http is rejected just like a direct http URL.
    final_scheme = urllib.parse.urlparse(final_url or url).scheme
    if final_scheme == "http" and not allow_http:
        return None, "url must be https (redirected to http)"
    if final_scheme not in ("https", "http"):
        return None, "url must be https"
    if not _is_json_content_type(content_type):
        return None, ("URL did not return JSON (content-type: %s)"
                      % (content_type or "unknown"))
    if len(body) > MAX_RESPONSE_BYTES:
        return None, ("response larger than %d bytes" % MAX_RESPONSE_BYTES)
    try:
        data = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None, "URL did not return valid JSON"
    if not isinstance(data, dict):
        return None, "sequence JSON must be an object"
    return data, None


def sequence_uses_strobe(data):
    """True when any step in the sequence uses a flashing pattern.

    Tolerant of malformed input (returns False) — validation rejects
    the document separately; this only answers the strobe question.
    """
    if not isinstance(data, dict):
        return False
    for track in data.get("tracks") or []:
        if not isinstance(track, dict):
            continue
        for step in track.get("steps") or []:
            if isinstance(step, dict) \
                    and step.get("pattern") in FLASHING_PATTERNS:
                return True
    return False


def import_sequence_from_url(url, store, allow_strobe=False, fetcher=None,
                             timeout=DEFAULT_TIMEOUT, allow_http=False):
    """Fetch a sequence from ``url`` and import it into ``store``.

    ``store`` is a :class:`sequences.SequencesStore` (or anything
    with its ``import_data`` method). Returns ``(seq, error)`` —
    ``seq`` is the stored sequence (fresh id, as from
    ``import_data``), ``error`` is None on success. A strobing
    sequence without ``allow_strobe`` is rejected with an error
    naming the opt-in; an invalid document is rejected with the
    validation error.
    """
    data, err = fetch_sequence_json(url, fetcher=fetcher, timeout=timeout,
                                    allow_http=allow_http)
    if err:
        return None, err
    cleaned, err = validate_sequence(data)
    if err:
        return None, "invalid sequence: %s" % err
    if sequence_uses_strobe(cleaned) and not allow_strobe:
        return None, (
            "sequence uses a strobing pattern (%s); re-send with "
            "\"allow_strobe\": true to opt in"
            % ", ".join(FLASHING_PATTERNS))
    return store.import_data(cleaned)
