"""Tests the resumable, checksummed download helper against a fake HTTP session, with no sockets."""
import hashlib
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

import requests

from intrapaint.controller.image_generation.backend_install.download import (ChecksumMismatchError,
                                                                             DownloadCancelledError, DownloadError,
                                                                             InsufficientDiskSpaceError, download_file,
                                                                             part_path)
from test.base_test_case import IntraPaintTestCase

URL = 'https://example.invalid/model.safetensors'
DATA = bytes(range(256)) * 40
DATA_SHA256 = hashlib.sha256(DATA).hexdigest()
CHUNK = 1000
PLENTY_OF_SPACE = 10 ** 12


class _FakeResponse:
    """A streamed response whose body is `body`, optionally dropping the connection after `fail_after` bytes."""

    def __init__(self, status_code: int, body: bytes, headers: dict[str, str], fail_after: Optional[int]) -> None:
        self.status_code = status_code
        self.headers = headers
        self._body = body
        self._fail_after = fail_after

    def __enter__(self) -> '_FakeResponse':
        return self

    def __exit__(self, *_: Any) -> None:
        return None

    def raise_for_status(self) -> None:
        """Raise like `requests.Response` for an error status."""
        if self.status_code >= 400:
            raise requests.HTTPError(f'HTTP {self.status_code}')

    def iter_content(self, chunk_size: int) -> Iterator[bytes]:
        """Yield the body in `CHUNK`-sized pieces, raising where the connection drops."""
        del chunk_size
        sent = 0
        while sent < len(self._body):
            if self._fail_after is not None and sent >= self._fail_after:
                raise requests.exceptions.ChunkedEncodingError('connection dropped')
            piece = self._body[sent:sent + CHUNK]
            sent += len(piece)
            yield piece


class _FakeServer:
    """Serves `data` like an HTTP server, honoring `Range` unless `supports_range` is False."""

    def __init__(self, data: bytes = DATA, supports_range: bool = True) -> None:
        self.data = data
        self.supports_range = supports_range
        self.requests: list[dict[str, str]] = []
        # Applied to successive requests: an exception to raise, or a byte count after which the body drops.
        self.failures: list[Exception | int] = []

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        """Answer a GET request."""
        assert url == URL
        headers = dict(kwargs.get('headers') or {})
        self.requests.append(headers)
        failure = self.failures.pop(0) if self.failures else None
        if isinstance(failure, Exception):
            raise failure
        range_header = headers.get('Range')
        if range_header is not None and self.supports_range:
            start = int(range_header.removeprefix('bytes=').removesuffix('-'))
            if start >= len(self.data):
                return _FakeResponse(416, b'', {}, None)
            body = self.data[start:]
            return _FakeResponse(206, body, {'Content-Range': f'bytes {start}-{len(self.data) - 1}/{len(self.data)}',
                                             'Content-Length': str(len(body))}, failure)
        return _FakeResponse(200, self.data, {'Content-Length': str(len(self.data))}, failure)


