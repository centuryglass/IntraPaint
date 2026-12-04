"""Downloads one file resumably and installs it only once its SHA-256 matches.

`download_file` is the one download routine for engine installers, model downloads and any later updater. It writes
to `<target>.part` and renames that to the target only after the checksum passes, so a partial or corrupt file never
appears installed. It blocks, so callers run it in an `AsyncTask`.
"""
import hashlib
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Protocol

import requests

PART_SUFFIX = '.part'
CHUNK_SIZE = 1024 * 1024
HASH_BLOCK_SIZE = 4 * 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 30.0
# Consecutive failed attempts allowed before giving up. An attempt that writes any bytes resets the count.
MAX_ATTEMPTS = 5
INITIAL_BACKOFF_SECONDS = 1.0

_HTTP_OK = 200
_HTTP_PARTIAL_CONTENT = 206
_HTTP_RANGE_NOT_SATISFIABLE = 416
_CONTENT_RANGE_PATTERN = re.compile(r'^bytes (\d+)-(\d+)/(\d+|\*)$')

# Errors retried with backoff. Anything else, including an HTTP error status, fails at once.
_RETRIED_ERRORS = (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError)

ProgressCallback = Callable[[int, Optional[int]], None]
"""Receives bytes downloaded so far, including resumed bytes, and the total size or None when unknown."""


class HttpSession(Protocol):
    """The part of `requests.Session` the download uses, so tests can inject a fake."""

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        """Send a GET request."""


class DownloadError(Exception):
    """A download failed. Subclasses name the failures callers may handle differently."""


class ChecksumMismatchError(DownloadError):
    """The downloaded file's SHA-256 didn't match. The `.part` file has been deleted."""


class InsufficientDiskSpaceError(DownloadError):
    """The target's drive lacks room for the rest of the download. Nothing was written."""

    def __init__(self, required: int, available: int) -> None:
        super().__init__(f'Download needs {required} bytes but only {available} are free')
        self.required = required
        self.available = available


class DownloadCancelledError(DownloadError):
    """The cancel check returned True. The `.part` file is kept, so a later call resumes it."""


class _IncompleteDownload(Exception):
    """The response ended before the expected total; retried like a dropped connection."""


def part_path(target: Path) -> Path:
    """Returns the path a download to `target` writes before its checksum passes."""
    return target.with_name(target.name + PART_SUFFIX)


def file_sha256(path: Path) -> str:
    """Returns the lowercase hex SHA-256 of a file's contents."""
    hasher = hashlib.sha256()
    with open(path, 'rb') as file:
        while block := file.read(HASH_BLOCK_SIZE):
            hasher.update(block)
    return hasher.hexdigest()