class DownloadFileTest(IntraPaintTestCase):
    """Tests `download_file`."""

    def setUp(self) -> None:
        super().setUp()
        self._temp_dir = tempfile.TemporaryDirectory()
        self.target = Path(self._temp_dir.name) / 'models' / 'model.safetensors'
        self.server = _FakeServer()
        self.sleeps: list[float] = []
        self.progress: list[tuple[int, Optional[int]]] = []

    def tearDown(self) -> None:
        self._temp_dir.cleanup()
        super().tearDown()

    def _download(self, sha256: str = DATA_SHA256, free: int = PLENTY_OF_SPACE,
                  is_cancelled: Callable[[], bool] = lambda: False, **kwargs: Any) -> Path:
        return download_file(URL, self.target, sha256, session=self.server, sleep=self.sleeps.append,
                             disk_free=lambda _: free, is_cancelled=is_cancelled,
                             progress=lambda done, total: self.progress.append((done, total)), **kwargs)

    def _write_part(self, length: int, data: bytes = DATA) -> None:
        self.target.parent.mkdir(parents=True)
        part_path(self.target).write_bytes(data[:length])

    def test_fresh_download(self) -> None:
        """A fresh download writes the target, removes the `.part` file and reports progress to the total."""
        self.assertEqual(self.target, self._download())
        self.assertEqual(DATA, self.target.read_bytes())
        self.assertFalse(part_path(self.target).exists())
        self.assertEqual([{}], self.server.requests)
        self.assertEqual((len(DATA), len(DATA)), self.progress[-1])
        self.assertEqual(len(DATA) // CHUNK + 1, len(self.progress))

    def test_existing_verified_target_skips_request(self) -> None:
        """A target that already matches the checksum is returned without contacting the server."""
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(DATA)
        self._download()
        self.assertEqual([], self.server.requests)

    def test_existing_wrong_target_replaced(self) -> None:
        """A target with other content is replaced by the verified download."""
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b'old version')
        self._download()
        self.assertEqual(DATA, self.target.read_bytes())

    def test_resume_from_part(self) -> None:
        """An interrupted `.part` file is resumed with a Range request for the remaining bytes."""
        self._write_part(3000)
        self._download()
        self.assertEqual([{'Range': 'bytes=3000-'}], self.server.requests)
        self.assertEqual(DATA, self.target.read_bytes())
        self.assertEqual((4000, len(DATA)), self.progress[0])

    def test_server_ignores_range(self) -> None:
        """A server answering a Range request with the whole file restarts the download from the beginning."""
        self.server.supports_range = False
        self._write_part(3000)
        self._download()
        self.assertEqual([{'Range': 'bytes=3000-'}], self.server.requests)
        self.assertEqual(DATA, self.target.read_bytes())

    def test_complete_part_verified_without_request(self) -> None:
        """A `.part` file of the expected size is verified and installed without another request."""
        self._write_part(len(DATA))
        self._download(expected_size=len(DATA))
        self.assertEqual([], self.server.requests)
        self.assertEqual(DATA, self.target.read_bytes())

    def test_unsatisfiable_range_with_stale_part_restarts(self) -> None:
        """A `.part` file the server has no bytes past, but that fails the checksum, is discarded and redownloaded."""
        self._write_part(len(DATA), b'x' * len(DATA))
        self._download()
        self.assertEqual([{'Range': f'bytes={len(DATA)}-'}, {}], self.server.requests)
        self.assertEqual(DATA, self.target.read_bytes())

    def test_oversized_part_discarded(self) -> None:
        """A `.part` file larger than the expected size is discarded before requesting."""
        self._write_part(0)
        part_path(self.target).write_bytes(DATA + b'extra')
        self._download(expected_size=len(DATA))
        self.assertEqual([{}], self.server.requests)
        self.assertEqual(DATA, self.target.read_bytes())

    def test_checksum_mismatch(self) -> None:
        """A download that fails its checksum deletes the `.part` file, raises, and installs nothing."""
        with self.assertRaises(ChecksumMismatchError):
            self._download(sha256='0' * 64)
        self.assertFalse(part_path(self.target).exists())
        self.assertFalse(self.target.exists())

    def test_uppercase_checksum_accepted(self) -> None:
        """The expected checksum is compared case-insensitively."""
        self._download(sha256=DATA_SHA256.upper())
        self.assertTrue(self.target.exists())

    def test_not_enough_disk_space_with_expected_size(self) -> None:
        """With a known size, missing disk space raises before any request."""
        with self.assertRaises(InsufficientDiskSpaceError) as context:
            self._download(expected_size=len(DATA), free=len(DATA) - 1)
        self.assertEqual(len(DATA), context.exception.required)
        self.assertEqual([], self.server.requests)
        self.assertFalse(part_path(self.target).exists())

    def test_not_enough_disk_space_counts_resumed_bytes(self) -> None:
        """The space check covers only the bytes a resume still needs."""
        self._write_part(3000)
        self._download(expected_size=len(DATA), free=len(DATA) - 3000)
        self.assertEqual(DATA, self.target.read_bytes())

    def test_not_enough_disk_space_from_content_length(self) -> None:
        """Without a known size, the response's length is checked before writing."""
        with self.assertRaises(InsufficientDiskSpaceError):
            self._download(free=len(DATA) - 1)
        self.assertFalse(part_path(self.target).exists())

    def test_cancel_mid_download_keeps_part(self) -> None:
        """Cancelling stops between chunks and keeps the `.part` file, which a later call resumes."""
        with self.assertRaises(DownloadCancelledError):
            self._download(is_cancelled=lambda: len(self.progress) >= 3)
        self.assertEqual(DATA[:3 * CHUNK], part_path(self.target).read_bytes())
        self.assertFalse(self.target.exists())
        self._download()
        self.assertEqual({'Range': f'bytes={3 * CHUNK}-'}, self.server.requests[-1])
        self.assertEqual(DATA, self.target.read_bytes())

    def test_dropped_connection_resumes(self) -> None:
        """A connection dropped mid-body is retried from where it stopped, after a backoff."""
        self.server.failures = [2 * CHUNK]
        self._download()
        self.assertEqual([{}, {'Range': f'bytes={2 * CHUNK}-'}], self.server.requests)
        self.assertEqual([1.0], self.sleeps)
        self.assertEqual(DATA, self.target.read_bytes())

    def test_connection_errors_back_off(self) -> None:
        """Connection errors before any bytes arrive are retried with doubling backoff."""
        self.server.failures = [requests.ConnectionError('refused'), requests.Timeout('slow')]
        self._download()
        self.assertEqual([1.0, 2.0], self.sleeps)
        self.assertEqual(DATA, self.target.read_bytes())

    def test_retries_bounded(self) -> None:
        """Consecutive attempts that write nothing stop after `max_attempts`."""
        self.server.failures = [requests.ConnectionError('refused')] * 3
        with self.assertRaises(DownloadError):
            self._download(max_attempts=3)
        self.assertEqual(3, len(self.server.requests))
        self.assertEqual([1.0, 2.0], self.sleeps)

    def test_progress_resets_retry_count(self) -> None:
        """An attempt that writes bytes resets the failure count, so a slow but progressing download finishes."""
        self.server.failures = [CHUNK, 2 * CHUNK, 3 * CHUNK]
        self._download(max_attempts=2)
        self.assertEqual(DATA, self.target.read_bytes())
        self.assertEqual([1.0, 1.0, 1.0], self.sleeps)

    def test_http_error_not_retried(self) -> None:
        """An error status fails at once without retrying."""
        self.server.get = lambda url, **kwargs: _FakeResponse(404, b'', {}, None)  # type: ignore[method-assign]
        with self.assertRaises(requests.HTTPError):
            self._download()
        self.assertEqual([], self.sleeps)

    def test_extra_headers_sent(self) -> None:
        """Caller headers, such as an authorization token, are sent with every request."""
        self._write_part(1000)
        self._download(headers={'Authorization': 'Bearer token'})
        self.assertEqual([{'Authorization': 'Bearer token', 'Range': 'bytes=1000-'}], self.server.requests)