def download_file(url: str, target: Path, sha256: str, *,
                  expected_size: Optional[int] = None,
                  session: Optional[HttpSession] = None,
                  headers: Optional[Mapping[str, str]] = None,
                  progress: Optional[ProgressCallback] = None,
                  is_cancelled: Callable[[], bool] = lambda: False,
                  max_attempts: int = MAX_ATTEMPTS,
                  backoff_seconds: float = INITIAL_BACKOFF_SECONDS,
                  sleep: Callable[[float], None] = time.sleep,
                  disk_free: Callable[[Path], int] = lambda path: shutil.disk_usage(path).free) -> Path:
    """Downloads `url` to `target` and returns `target` once its SHA-256 equals `sha256`.

    - A `target` that already has the expected checksum is returned without a request. A `target` with any other
      content is replaced only after the new download verifies.
    - An existing `.part` file is resumed with a `Range` request. A server that answers with the whole file restarts
      the download from the beginning.
    - Free space is checked against the remaining bytes before writing, using `expected_size` when given and the
      response's length otherwise.
    - Connection errors are retried with doubling backoff, up to `max_attempts` consecutive attempts that write
      nothing.
    - `progress` and `is_cancelled` are called on the calling thread after each chunk is written.

    Raises `DownloadError` or one of its subclasses, or `requests.HTTPError` for an error status.
    """
    sha256 = sha256.lower()
    if target.is_file() and file_sha256(target) == sha256:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = part_path(target)
    owned_session = requests.Session() if session is None else None
    http = session or owned_session
    assert http is not None
    try:
        failures = 0
        while True:
            offset = part.stat().st_size if part.is_file() else 0
            if expected_size is not None and offset > expected_size:
                part.unlink()
                offset = 0
            if expected_size is not None:
                _check_disk_space(target.parent, expected_size - offset, disk_free)
                if offset == expected_size:
                    break
            try:
                written = _download_attempt(http, url, part, offset, expected_size, headers, progress, is_cancelled,
                                            disk_free)
            except (_IncompleteDownload, *_RETRIED_ERRORS) as err:
                written = part.stat().st_size - offset if part.is_file() else 0
                failures = 1 if written > 0 else failures + 1
                if failures >= max_attempts:
                    raise DownloadError(f'Download of {url} failed after {failures} attempts: {err}') from err
                sleep(backoff_seconds * 2 ** (failures - 1))
                continue
            if written is None and file_sha256(part) != sha256:
                # The server holds no bytes past the `.part` file, but it isn't the file either: start over.
                part.unlink()
                continue
            break
    finally:
        if owned_session is not None:
            owned_session.close()
    if file_sha256(part) != sha256:
        part.unlink()
        raise ChecksumMismatchError(f'Download of {url} did not match its SHA-256 checksum')
    os.replace(part, target)
    return target


def _check_disk_space(directory: Path, required: int, disk_free: Callable[[Path], int]) -> None:
    available = disk_free(directory)
    if required > available:
        raise InsufficientDiskSpaceError(required, available)


def _download_attempt(http: HttpSession, url: str, part: Path, offset: int, expected_size: Optional[int],
                      headers: Optional[Mapping[str, str]], progress: Optional[ProgressCallback],
                      is_cancelled: Callable[[], bool], disk_free: Callable[[Path], int]) -> Optional[int]:
    """Requests the bytes after `offset` and appends them to `part`.

    Returns the number of bytes written, or None when the server reports `part` already holds the whole file. Raises
    `_IncompleteDownload` when the body ends before the expected total.
    """
    request_headers = dict(headers or {})
    if offset > 0:
        request_headers['Range'] = f'bytes={offset}-'
    with http.get(url, headers=request_headers, stream=True, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        if offset > 0 and response.status_code == _HTTP_RANGE_NOT_SATISFIABLE:
            return None
        response.raise_for_status()
        total = expected_size
        if offset > 0 and response.status_code == _HTTP_PARTIAL_CONTENT:
            content_range = response.headers.get('Content-Range', '')
            range_match = _CONTENT_RANGE_PATTERN.match(content_range)
            if range_match is None or int(range_match.group(1)) != offset:
                raise DownloadError(f'Server sent an unexpected range for {url}: {content_range}')
            if total is None and range_match.group(3) != '*':
                total = int(range_match.group(3))
            mode = 'ab'
        elif response.status_code == _HTTP_OK:
            offset = 0
            mode = 'wb'
            content_length = response.headers.get('Content-Length')
            if total is None and content_length is not None and content_length.isdigit():
                total = int(content_length)
        else:
            raise DownloadError(f'Unexpected HTTP status {response.status_code} downloading {url}')
        if expected_size is None and total is not None:
            _check_disk_space(part.parent, total - offset, disk_free)
        done = offset
        with open(part, mode) as file:
            for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                if not chunk:
                    continue
                file.write(chunk)
                done += len(chunk)
                if progress is not None:
                    progress(done, total)
                if is_cancelled():
                    raise DownloadCancelledError(f'Download of {url} was cancelled')
        if total is not None and done < total:
            raise _IncompleteDownload(f'Received {done} of {total} bytes')
        return done - offset
